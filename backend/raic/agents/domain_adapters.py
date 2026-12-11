"""
Consolidated RAIC Adapters Over Canonical Engines & Domain Agents
===================================================================
Implements User Engineering Principle #1 ("Don't duplicate existing RAIC agents"):
wraps existing domain/agents and RIE engines behind the unified `IAgent` interface
so multiple swarms reuse a single canonical agent capability via SwarmMembership.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List

from shared.contexts.investigation import AgentContext
from shared.contracts.agent import IAgent
from shared.contracts.engine import IEngine
from shared.results.agent_result import AgentResult


def _text_from_context(context: AgentContext) -> str:
    ev = getattr(context, "evidence_target", None)
    if ev and getattr(ev, "raw_data", None):
        return str(ev.raw_data)
    return ""


class EvidenceVerificationAgent(IAgent):
    """Canonical Evidence Validation & Provenance Agent backed by EvidenceIntelligenceEngine."""

    def __init__(self, engine: IEngine):
        self._engine = engine

    async def execute(self, context: AgentContext) -> AgentResult:
        ev = getattr(context, "evidence_target", None)
        if not ev:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=["No EvidenceContext supplied to EvidenceVerificationAgent"],
            )
        meta = dict(getattr(ev, "metadata", None) or {})
        task_type = str(meta.get("task_type") or "evidence_verification")
        try:
            res = await self._engine.analyze({
                "evidence": ev,
                "case_id": context.investigation_id,
                "task_type": task_type,
            })
            findings = [f"Evidence checks: {', '.join(res.get('checks', []))}"]
            if res.get("financial_correlation_summary"):
                findings.append(res["financial_correlation_summary"])
            return AgentResult(
                status="SUCCESS" if res.get("is_valid") else "INCONCLUSIVE",
                confidence=float(res.get("validation_score", 0.0)),
                execution_time_ms=int(res.get("execution_time_ms", 0)),
                findings=findings,
                evidence_links=[ev.evidence_id],
                metadata=res.get("metadata", {}),
            )
        except Exception as exc:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=[f"EvidenceVerificationAgent failed: {exc}"],
            )


class KnowledgeEnrichmentAgent(IAgent):
    """Canonical Regulatory/OSINT Knowledge Enrichment Agent backed by KnowledgeIntelligenceEngine."""

    def __init__(self, engine: IEngine):
        self._engine = engine

    async def execute(self, context: AgentContext) -> AgentResult:
        text = _text_from_context(context)
        if not text:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=["No text payload supplied to KnowledgeEnrichmentAgent"],
            )
        try:
            res = await self._engine.analyze({"query": text})
            findings = list(res.get("insights") or [])
            if not findings:
                findings.append(f"Generated {res.get('embedding_dim', 0)}-dim semantic lookup vector.")
            return AgentResult(
                status="SUCCESS",
                confidence=float(res.get("confidence", 0.5)),
                execution_time_ms=int(res.get("execution_time_ms", 0)),
                findings=findings,
                evidence_links=[context.evidence_target.evidence_id] if context.evidence_target else [],
                metadata=res.get("metadata", {}),
            )
        except Exception as exc:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=[f"KnowledgeEnrichmentAgent failed: {exc}"],
            )


class TrustValidationRAICAgent(IAgent):
    """Adapts canonical `domain.agents.trust_validation_agent.TrustValidationAgent` to `IAgent`."""

    def __init__(self):
        from domain.agents.trust_validation_agent import TrustValidationAgent

        self._agent = TrustValidationAgent()

    async def execute(self, context: AgentContext) -> AgentResult:
        t0 = time.monotonic()
        text = _text_from_context(context)
        if not text:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=["No narrative text supplied to TrustValidationAgent"],
            )
        try:
            ev = context.evidence_target
            meta = getattr(ev, "metadata", {}) if ev else {}
            res = await self._agent.inference(
                text,
                {
                    "user_role": meta.get("user_role", "citizen"),
                    "user_id": meta.get("user_id", "unknown"),
                    "file_path": meta.get("file_path"),
                    "is_burst_attack": bool(meta.get("is_burst_attack", False)),
                },
            )
            return AgentResult(
                status="SUCCESS",
                confidence=float(res.get("score", 0.5)),
                execution_time_ms=int((time.monotonic() - t0) * 1000),
                findings=list(res.get("reasoning") or res.get("evidence") or ["ZTIVF trust check completed."]),
                evidence_links=[ev.evidence_id] if ev else [],
                metadata={"agent": "trust_validation_agent", "ztivf": res},
            )
        except Exception as exc:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=int((time.monotonic() - t0) * 1000),
                errors=[f"TrustValidationRAICAgent failed: {exc}"],
            )


class TimelineAnalysisAgent(IAgent):
    """Adapts canonical `domain.agents.timeline_agent.TimelineAgent` to `IAgent`."""

    def __init__(self):
        from domain.agents.timeline_agent import TimelineAgent

        self._agent = TimelineAgent()

    @staticmethod
    def _extract_temporal_markers(text: str) -> List[str]:
        markers: List[str] = []
        markers.extend(re.findall(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", text))
        markers.extend(re.findall(r"\b\d{1,2}:\d{2}(?:\s?[APap][Mm])?\b", text))
        seq_clauses = [c.strip() for c in re.split(r"[.;\n]+", text) if c.strip()]
        if seq_clauses and not markers:
            markers.extend(seq_clauses[:3])
        return markers[:8]

    async def execute(self, context: AgentContext) -> AgentResult:
        t0 = time.monotonic()
        text = _text_from_context(context)
        if not text:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=["No text payload supplied to TimelineAgent"],
            )
        markers = self._extract_temporal_markers(text)
        try:
            res = await self._agent.inference(text, {"ai_mode": "auto"})
            decision_text = str(res.get("decision", "Timeline extracted"))
            if markers:
                decision_text = f"{decision_text} (Sequence markers: {'; '.join(markers[:3])})"
            return AgentResult(
                status="SUCCESS",
                confidence=float(res.get("score", 0.65 if markers else 0.5)),
                execution_time_ms=int((time.monotonic() - t0) * 1000),
                findings=[decision_text],
                evidence_links=[context.evidence_target.evidence_id] if context.evidence_target else [],
                metadata={"agent": "timeline_agent", "temporal_markers": markers, "raw": res},
            )
        except Exception as exc:
            if markers:
                return AgentResult(
                    status="SUCCESS",
                    confidence=0.65,
                    execution_time_ms=int((time.monotonic() - t0) * 1000),
                    findings=[f"Deterministic timeline sequence extracted ({len(markers)} events): {'; '.join(markers[:3])}"],
                    evidence_links=[context.evidence_target.evidence_id] if context.evidence_target else [],
                    metadata={"agent": "timeline_agent", "temporal_markers": markers, "fallback": "deterministic"},
                )
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=int((time.monotonic() - t0) * 1000),
                errors=[f"TimelineAnalysisAgent failed: {exc}"],
            )


class GeoAnalysisAgent(IAgent):
    """Adapts canonical `domain.agents.geo_agent.GeoAgent` to `IAgent`."""

    def __init__(self):
        from domain.agents.geo_agent import GeoAgent

        self._agent = GeoAgent()

    async def execute(self, context: AgentContext) -> AgentResult:
        t0 = time.monotonic()
        ev = getattr(context, "evidence_target", None)
        meta: Dict[str, Any] = getattr(ev, "metadata", {}) if ev else {}
        lat = meta.get("latitude")
        lng = meta.get("longitude")
        if lat is None or lng is None:
            return AgentResult(
                status="INCONCLUSIVE",
                confidence=0.4,
                execution_time_ms=int((time.monotonic() - t0) * 1000),
                findings=["No geospatial coordinates provided in evidence metadata."],
                evidence_links=[ev.evidence_id] if ev else [],
                metadata={"agent": "geo_agent"},
            )
        try:
            res = await self._agent.inference(
                "",
                {"latitude": lat, "longitude": lng, "scam_type": meta.get("report_type", "cybercrime")},
            )
            return AgentResult(
                status="SUCCESS",
                confidence=float(res.get("score", 0.5)),
                execution_time_ms=int((time.monotonic() - t0) * 1000),
                findings=[str(res.get("decision", "Spatial risk evaluated"))],
                evidence_links=[ev.evidence_id] if ev else [],
                metadata={"agent": "geo_agent", "raw": res},
            )
        except Exception as exc:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=int((time.monotonic() - t0) * 1000),
                errors=[f"GeoAnalysisAgent failed: {exc}"],
            )


class ClusterAnalysisAgent(IAgent):
    """
    Canonical Graph & Cluster Agent for SWARM_03_MULE_NETWORK and SWARM_06_CROSS_CASE.
    Supports `account_relationship_analysis`, `relationship_discovery`, and `campaign_clustering`.
    Always labels outputs strictly as ANALYTICAL_LEAD_ONLY (never standalone criminal proof).
    """

    def __init__(self):
        from domain.agents.cluster_agent import ClusterAgent

        self._agent = ClusterAgent()

    @staticmethod
    async def _query_neo4j_leads(
        *,
        case_id: str,
        entities: Dict[str, Any],
        txn: Dict[str, Any],
        task_type: str,
    ) -> Dict[str, Any]:
        import asyncio

        leads: Dict[str, Any] = {
            "neo4j_available": False,
            "related_cases_by_entity": {},
            "unique_related_case_ids": [],
            "ring_details": None,
        }
        try:
            from infrastructure.graph.neo4j_client import IntelligenceGraph

            graph = IntelligenceGraph()
            related_map: Dict[str, List[str]] = {}
            related_set = set()

            if task_type == "account_relationship_analysis" and txn:
                ring_res = await asyncio.wait_for(
                    graph.get_transaction_fraud_ring(
                        account_id=str(txn.get("account_id") or ""),
                        beneficiary_id=str(txn.get("beneficiary_id") or ""),
                        device_id=txn.get("device_id"),
                    ),
                    timeout=1.5,
                )
                leads["ring_details"] = ring_res
                leads["neo4j_available"] = True

            probe_specs = [
                ("PhoneNumber", list(entities.get("phones") or [])[:3]),
                ("UPI_ID", list(entities.get("upi_ids") or [])[:3]),
                ("URL", list(entities.get("urls") or [])[:3]),
                ("BankAccount", list(entities.get("ifsc_codes") or [])[:3]),
            ]
            for label, vals in probe_specs:
                for val in vals:
                    rel_cases = await asyncio.wait_for(
                        graph.get_related_cases(label, str(val)),
                        timeout=1.0,
                    )
                    # Safeguard: exclude self-case IDs so self-edges never masquerade as cross-case clusters!
                    filtered = [str(cid) for cid in (rel_cases or []) if str(cid) != str(case_id)]
                    if filtered:
                        related_map[f"{label}:{val}"] = filtered
                        related_set.update(filtered)
                    leads["neo4j_available"] = True

            leads["related_cases_by_entity"] = related_map
            leads["unique_related_case_ids"] = sorted(related_set)
        except Exception:
            pass
        return leads

    async def execute(self, context: AgentContext) -> AgentResult:
        t0 = time.monotonic()
        ev = getattr(context, "evidence_target", None)
        meta: Dict[str, Any] = dict(getattr(ev, "metadata", None) or {}) if ev else {}
        task_type = str(meta.get("task_type") or "relationship_discovery")
        entities = dict(meta.get("extracted_entities") or {})
        txn = dict(meta.get("transaction") or {})
        narrative = _text_from_context(context)

        graph_leads = await self._query_neo4j_leads(
            case_id=str(context.investigation_id),
            entities=entities,
            txn=txn,
            task_type=task_type,
        )

        # Incorporate explicit metadata-connected cases (excluding self)
        connected = [
            c
            for c in (meta.get("connected_cases") or [])
            if str(c.get("case_id") or "") != str(context.investigation_id)
        ]
        related_ids = set(graph_leads.get("unique_related_case_ids") or [])
        for c in connected:
            if c.get("case_id"):
                related_ids.add(str(c["case_id"]))

        findings: List[str] = []
        ring = graph_leads.get("ring_details") or {}
        if task_type == "account_relationship_analysis":
            shared_accounts = len(entities.get("upi_ids") or []) + len(entities.get("ifsc_codes") or [])
            ben_fan_in = int(ring.get("beneficiary_fan_in", 0) or 0)
            dev_shared = int(ring.get("shared_device_accounts", 0) or 0)
            graph_risk = float(ring.get("graph_risk_score", 0.0) or 0.0)
            if ring.get("ring_detected") or shared_accounts >= 2:
                findings.append(
                    f"Analytical lead: potential mule-network signals detected (entities={shared_accounts}, "
                    f"fan_in={ben_fan_in}, shared_device_accounts={dev_shared}; requires financial corroboration)."
                )
                conf = round(max(0.68, min(0.86, max(graph_risk, 0.72))), 4)
            else:
                findings.append(
                    "Analytical lead: single-hop account link observed with no confirmed multi-account ring in graph store."
                )
                conf = 0.45
        else:
            shared_count = len(graph_leads.get("related_cases_by_entity") or {})
            if related_ids:
                findings.append(
                    f"Analytical lead: {len(related_ids)} cross-case incident(s) share {max(1, shared_count)} "
                    "extracted indicator(s) — investigative lead only, not standalone attribution."
                )
                conf = round(min(0.85, 0.62 + 0.08 * min(3, len(related_ids))), 4)
            else:
                findings.append(
                    "No cross-case shared entity cluster found in available graph context (treated as isolated incident)."
                )
                conf = 0.40

        summary_model = "deterministic-graph-correlator"
        cluster_cases = connected or [
            {"case_id": context.investigation_id, "narrative": narrative}
        ]
        # Optionally enrich via local ClusterAgent if explicitly connected cases exist and caller allows LLM
        if connected and not meta.get("skip_llm"):
            try:
                llm_res = await self._agent.execute(cluster_cases)
                if "error" not in llm_res and llm_res.get("summary"):
                    findings.append(str(llm_res["summary"]))
                    summary_model = str(llm_res.get("model", summary_model))
            except Exception:
                pass

        return AgentResult(
            status="SUCCESS" if (related_ids or ring.get("ring_detected") or narrative) else "INCONCLUSIVE",
            confidence=conf,
            execution_time_ms=int((time.monotonic() - t0) * 1000),
            findings=findings,
            evidence_links=sorted(related_ids) if related_ids else ([ev.evidence_id] if ev else []),
            metadata={
                "agent": "cluster_agent",
                "task_type": task_type,
                "model": summary_model,
                "lead_type": "ANALYTICAL_LEAD_ONLY",
                "requires_corroboration": True,
                "attribution_safeguard": "Graph relationships and cross-case clusters are investigative leads, not proof of criminal involvement.",
                "related_case_ids": sorted(related_ids),
                "related_cases_by_entity": graph_leads.get("related_cases_by_entity") or {},
                "ring_details": ring,
            },
        )
