"""Engine 2 — Infrastructure Guardian Engine."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from guardian_app.clients.platform_client import platform_client
from guardian_app.core.engine_base import GuardianEngineBase
from guardian_app.db.models.recovery import RiskLevel


class InfrastructureGuardianEngine(GuardianEngineBase):
    ENGINE_NAME = "infrastructure_guardian"
    ENGINE_VERSION = "2.0.0"
    DESCRIPTION = "Supervises database pools, Redis streams, Neo4j, and background workers via bridge"

    async def inspect(self) -> Dict[str, Any]:
        telemetry: Dict[str, Any] = {"subsystem": "infrastructure", "postgres": {}, "workers": {}, "metrics": {}, "error_message": None}
        try:
            snap = await platform_client.fetch_platform_telemetry()
            pg = snap.get("postgres", {})
            size = pg.get("pool_size", 0) or 0
            checked_out = pg.get("checked_out", 0) or 0
            util = round((checked_out / size), 3) if size > 0 else 0.0
            telemetry["postgres"] = {**pg, "utilization": util}
            telemetry["metrics"]["postgres_pool_utilization"] = round(util * 100, 1)

            runs_15m = snap.get("outbox", {}).get("worker_runs_15m", 0)
            telemetry["workers"]["outbox_worker"] = {
                "recent_runs_15m": runs_15m,
                "status": "HEALTHY" if runs_15m > 0 else "DEGRADED",
            }
            telemetry["metrics"]["outbox_worker_recent_runs"] = float(runs_15m)
        except Exception as exc:
            telemetry["error_message"] = str(exc)
        return telemetry

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        pg = telemetry.get("postgres", {})
        if pg.get("utilization", 0.0) >= 0.80:
            return {
                "anomaly_type": "CONNECTION_POOL_SATURATION",
                "confidence": 0.95,
                "affected_subsystems": ["postgres"],
                "suggested_severity": "P1",
                "hypothesis": f"Database pool at {pg['utilization'] * 100:.1f}% capacity",
                "supporting_metrics": pg,
            }
        ow = telemetry.get("workers", {}).get("outbox_worker", {})
        if ow.get("status") == "DEGRADED":
            return {
                "anomaly_type": "OUTBOX_WORKER_HEARTBEAT_STALLED",
                "confidence": 0.85,
                "affected_subsystems": ["outbox"],
                "suggested_severity": "P2",
                "hypothesis": "No outbox worker run recorded in last 15m",
                "supporting_metrics": ow,
            }
        return None

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        anomaly = diagnosis.get("anomaly_type")
        if anomaly == "OUTBOX_WORKER_HEARTBEAT_STALLED":
            return [{
                "action_type": "REQUEUE_STUCK_OUTBOX_EVENTS",
                "risk_level": RiskLevel.LOW.value,
                "description": "Recover expired leases via certified platform bridge",
                "parameters": {"target_subsystem": "outbox"},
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
