"""Guardian Incident Correlator."""

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set

from guardian_app.db.models.incident import GuardianIncident, IncidentSeverity
from guardian_app.schemas.events import SubsystemStatus

TIER_0_SUBSYSTEMS = {"postgres", "redis", "database", "auth"}
TIER_1_SUBSYSTEMS = {"outbox", "bank_gateway", "evidence_vault", "payment_reconciliation"}
TIER_2_SUBSYSTEMS = {"groq_api", "ollama", "gemini_api", "pytorch_inference", "neo4j"}
CASCADE_ROOT_CAUSES = {
    "outbox": "postgres",
    "case_assignment": "postgres",
    "auth": "postgres",
    "payment_reconciliation": "postgres",
    "redis_streams": "redis",
}


@dataclass
class CorrelatedIncidentCandidate:
    title: str
    severity: str
    affected_subsystems: List[str]
    affected_workflows: List[str]
    root_cause_hypothesis: str
    confidence_score: float
    initial_telemetry: Dict[str, Any]
    source_engine: str
    existing_incident_id: Optional[str] = None


class IncidentCorrelator:
    def __init__(self) -> None:
        self._logger = logging.getLogger("guardian_app.core.incident_correlator")

    def calculate_severity(
        self, subsystem: str, status: str, all_signals: Optional[List[SubsystemStatus]] = None
    ) -> str:
        sub_l = subsystem.lower()
        st_u = status.upper()
        if st_u == "DOWN":
            if sub_l in TIER_0_SUBSYSTEMS:
                return IncidentSeverity.P0.value
            if sub_l in TIER_1_SUBSYSTEMS:
                return IncidentSeverity.P1.value
            if sub_l in TIER_2_SUBSYSTEMS and all_signals:
                ai_sigs = [s for s in all_signals if s.subsystem.lower() in {"groq_api", "ollama", "gemini_api", "pytorch_inference"}]
                if ai_sigs and all(s.status.upper() == "DOWN" for s in ai_sigs):
                    return IncidentSeverity.P1.value
            return IncidentSeverity.P2.value
        if st_u == "DEGRADED":
            if sub_l in TIER_0_SUBSYSTEMS:
                return IncidentSeverity.P1.value
            if sub_l in TIER_1_SUBSYSTEMS:
                return IncidentSeverity.P2.value
            return IncidentSeverity.P3.value
        return IncidentSeverity.P4.value

    def correlate(
        self,
        signals: List[SubsystemStatus],
        active_incidents: List[GuardianIncident],
        source_engine: str = "sentinel",
    ) -> List[CorrelatedIncidentCandidate]:
        anomalies = [s for s in signals if s.status.upper() in {"DOWN", "DEGRADED"}]
        if not anomalies:
            return []

        candidates: List[CorrelatedIncidentCandidate] = []
        handled: Set[str] = set()
        root_causes_present = {
            a.subsystem.lower() for a in anomalies
            if a.subsystem.lower() in TIER_0_SUBSYSTEMS and a.status.upper() == "DOWN"
        }

        for anomaly in anomalies:
            sub = anomaly.subsystem.lower()
            if sub in handled:
                continue
            parent_root = CASCADE_ROOT_CAUSES.get(sub)
            if parent_root and parent_root in root_causes_present:
                handled.add(sub)
                continue

            existing = next((inc for inc in active_incidents if sub in [s.lower() for s in (inc.affected_subsystems or [])]), None)
            severity = self.calculate_severity(sub, anomaly.status, signals)
            affected_subsystems = [sub]
            for other in anomalies:
                other_sub = other.subsystem.lower()
                if other_sub != sub and CASCADE_ROOT_CAUSES.get(other_sub) == sub:
                    affected_subsystems.append(other_sub)
                    handled.add(other_sub)

            candidates.append(
                CorrelatedIncidentCandidate(
                    title=f"[{severity}] {sub.upper()} {anomaly.status.upper()}: {anomaly.error_message or 'Failure detected'}"[:250],
                    severity=severity,
                    affected_subsystems=affected_subsystems,
                    affected_workflows=self._map_workflows_for_subsystems(affected_subsystems),
                    root_cause_hypothesis=f"{sub.capitalize()} is {anomaly.status.upper()}. Error: {anomaly.error_message or 'Probe failed'}",
                    confidence_score=0.95 if anomaly.status.upper() == "DOWN" else 0.80,
                    initial_telemetry={
                        "anomaly_subsystem": sub,
                        "status": anomaly.status,
                        "latency_ms": anomaly.latency_ms,
                        "error_message": anomaly.error_message,
                        "metrics": anomaly.metrics,
                        "checked_at": anomaly.checked_at,
                    },
                    source_engine=source_engine,
                    existing_incident_id=str(existing.id) if existing else None,
                )
            )
            handled.add(sub)

        return candidates

    @staticmethod
    def _map_workflows_for_subsystems(subsystems: List[str]) -> List[str]:
        mapping = {
            "postgres": ["case_intake", "evidence_vault", "bank_escalation"],
            "redis": ["event_streams", "rate_limiting"],
            "outbox": ["bank_escalation", "notifications"],
            "groq_api": ["ai_threat_analysis"],
            "ollama": ["offline_ai_analysis"],
            "neo4j": ["mule_graph", "campaign_clustering"],
        }
        wfs: Set[str] = set()
        for s in subsystems:
            wfs.update(mapping.get(s.lower(), []))
        return sorted(wfs)
