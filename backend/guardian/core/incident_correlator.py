"""
Guardian Incident Correlator
=============================
Processes raw telemetry signals and anomaly reports from Guardian engines,
groups related technical symptoms into meaningful incidents, determines incident
severity, and prevents alert storms through deterministic correlation.

Operating rules:
  1. Deduplicate: Multiple signals for the same failing subsystem within an active
     incident lifecycle are correlated into the existing incident.
  2. Root cause identification: Downstream cascade failures (e.g., Outbox failing
     because PostgreSQL is down) are grouped under the primary root cause.
  3. Deterministic severity scoring:
     - P0: Core persistence (PostgreSQL) or state store (Redis) is completely DOWN.
     - P1: Critical business pipeline (Outbox, Bank Gateway, Evidence Vault) DOWN,
          or all AI inference engines DOWN (triggers ANALYSIS_DEGRADED).
     - P2: Single AI engine DOWN with fallback available, or secondary service degraded.
     - P3: Elevated latency, partial degradation, non-blocking warning.
     - P4: Informational telemetry anomalies or low-confidence deviations.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from guardian.models.incident import IncidentSeverity, IncidentStatus, GuardianIncident
from guardian.schemas.events import SubsystemStatus

logger = logging.getLogger(__name__)


# Priority / Criticality tiers of subsystems
TIER_0_SUBSYSTEMS = {"postgres", "redis", "database", "auth"}
TIER_1_SUBSYSTEMS = {"outbox", "bank_gateway", "evidence_vault", "payment_reconciliation"}
TIER_2_SUBSYSTEMS = {"groq_api", "ollama", "gemini_api", "pytorch_inference", "neo4j"}
TIER_3_SUBSYSTEMS = {"email_smtp", "sms_gateway", "slack_notifications", "metrics_exporter"}

# Known dependency cascades (Child -> Parent Root Cause)
CASCADE_ROOT_CAUSES = {
    "outbox": "postgres",
    "case_assignment": "postgres",
    "auth": "postgres",
    "payment_reconciliation": "postgres",
    "redis_streams": "redis",
}


@dataclass
class CorrelatedIncidentCandidate:
    """A synthesized incident proposal ready to be created or updated."""
    title: str
    severity: str
    affected_subsystems: List[str]
    affected_workflows: List[str]
    root_cause_hypothesis: str
    confidence_score: float
    initial_telemetry: Dict[str, Any]
    source_engine: str
    existing_incident_id: Optional[str] = None  # Populated if this attaches to an active incident


class IncidentCorrelator:
    """
    Central correlation engine for Guardian Core.
    Transforms raw health signals into prioritized, correlated incident candidates.
    """

    def __init__(self) -> None:
        self._logger = logging.getLogger("guardian.core.incident_correlator")

    def calculate_severity(
        self,
        subsystem: str,
        status: str,
        all_signals: Optional[List[SubsystemStatus]] = None
    ) -> str:
        """
        Determines the appropriate severity level for a subsystem failure.
        """
        subsystem_lower = subsystem.lower()
        status_upper = status.upper()

        if status_upper == "DOWN":
            if subsystem_lower in TIER_0_SUBSYSTEMS:
                return IncidentSeverity.P0.value
            if subsystem_lower in TIER_1_SUBSYSTEMS:
                return IncidentSeverity.P1.value
            
            # Special check for AI subsystems: if ALL AI models are down, escalate to P1
            if subsystem_lower in TIER_2_SUBSYSTEMS and all_signals:
                ai_signals = [
                    s for s in all_signals 
                    if s.subsystem.lower() in {"groq_api", "ollama", "gemini_api", "pytorch_inference"}
                ]
                if ai_signals and all(s.status.upper() == "DOWN" for s in ai_signals):
                    return IncidentSeverity.P1.value
                return IncidentSeverity.P2.value

            return IncidentSeverity.P2.value

        if status_upper == "DEGRADED":
            if subsystem_lower in TIER_0_SUBSYSTEMS:
                return IncidentSeverity.P1.value
            if subsystem_lower in TIER_1_SUBSYSTEMS:
                return IncidentSeverity.P2.value
            return IncidentSeverity.P3.value

        return IncidentSeverity.P4.value

    def correlate(
        self,
        signals: List[SubsystemStatus],
        active_incidents: List[GuardianIncident],
        source_engine: str = "sentinel"
    ) -> List[CorrelatedIncidentCandidate]:
        """
        Correlates a batch of subsystem signals against active platform incidents.
        Filters out healthy signals, groups symptoms, maps root causes,
        and matches against existing active incidents to prevent duplicate alerts.
        """
        anomalies = [s for s in signals if s.status.upper() in {"DOWN", "DEGRADED"}]
        if not anomalies:
            return []

        candidates: List[CorrelatedIncidentCandidate] = []
        handled_subsystems: Set[str] = set()

        # Step 1: Detect known primary root causes first (e.g. Postgres, Redis)
        root_causes_present = set()
        for anomaly in anomalies:
            sub = anomaly.subsystem.lower()
            if sub in TIER_0_SUBSYSTEMS and anomaly.status.upper() == "DOWN":
                root_causes_present.add(sub)

        # Step 2: Group anomalies
        for anomaly in anomalies:
            sub = anomaly.subsystem.lower()
            if sub in handled_subsystems:
                continue

            # Check if this anomaly is a cascade symptom of an already detected root cause
            parent_root = CASCADE_ROOT_CAUSES.get(sub)
            if parent_root and parent_root in root_causes_present:
                self._logger.info(
                    f"Subsystem {sub} anomaly suppressed as cascade from {parent_root}"
                )
                handled_subsystems.add(sub)
                continue

            # Check if an active incident already exists for this subsystem
            existing_incident = self._find_active_incident_for_subsystem(sub, active_incidents)
            
            severity = self.calculate_severity(sub, anomaly.status, signals)
            affected_subsystems = [sub]
            
            # Find any cascaded subsystems to group together
            for other in anomalies:
                other_sub = other.subsystem.lower()
                if other_sub != sub and CASCADE_ROOT_CAUSES.get(other_sub) == sub:
                    affected_subsystems.append(other_sub)
                    handled_subsystems.add(other_sub)

            affected_workflows = self._map_workflows_for_subsystems(affected_subsystems)
            confidence = 0.95 if anomaly.status.upper() == "DOWN" else 0.80

            hypothesis = (
                f"{sub.capitalize()} is {anomaly.status.upper()}. "
                f"Impacted subsystems: {', '.join(affected_subsystems)}. "
                f"Error: {anomaly.error_message or 'Health check probe failed'}"
            )

            title = f"[{severity}] {sub.upper()} {anomaly.status.upper()}: {anomaly.error_message or 'Failure detected'}"[:250]

            candidate = CorrelatedIncidentCandidate(
                title=title,
                severity=severity,
                affected_subsystems=affected_subsystems,
                affected_workflows=affected_workflows,
                root_cause_hypothesis=hypothesis,
                confidence_score=confidence,
                initial_telemetry={
                    "anomaly_subsystem": sub,
                    "status": anomaly.status,
                    "latency_ms": anomaly.latency_ms,
                    "error_message": anomaly.error_message,
                    "metrics": anomaly.metrics,
                    "checked_at": anomaly.checked_at,
                },
                source_engine=source_engine,
                existing_incident_id=str(existing_incident.id) if existing_incident else None
            )

            candidates.append(candidate)
            handled_subsystems.add(sub)

        return candidates

    def _find_active_incident_for_subsystem(
        self,
        subsystem: str,
        active_incidents: List[GuardianIncident]
    ) -> Optional[GuardianIncident]:
        """
        Searches active incidents to find if one already tracks this subsystem failure.
        Active states are: DETECTED, TRIAGING, RECOVERING, VERIFYING, ESCALATED.
        """
        closed_states = {IncidentStatus.RESOLVED.value, IncidentStatus.CLOSED.value, IncidentStatus.FALSE_POSITIVE.value}
        for inc in active_incidents:
            if inc.status in closed_states:
                continue
            affected = [s.lower() for s in (inc.affected_subsystems or [])]
            if subsystem.lower() in affected:
                return inc
        return None

    def _map_workflows_for_subsystems(self, subsystems: List[str]) -> List[str]:
        """
        Maps technical subsystems to core Digital Rakshak business workflows.
        """
        workflows: Set[str] = set()
        subsystem_workflow_map = {
            "postgres": [
                "citizen_fraud_reporting",
                "case_management",
                "bank_escalation",
                "outbox_processing",
                "evidence_storage"
            ],
            "redis": [
                "rate_limiting",
                "session_management",
                "event_streaming",
                "celery_tasks"
            ],
            "outbox": ["transactional_outbox_processing", "institutional_callbacks"],
            "bank_gateway": ["bank_escalation", "freeze_protocol_ack"],
            "evidence_vault": ["evidence_preservation", "statutory_cert_audit"],
            "groq_api": ["threat_analysis", "citizen_ai_chat"],
            "ollama": ["local_threat_inference", "citizen_ai_chat"],
            "gemini_api": ["multimodal_threat_analysis"],
            "neo4j": ["attack_dna_graph", "mule_account_clustering"],
            "auth": ["user_login", "investigator_workbench_access"],
        }

        for sub in subsystems:
            mapped = subsystem_workflow_map.get(sub.lower(), [])
            workflows.update(mapped)

        return sorted(list(workflows))
