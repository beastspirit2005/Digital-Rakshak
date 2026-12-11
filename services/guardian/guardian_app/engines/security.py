"""Engine 3 — Security Guardian Engine."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from guardian_app.clients.platform_client import platform_client
from guardian_app.core.engine_base import GuardianEngineBase
from guardian_app.db.models.recovery import RiskLevel


class SecurityGuardianEngine(GuardianEngineBase):
    ENGINE_NAME = "security_guardian"
    ENGINE_VERSION = "2.0.0"
    DESCRIPTION = "Supervises authentication perimeters and security anomalies via minimal bridge counts"

    async def inspect(self) -> Dict[str, Any]:
        telemetry: Dict[str, Any] = {"subsystem": "security", "auth": {}, "metrics": {}, "error_message": None}
        try:
            snap = await platform_client.fetch_platform_telemetry()
            auth_sec = snap.get("auth_security", {})
            locked = int(auth_sec.get("locked_accounts_count", 0))
            telemetry["auth"] = {
                "status": "HEALTHY" if locked < 10 else "DEGRADED",
                "accounts_with_failed_otp": locked,
            }
            telemetry["metrics"]["locked_accounts_count"] = float(locked)
        except Exception as exc:
            telemetry["error_message"] = str(exc)
        return telemetry

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        auth = telemetry.get("auth", {})
        locked = auth.get("accounts_with_failed_otp", 0)
        if locked >= 15:
            return {
                "anomaly_type": "AUTHENTICATION_BRUTE_FORCE_SPIKE",
                "confidence": 0.90,
                "affected_subsystems": ["auth"],
                "suggested_severity": "P1",
                "hypothesis": f"Elevated authentication failure spike: {locked} accounts locked",
                "supporting_metrics": auth,
            }
        return None

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        if diagnosis.get("anomaly_type") == "AUTHENTICATION_BRUTE_FORCE_SPIKE":
            return [{
                "action_type": "FLAG_SESSION_FOR_REVIEW",
                "risk_level": RiskLevel.LOW.value,
                "description": "Flag anomalous authentication spike for admin review",
                "parameters": {"target_subsystem": "auth"},
            }]
        return []

    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        action_type, parameters = self._authorize_execution(action, approval_token)
        if action_type == "FLAG_SESSION_FOR_REVIEW":
            return {"success": True, "action_type": action_type, "parameters": parameters, "flagged_at": datetime.now(timezone.utc).isoformat()}
        return {"success": False, "action_type": action_type, "parameters": parameters, "error": f"Unsupported action: {action_type}"}

    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        action_type, _ = self._unpack_action_result(action_result)
        if action_type == "FLAG_SESSION_FOR_REVIEW":
            return {"passed": bool(action_result.get("success", False)), "reason": "Security audit flag recorded"}
        return {"passed": False, "reason": f"No verification strategy for {action_type}"}

    async def report_health(self) -> Dict[str, Any]:
        return {"status": "HEALTHY", "engine": self.ENGINE_NAME, "version": self.ENGINE_VERSION, "checked_at": time.time()}
