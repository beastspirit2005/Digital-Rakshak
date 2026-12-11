"""
Module F & G — DR-IO Evidence Correlation, Contradiction Detection & Reporting
============================================================================
Normalizes collected AgentFindingContracts, deduplicates overlapping observations,
detects inter-agent and evidence-integrity contradictions, and strictly separates:
  1. Verified Evidence
  2. Analytical Inference
  3. Unverified Intelligence
before persisting the consolidated InvestigationReport for human review.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from domain.models.registry import InvestigationReport
from raic.drio.schemas import (
    ContradictionItem,
    InvestigationObjective,
    InvestigationReportEnvelope,
    ReportFindingItem,
    StructuredCaseContext,
)
from shared.contracts.registry import AgentFindingContract


_SAFE_MARKERS = ("safe", "genuine", "low", "no risk", "clean", "legitimate")
_RISK_MARKERS = ("scam", "fraud", "malicious", "critical", "high", "phishing", "threat")
_VERDICT_POLARITY_AGENTS = {"threat_agent", "behaviour_agent", "transaction_agent"}


def _polarity(contract: AgentFindingContract) -> str:
    text_blob = " ".join(contract.findings).lower() + " " + str(contract.metadata).lower()
    if any(m in text_blob for m in _RISK_MARKERS) or contract.confidence_score >= 0.70:
        if any(m in text_blob for m in _SAFE_MARKERS) and contract.confidence_score < 0.45:
            return "LOW_RISK"
        return "HIGH_RISK"
    if any(m in text_blob for m in _SAFE_MARKERS) or contract.confidence_score <= 0.30:
        return "LOW_RISK"
    return "NEUTRAL"


class EvidenceCorrelationEngine:
    """Correlates findings, flags contradictions, and generates structured InvestigationReports."""

    @staticmethod
    def _has_cryptographic_verification(
        contract: AgentFindingContract,
        context: StructuredCaseContext,
    ) -> bool:
        meta = dict(contract.metadata or {})
        if meta.get("sha256_verified"):
            return True
        if isinstance(meta.get("chain_verification"), dict) and meta["chain_verification"].get("chain_integrity"):
            return True
        hashed_ids = {ev.evidence_id for ev in context.available_evidence if ev.sha256}
        return bool(hashed_ids and set(contract.evidence_references).intersection(hashed_ids))

    def correlate_and_classify(
        self,
        *,
        context: StructuredCaseContext,
        contracts: Sequence[AgentFindingContract],
    ) -> Tuple[
        List[ReportFindingItem],
        List[ReportFindingItem],
        List[ReportFindingItem],
        List[ContradictionItem],
        bool,
    ]:
        verified: List[ReportFindingItem] = []
        analytical: List[ReportFindingItem] = []
        unverified: List[ReportFindingItem] = []
        contradictions: List[ContradictionItem] = []

        seen_statements: Dict[str, ReportFindingItem] = {}

        high_risk_agents: List[AgentFindingContract] = []
        low_risk_agents: List[AgentFindingContract] = []
        evidence_failures: List[AgentFindingContract] = []

        for c in contracts:
            if c.errors:
                unverified.append(
                    ReportFindingItem(
                        statement=f"Agent '{c.agent_id}' returned error/partial output: {'; '.join(c.errors[:2])}",
                        classification="UNVERIFIED_INTELLIGENCE",
                        source_agent=c.agent_id,
                        task_id=c.task_id,
                        confidence_score=min(0.3, c.confidence_score),
                        evidence_references=c.evidence_references,
                        data_provenance=c.data_provenance,
                        limitations=list(c.limitations or []) + ["Incomplete/failed agent execution"],
                    )
                )
                if c.agent_id == "evidence_agent":
                    evidence_failures.append(c)
                continue

            pol = _polarity(c)
            if pol == "HIGH_RISK" and c.agent_id in _VERDICT_POLARITY_AGENTS:
                high_risk_agents.append(c)
            elif pol == "LOW_RISK" and c.agent_id in _VERDICT_POLARITY_AGENTS:
                low_risk_agents.append(c)

            if c.agent_id == "evidence_agent":
                is_verified = self._has_cryptographic_verification(c, context)
                bucket_class = "VERIFIED_EVIDENCE" if is_verified else "UNVERIFIED_INTELLIGENCE"
                if not is_verified and not c.findings:
                    evidence_failures.append(c)
            elif c.agent_id in ("cluster_agent", "campaign_agent", "knowledge_agent") or (c.metadata or {}).get("lead_type") == "ANALYTICAL_LEAD_ONLY":
                # Safeguard against false attribution: graph, cluster & semantic leads require independent corroboration
                # and are only kept as analytical inferences when backed by cross-case/entity evidence; otherwise unverified.
                has_entity_or_cross_ref = bool(c.evidence_references) or bool((c.metadata or {}).get("related_case_ids"))
                bucket_class = "ANALYTICAL_INFERENCE" if has_entity_or_cross_ref else "UNVERIFIED_INTELLIGENCE"
                c.limitations = list(dict.fromkeys(list(c.limitations or []) + [
                    "Analytical lead only: shared graph/vector indicators are not standalone proof of collusion or guilt."
                ]))
            else:
                has_grounding = bool(c.evidence_references) or bool(context.narrative)
                bucket_class = "ANALYTICAL_INFERENCE" if has_grounding else "UNVERIFIED_INTELLIGENCE"

            # Unsupported high-confidence check
            if c.confidence_score >= 0.80 and not c.evidence_references and not context.available_evidence and c.agent_id != "knowledge_agent":
                contradictions.append(
                    ContradictionItem(
                        contradiction_id=f"CTR-{uuid.uuid4().hex[:8].upper()}",
                        category="UNSUPPORTED_HIGH_CONFIDENCE",
                        severity="MEDIUM",
                        description=(
                            f"Agent '{c.agent_id}' reported high confidence ({c.confidence_score:.2f}) "
                            "without attached digital evidence artifacts; treated as analytical inference only."
                        ),
                        involved_agents=[c.agent_id],
                        involved_task_ids=[c.task_id],
                    )
                )

            for stmt in c.findings or [f"{c.agent_id} completed with confidence {c.confidence_score:.2f}"]:
                norm_key = f"{bucket_class}:{stmt.strip().lower()}"
                if norm_key in seen_statements:
                    existing = seen_statements[norm_key]
                    existing.confidence_score = round(max(existing.confidence_score, c.confidence_score), 4)
                    continue

                item = ReportFindingItem(
                    statement=stmt,
                    classification=bucket_class,
                    source_agent=c.agent_id,
                    task_id=c.task_id,
                    confidence_score=round(c.confidence_score, 4),
                    evidence_references=list(c.evidence_references),
                    data_provenance=dict(c.data_provenance),
                    limitations=list(c.limitations),
                )
                seen_statements[norm_key] = item

                if bucket_class == "VERIFIED_EVIDENCE":
                    verified.append(item)
                elif bucket_class == "ANALYTICAL_INFERENCE":
                    analytical.append(item)
                else:
                    unverified.append(item)

        # Cross-agent polarity conflict detection
        if high_risk_agents and low_risk_agents:
            contradictions.append(
                ContradictionItem(
                    contradiction_id=f"CTR-{uuid.uuid4().hex[:8].upper()}",
                    category="POLARITY_CONFLICT",
                    severity="HIGH",
                    description=(
                        f"Conflicting risk assessments: {[a.agent_id for a in high_risk_agents]} indicate HIGH_RISK "
                        f"while {[a.agent_id for a in low_risk_agents]} indicate LOW_RISK."
                    ),
                    involved_agents=[a.agent_id for a in high_risk_agents + low_risk_agents],
                    involved_task_ids=[a.task_id for a in high_risk_agents + low_risk_agents],
                )
            )

        # Evidence integrity vs high fraud confidence conflict
        if high_risk_agents and evidence_failures:
            contradictions.append(
                ContradictionItem(
                    contradiction_id=f"CTR-{uuid.uuid4().hex[:8].upper()}",
                    category="EVIDENCE_INTEGRITY_CONFLICT",
                    severity="HIGH",
                    description=(
                        "Analytical agents flagged high fraud probability while Evidence Verification failed or reported errors."
                    ),
                    involved_agents=[a.agent_id for a in high_risk_agents + evidence_failures],
                    involved_task_ids=[a.task_id for a in high_risk_agents + evidence_failures],
                )
            )

        verification_recommended = bool(contradictions)
        return verified, analytical, unverified, contradictions, verification_recommended

    async def build_and_persist_report(
        self,
        db: Optional[AsyncSession],
        *,
        plan_uuid: uuid.UUID,
        case_uuid: uuid.UUID,
        correlation_id: str,
        context: StructuredCaseContext,
        objectives: Sequence[InvestigationObjective],
        contracts: Sequence[AgentFindingContract],
    ) -> InvestigationReportEnvelope:
        (
            verified,
            analytical,
            unverified,
            contradictions,
            verification_recommended,
        ) = self.correlate_and_classify(context=context, contracts=contracts)

        agents_activated = sorted({c.agent_id for c in contracts})

        # Compute conservative multi-agent risk score across fraud/threat/signal assessors
        # (exclude provenance, legal-enrichment, timeline, and source-trust agents from threat averaging)
        scored_contracts = [
            c.confidence_score
            for c in contracts
            if not c.errors
            and c.agent_id not in ("knowledge_agent", "evidence_agent", "trust_validation_agent", "timeline_agent")
        ]
        raw_avg = sum(scored_contracts) / len(scored_contracts) if scored_contracts else 0.35
        polarity_penalty = 0.15 * sum(1 for ctr in contradictions if ctr.severity == "HIGH")
        overall_confidence = round(max(0.05, min(0.99, raw_avg - polarity_penalty)), 4)

        if any(ctr.category == "POLARITY_CONFLICT" for ctr in contradictions) and 0.35 <= overall_confidence <= 0.65:
            decision = "INCONCLUSIVE"
        elif overall_confidence >= 0.72:
            decision = "SCAM"
        elif overall_confidence >= 0.45:
            decision = "SUSPICIOUS"
        elif contracts:
            decision = "GENUINE"
        else:
            decision = "INCONCLUSIVE"

        next_steps: List[str] = []
        if context.missing_information:
            next_steps.append("Collect missing complainant artifacts: " + "; ".join(context.missing_information[:3]))
        if verification_recommended:
            next_steps.append("Independent human investigator verification required due to detected contradictions.")
        if decision in ("SCAM", "SUSPICIOUS") and context.fraud_category in ("UPI_FRAUD", "MULE_NETWORK"):
            next_steps.append("Prepare NCRP 1930 / institutional bank freeze escalation workflow with officer approval.")
        if not next_steps:
            next_steps.append("Await Human Investigator Review sign-off.")

        summary = (
            f"DR-IO Investigation completed for case {context.case_number} ({context.fraud_category}). "
            f"Activated {len(agents_activated)} canonical specialist agent(s); produced "
            f"{len(verified)} verified evidence finding(s), {len(analytical)} analytical inference(s), "
            f"and {len(unverified)} unverified intelligence item(s) with {len(contradictions)} contradiction(s). "
            f"Assessment: {decision} (confidence={overall_confidence:.2f}; pending human investigator review)."
        )

        report_id = uuid.uuid4()
        if db is not None:
            report_row = InvestigationReport(
                id=report_id,
                plan_id=plan_uuid,
                case_id=case_uuid,
                summary=summary,
                verified_findings=[item.model_dump() for item in verified],
                analytical_inferences=[item.model_dump() for item in analytical],
                unverified_intelligence=[item.model_dump() for item in unverified],
                contradictions=[ctr.model_dump() for ctr in contradictions],
                missing_information=list(context.missing_information),
                next_steps=next_steps,
                human_review_status="PENDING_REVIEW",
                reviewed_by=None,
            )
            db.add(report_row)
            await db.flush()

        return InvestigationReportEnvelope(
            report_id=str(report_id),
            plan_id=str(plan_uuid),
            case_id=str(case_uuid),
            correlation_id=correlation_id,
            fraud_category=context.fraud_category,
            overall_decision=decision,
            overall_confidence=overall_confidence,
            summary=summary,
            objectives=[o.title for o in objectives],
            agents_activated=agents_activated,
            verified_findings=verified,
            analytical_inferences=analytical,
            unverified_intelligence=unverified,
            contradictions=contradictions,
            missing_information=list(context.missing_information),
            next_steps=next_steps,
            verification_recommended=verification_recommended,
            human_review_status="PENDING_REVIEW",
        )
