"""Engine 4 — Workflow Guardian Engine."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from guardian_app.clients.platform_client import platform_client
from guardian_app.core.engine_base import GuardianEngineBase
from guardian_app.db.models.recovery import RiskLevel


class WorkflowGuardianEngine(GuardianEngineBase):
    ENGINE_NAME = "workflow_guardian"
    ENGINE_VERSION = "2.0.0"
    DESCRIPTION = "Supervises outbox pipelines and bank escalation SLA via minimal bridge counts"

    async def inspect(self) -> Dict[str, Any]:
        telemetry: Dict[str, Any] = {"subsystem": "workflows", "outbox": {}, "bank_escalation": {}, "metrics": {}, "error_message": None}
        try:
            snap = await platform_client.fetch_platform_telemetry()
            outbox = snap.get("outbox", {})
            bank = snap.get("bank_escalations", {})
            dlq_count = int(outbox.get("failed_count", 0))
            pending_count = int(outbox.get("pending_count", 0))
            stuck = int(bank.get("stalled_30m_count", 0))
            telemetry["outbox"] = {"status": "DEGRADED" if dlq_count > 5 else "HEALTHY", "dlq_count": dlq_count, "pending_count": pending_count}
            telemetry["bank_escalation"] = {"status": "DEGRADED" if stuck > 0 else "HEALTHY", "stuck_escalations_30m": stuck}
            telemetry["metrics"]["outbox_dlq_count"] = float(dlq_count)
            telemetry["metrics"]["stuck_bank_escalations"] = float(stuck)
        except Exception as exc:
            telemetry["error_message"] = str(exc)
        return telemetry

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        outbox = telemetry.get("outbox", {})
        if outbox.get("dlq_count", 0) >= 10:
            return {
                "anomaly_type": "OUTBOX_DLQ_ACCUMULATION",
                "confidence": 0.95,
                "affected_subsystems": ["outbox"],
                "suggested_severity": "P1",
                "hypothesis": f"Outbox DLQ threshold exceeded ({outbox['dlq_count']} failed)",
                "supporting_metrics": outbox,
            }
        bank = telemetry.get("bank_escalation", {})
        if bank.get("stuck_escalations_30m", 0) >= 5:
            return {
                "anomaly_type": "BANK_ESCALATION_STALLED",
                "confidence": 0.90,
                "affected_subsystems": ["bank_gateway"],
                "suggested_severity": "P2",
                "hypothesis": f"{bank['stuck_escalations_30m']} bank escalations unacknowledged past SLA",
                "supporting_metrics": bank,
            }
        return None

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        anomaly = diagnosis.get("anomaly_type")
        if anomaly == "OUTBOX_DLQ_ACCUMULATION":
            return [{
                "action_type": "REQUEUE_STUCK_OUTBOX_EVENTS",
                "risk_level": RiskLevel.LOW.value,
                "description": "Requeue stalled outbox events",
                "parameters": {"target_subsystem": "outbox"},
            }]
        if anomaly == "BANK_ESCALATION_STALLED":
            return [{
                "action_type": "OPEN_CIRCUIT_BREAKER",
                "risk_level": RiskLevel.LOW.value,
                "description": "Trip protective circuit breaker for unresponsive gateway",
                "parameters": {"target_subsystem": "bank_gateway"},
            }]
        return []

    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        action_type, parameters = self._authorize_execution(action, approval_token)
        return {"success": False, "action_type": action_type, "parameters": parameters, "error": "Remote actions disabled at L0"}

    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        action_type, _ = self._unpack_action_result(action_result)
        return {"passed": False, "reason": f"Verification unavailable at L0 for {action_type}"}

    async def report_health(self) -> Dict[str, Any]:
        return {"status": "HEALTHY", "engine": self.ENGINE_NAME, "version": self.ENGINE_VERSION, "checked_at": time.time()}
