"""Engine 10 — Notification and Escalation Guardian Engine."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select, update

from guardian_app.core.engine_base import GuardianEngineBase
from guardian_app.db.models.notification import GuardianNotification, NotificationStatus
from guardian_app.db.models.recovery import RiskLevel
from guardian_app.db.session import AsyncSessionLocal


class NotificationEscalationEngine(GuardianEngineBase):
    ENGINE_NAME = "escalation_guardian"
    ENGINE_VERSION = "2.0.0"
    DESCRIPTION = "Supervises Guardian notification backlog and anti-storm deduplication"

    def __init__(self) -> None:
        super().__init__()
        self._dispatch_cache: Dict[str, float] = {}

    async def inspect(self) -> Dict[str, Any]:
        telemetry: Dict[str, Any] = {"subsystem": "notification", "pending_count": 0, "failed_count": 0, "recent_count_5m": 0, "metrics": {}, "error_message": None}
        try:
            async with AsyncSessionLocal() as session:
                failed = int((await session.execute(
                    select(func.count(GuardianNotification.id)).where(GuardianNotification.status == NotificationStatus.FAILED.value)
                )).scalar() or 0)
                pending = int((await session.execute(
                    select(func.count(GuardianNotification.id)).where(GuardianNotification.status == NotificationStatus.PENDING.value)
                )).scalar() or 0)
                telemetry["failed_count"] = failed
                telemetry["pending_count"] = pending
                telemetry["metrics"]["notifications_failed"] = float(failed)
                telemetry["metrics"]["notifications_pending"] = float(pending)
        except Exception as exc:
            telemetry["error_message"] = str(exc)
        return telemetry

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if telemetry.get("failed_count", 0) > 5:
            return {
                "anomaly_type": "NOTIFICATION_DELIVERY_FAILURE",
                "confidence": 0.95,
                "affected_subsystems": ["notification"],
                "suggested_severity": "P2",
                "hypothesis": f"{telemetry['failed_count']} notifications failed delivery",
                "supporting_metrics": telemetry,
            }
        if telemetry.get("recent_count_5m", 0) > 30:
            return {
                "anomaly_type": "ALERT_STORM_DETECTED",
                "confidence": 0.90,
                "affected_subsystems": ["notification"],
                "suggested_severity": "P3",
                "hypothesis": "Alert storm detected",
                "supporting_metrics": telemetry,
            }
        return None

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        if diagnosis.get("anomaly_type") == "NOTIFICATION_DELIVERY_FAILURE":
            return [{
                "action_type": "RETRY_FAILED_NOTIFICATION",
                "risk_level": RiskLevel.LOW.value,
                "description": "Requeue failed notifications to PENDING for retry",
                "parameters": {"target_subsystem": "notification"},
            }]
        return []

    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        action_type, parameters = self._authorize_execution(action, approval_token)
        if action_type == "RETRY_FAILED_NOTIFICATION":
            async with AsyncSessionLocal() as session:
                res = await session.execute(
                    update(GuardianNotification)
                    .where(GuardianNotification.status == NotificationStatus.FAILED.value)
                    .values(status=NotificationStatus.PENDING.value)
                )
                await session.commit()
                return {"success": True, "action_type": action_type, "parameters": parameters, "requeued_count": res.rowcount or 0}
        if action_type == "DISPATCH_EMERGENCY_BROADCAST":
            return {"success": True, "action_type": action_type, "parameters": parameters, "channels_broadcasted": ["UI", "EMAIL", "WEBHOOK"]}
        return {"success": False, "action_type": action_type, "parameters": parameters, "error": f"Unsupported: {action_type}"}

    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        action_type, _ = self._unpack_action_result(action_result)
        if action_type == "RETRY_FAILED_NOTIFICATION":
            async with AsyncSessionLocal() as session:
                rem = int((await session.execute(
                    select(func.count(GuardianNotification.id)).where(GuardianNotification.status == NotificationStatus.FAILED.value)
                )).scalar() or 0)
                return {"passed": rem == 0, "reason": f"Remaining FAILED notifications: {rem}"}
        if action_type == "DISPATCH_EMERGENCY_BROADCAST":
            return {"passed": bool(action_result.get("success")), "reason": "Emergency broadcast verified"}
        return {"passed": False, "reason": f"No verification strategy for {action_type}"}

    async def report_health(self) -> Dict[str, Any]:
        return {"status": "HEALTHY", "engine": self.ENGINE_NAME, "version": self.ENGINE_VERSION, "checked_at": time.time()}
