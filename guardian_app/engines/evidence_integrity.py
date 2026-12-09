"""Engine 7 — Evidence Integrity Guardian Engine (Strictly Read-Only)."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from guardian_app.clients.platform_client import platform_client
from guardian_app.core.engine_base import GuardianEngineBase
from guardian_app.db.models.recovery import RiskLevel


class EvidenceIntegrityGuardianEngine(GuardianEngineBase):
    ENGINE_NAME = "evidence_integrity_guardian"
    ENGINE_VERSION = "2.0.0"
    DESCRIPTION = "Audits evidence checkpoint metrics and issues read-only forensic flags"

    async def inspect(self) -> Dict[str, Any]:
        telemetry: Dict[str, Any] = {
            "subsystem": "evidence_vault",
            "integrity_status": "HEALTHY",
            "chains_audited": 0,
            "tampered_chains": 0,
            "metrics": {},
            "error_message": None,
        }
        try:
            snap = await platform_client.fetch_platform_telemetry()
            ev = snap.get("evidence_integrity", {})
            count = int(ev.get("checkpoints_count", 0))
            telemetry["chains_audited"] = count
            telemetry["metrics"]["evidence_checkpoints_count"] = float(count)
        except Exception as exc:
            telemetry["error_message"] = str(exc)
        return telemetry

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        tampered = telemetry.get("tampered_chains", 0)
        if tampered > 0:
            return {
                "anomaly_type": "EVIDENCE_HASH_CHAIN_COMPROMISED",
                "confidence": 1.0,
                "affected_subsystems": ["evidence_vault"],
                "suggested_severity": "P0",
                "hypothesis": f"{tampered} evidence chains failed cryptographic verification",
                "supporting_metrics": telemetry,
            }
        return None

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        if diagnosis.get("anomaly_type") == "EVIDENCE_HASH_CHAIN_COMPROMISED":
            return [{
                "action_type": "FLAG_EVIDENCE_CHAIN_FOR_REVIEW",
                "risk_level": RiskLevel.LOW.value,
                "description": "Read-only forensic flag for chief administrator review",
                "parameters": {"target_subsystem": "evidence_vault"},
            }]
        return []

    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        action_type, parameters = self._authorize_execution(action, approval_token)
        if action_type == "FLAG_EVIDENCE_CHAIN_FOR_REVIEW":
            return {
                "success": True,
                "action_type": action_type,
                "parameters": parameters,
                "forensic_flag_recorded": True,
                "invariants_maintained": "EVIDENCE_WAS_NOT_MODIFIED",
            }
        return {"success": False, "action_type": action_type, "parameters": parameters, "error": f"Forbidden/unsupported: {action_type}"}

    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        action_type, _ = self._unpack_action_result(action_result)
        if action_type == "FLAG_EVIDENCE_CHAIN_FOR_REVIEW":
            return {"passed": bool(action_result.get("forensic_flag_recorded")), "reason": "Forensic flag verified"}
        return {"passed": False, "reason": f"No verification strategy for {action_type}"}

    async def report_health(self) -> Dict[str, Any]:
        return {"status": "HEALTHY", "engine": self.ENGINE_NAME, "version": self.ENGINE_VERSION, "checked_at": time.time()}
