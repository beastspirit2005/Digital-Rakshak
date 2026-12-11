import json
import time
from typing import Any, Dict, List
from shared.contracts.agent import IAgent
from shared.contexts.investigation import AgentContext
from shared.results.agent_result import AgentResult
from domain.agents.transaction_agent import TransactionAgent as DomainTransactionAgent
from domain.services.bank_registry_service import BankRegistryService
from domain.services.transaction_extractor import extract_transaction_intelligence


class TransactionAgent(IAgent):
    """
    Canonical RAIC Agent wrapper for SWARM_01_UPI_FRAUD & SWARM_03_MULE_NETWORK.
    Supports:
      - `transaction_pattern_analysis`: FeatureEngine + Attack DNA + Scoring + Friction
      - `bank_psp_check`: Reuses transaction_extractor + BankRegistryService PSP/IFSC lookup
      - `transaction_flow_analysis`: Traces remitter -> rail -> PSP/beneficiary flow & escalation target
    """
    def __init__(self, domain_agent: DomainTransactionAgent = None):
        self._agent = domain_agent or DomainTransactionAgent()

    @staticmethod
    def _extract_payloads(context: AgentContext) -> tuple[Dict[str, Any], str, Dict[str, Any]]:
        evidence = context.evidence_target
        meta: Dict[str, Any] = dict(getattr(evidence, "metadata", None) or {}) if evidence else {}
        txn_data: Dict[str, Any] = {}
        raw_text = ""

        if evidence:
            if isinstance(evidence.raw_data, dict):
                txn_data = evidence.raw_data
            elif isinstance(evidence.raw_data, str):
                raw_text = evidence.raw_data
                if evidence.raw_data.strip().startswith("{"):
                    try:
                        parsed = json.loads(evidence.raw_data)
                        if isinstance(parsed, dict):
                            txn_data = parsed
                    except ValueError:
                        pass
            if not txn_data and isinstance(meta.get("transaction"), dict):
                txn_data = dict(meta["transaction"])
            if not raw_text:
                raw_text = str(txn_data.get("narrative_excerpt") or meta.get("narrative") or "")
        return txn_data, raw_text, meta

    async def execute(self, context: AgentContext) -> AgentResult:
        t0 = time.monotonic()
        evidence = context.evidence_target
        txn_data, raw_text, meta = self._extract_payloads(context)
        task_type = str(meta.get("task_type") or "transaction_pattern_analysis")

        if not txn_data and not raw_text:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=["No transaction raw_data provided in EvidenceContext for TransactionAgent"],
            )

        try:
            narrative_blob = raw_text or str(txn_data.get("narrative_excerpt") or "")
            intel = extract_transaction_intelligence(narrative_blob)
            rem_bank = BankRegistryService.resolve_psp_or_ifsc_offline(
                ifsc=intel.remitter_ifsc or txn_data.get("remitter_ifsc"),
                vpa=intel.remitter_vpa or txn_data.get("remitter_vpa"),
                name_hint=intel.remitter_bank_hint,
            )
            ben_vpa = intel.beneficiary_vpa or txn_data.get("beneficiary_id")
            ben_bank = BankRegistryService.resolve_psp_or_ifsc_offline(
                ifsc=intel.beneficiary_ifsc or txn_data.get("beneficiary_ifsc"),
                vpa=ben_vpa,
                name_hint=intel.beneficiary_bank_hint,
            )

            if task_type == "bank_psp_check":
                findings: List[str] = [
                    f"Payment Rail: {intel.payment_rail} | Remitter Institution: {rem_bank.get('bank_name') or 'UNRESOLVED'} ({rem_bank['resolution_type']})",
                    f"Beneficiary Institution/PSP: {ben_bank.get('bank_name') or 'UNRESOLVED'} ({ben_bank['resolution_type']})",
                ]
                if ben_bank.get("nodal_email"):
                    findings.append(f"Beneficiary Nodal Contact: {ben_bank['nodal_email']}")
                conf = round(max(rem_bank["confidence"], ben_bank["confidence"], 0.2), 2)
                return AgentResult(
                    status="SUCCESS" if (rem_bank["bank_code"] or ben_bank["bank_code"]) else "INCONCLUSIVE",
                    confidence=conf,
                    execution_time_ms=int((time.monotonic() - t0) * 1000),
                    findings=findings,
                    evidence_links=[evidence.evidence_id] if evidence else [],
                    metadata={
                        "task_type": task_type,
                        "remitter_bank": rem_bank,
                        "beneficiary_bank": ben_bank,
                        "payment_rail": intel.payment_rail,
                        "extracted_utr": intel.transaction_reference or txn_data.get("transaction_id"),
                    },
                )

            if task_type == "transaction_flow_analysis":
                utr_ref = intel.transaction_reference or txn_data.get("transaction_id") or "UNVERIFIED_REF"
                amt = intel.amount if intel.amount is not None else txn_data.get("amount", 0.0)
                hops = [
                    {
                        "stage": "REMITTER",
                        "account": txn_data.get("account_id") or intel.remitter_vpa or intel.remitter_account_masked or "victim_unknown",
                        "institution": rem_bank.get("bank_name") or "Unresolved",
                    },
                    {
                        "stage": "PAYMENT_RAIL",
                        "rail": intel.payment_rail or txn_data.get("channel", "UPI"),
                        "reference": utr_ref,
                        "amount_inr": float(amt or 0.0),
                    },
                    {
                        "stage": "BENEFICIARY",
                        "account": ben_vpa or "beneficiary_unknown",
                        "institution": ben_bank.get("bank_name") or "Unresolved",
                        "resolution_type": ben_bank["resolution_type"],
                    },
                ]
                findings = [
                    f"Traced {intel.payment_rail} flow ({amt} INR, Ref={utr_ref}) from {hops[0]['account']} to {hops[2]['account']} ({hops[2]['institution']})."
                ]
                if ben_bank.get("nodal_email"):
                    findings.append(f"Freeze escalation target identified: {ben_bank['nodal_email']}")
                flow_conf = 0.78 if utr_ref != "UNVERIFIED_REF" and ben_bank.get("bank_code") else 0.55
                return AgentResult(
                    status="SUCCESS",
                    confidence=flow_conf,
                    execution_time_ms=int((time.monotonic() - t0) * 1000),
                    findings=findings,
                    evidence_links=[evidence.evidence_id] if evidence else [],
                    metadata={
                        "task_type": task_type,
                        "flow_hops": hops,
                        "remitter_bank": rem_bank,
                        "beneficiary_bank": ben_bank,
                    },
                )

            # Default: full transaction_pattern_analysis
            if not txn_data:
                txn_data = {
                    "transaction_id": intel.transaction_reference or f"TXT-{int(time.time())}",
                    "amount": float(intel.amount or 0.0),
                    "account_id": intel.remitter_vpa or f"victim:{context.investigation_id}",
                    "beneficiary_id": intel.beneficiary_vpa or "unknown-beneficiary",
                    "channel": intel.payment_rail,
                }

            res = await self._agent.analyze_transaction(txn_data)
            res["remitter_bank"] = rem_bank
            res["beneficiary_bank"] = ben_bank
            if ben_bank.get("bank_name"):
                res["reason_codes"] = list(res.get("reason_codes", [])) + [
                    f"PSP:{ben_bank['bank_code']}:{ben_bank['resolution_type']}"
                ]

            return AgentResult(
                status="SUCCESS",
                confidence=res.get("confidence", 0.0),
                execution_time_ms=res.get("inference_time_ms", 0),
                findings=[
                    f"Decision: {res['decision']}",
                    f"Risk Band: {res['risk_band']} ({int(res['risk_score'] * 100)}%)",
                    f"Reason Codes: {', '.join(res['reason_codes'])}",
                ],
                evidence_links=[evidence.evidence_id] if evidence else [],
                metadata=res,
            )
        except Exception as e:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=int((time.monotonic() - t0) * 1000),
                errors=[f"TransactionAgent execution failed: {str(e)}"],
            )

