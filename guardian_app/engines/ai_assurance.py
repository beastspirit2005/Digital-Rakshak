"""Engine 5 — AI Assurance Guardian Engine."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from guardian_app.clients.platform_client import platform_client
from guardian_app.core.engine_base import GuardianEngineBase
from guardian_app.db.models.recovery import RiskLevel


class AIAssuranceGuardianEngine(GuardianEngineBase):
    ENGINE_NAME = "ai_assurance_guardian"
    ENGINE_VERSION = "2.0.0"
    DESCRIPTION = "Supervises AI provider availability and ANALYSIS_DEGRADED fail-safe state"

    def __init__(self) -> None:
        super().__init__()
        self._analysis_degraded_active: bool = False

    async def inspect(self) -> Dict[str, Any]:
        telemetry: Dict[str, Any] = {
            "subsystem": "ai_inference",
            "providers": {},
            "analysis_degraded_active": self._analysis_degraded_active,
            "metrics": {},
            "error_message": None,
        }
        try:
            snap = await platform_client.fetch_platform_telemetry()
            ai = snap.get("ai_providers", {})
            self._analysis_degraded_active = bool(ai.get("analysis_degraded", False))
            telemetry["analysis_degraded_active"] = self._analysis_degraded_active
            telemetry["providers"] = {
                "groq": {"status": "HEALTHY" if ai.get("groq_configured") else "DOWN"},
                "ollama": {"status": "HEALTHY" if ai.get("ollama_reachable") else "DOWN"},
            }
        except Exception as exc:
            telemetry["error_message"] = str(exc)
        return telemetry

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        providers = telemetry.get("providers", {})
        groq_st = providers.get("groq", {}).get("status")
        ollama_st = providers.get("ollama", {}).get("status")
        if groq_st == "DOWN" and ollama_st == "DOWN":
            return {
                "anomaly_type": "ALL_AI_PROVIDERS_UNAVAILABLE",
                "confidence": 1.0,
                "affected_subsystems": ["groq_api", "ollama"],
                "suggested_severity": "P1",
                "hypothesis": "Both Groq cloud AI and local Ollama are unavailable",
                "supporting_metrics": providers,
            }
        return None

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        if diagnosis.get("anomaly_type") == "ALL_AI_PROVIDERS_UNAVAILABLE":
            return [{
                "action_type": "ACTIVATE_ANALYSIS_DEGRADED",
                "risk_level": RiskLevel.LOW.value,
                "description": "Activate ANALYSIS_DEGRADED fail-safe state to prevent blind SAFE results",
                "parameters": {"target_subsystem": "ai_inference"},
            }]
        return []

    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        action_type, parameters = self._authorize_execution(action, approval_token)
        if action_type == "ACTIVATE_ANALYSIS_DEGRADED":
            self._analysis_degraded_active = True
            return {"success": True, "action_type": action_type, "parameters": parameters, "analysis_degraded": True}
        if action_type == "DEACTIVATE_ANALYSIS_DEGRADED":
            self._analysis_degraded_active = False
            return {"success": True, "action_type": action_type, "parameters": parameters, "analysis_degraded": False}
        return {"success": False, "action_type": action_type, "parameters": parameters, "error": f"Unsupported: {action_type}"}

    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        action_type, _ = self._unpack_action_result(action_result)
        if action_type == "ACTIVATE_ANALYSIS_DEGRADED":
            return {"passed": self._analysis_degraded_active is True, "reason": "Verified ANALYSIS_DEGRADED active"}
        if action_type == "DEACTIVATE_ANALYSIS_DEGRADED":
            return {"passed": self._analysis_degraded_active is False, "reason": "Verified normal mode resumed"}
        return {"passed": False, "reason": f"No verification strategy for {action_type}"}

    async def report_health(self) -> Dict[str, Any]:
        return {
            "status": "DEGRADED" if self._analysis_degraded_active else "HEALTHY",
            "engine": self.ENGINE_NAME,
            "version": self.ENGINE_VERSION,
            "analysis_degraded": self._analysis_degraded_active,
            "checked_at": time.time(),
        }
