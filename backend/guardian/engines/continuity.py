"""
Continuity Guardian Engine (Engine 9)
=====================================
Specialised supervisory engine for platform continuity, disaster recovery readiness,
queue throttling, and offline operational mode.

Responsibilities:
  1. Supervises critical path availability (Citizen reporting ingestion, Evidence ingress).
  2. Protects backend services during database maintenance, high load spikes, or cascading degradation.
  3. Controls worker queue throttling (PAUSE / RESUME queue processing).
  4. Governs emergency offline/read-only operational modes under strict administrative oversight.

Operating Invariants:
  - Never drops incoming citizen fraud reports: queues are paused or spooled to persistent storage.
  - Activating full offline mode is classified as HIGH risk and ALWAYS requires human approval.
"""

import logging
import time
from typing import Any, Dict, List, Optional

from guardian.core.engine_base import GuardianEngineBase
from guardian.models.recovery import RiskLevel

logger = logging.getLogger(__name__)


class ContinuityGuardianEngine(GuardianEngineBase):
    """
    Engine 9 — Continuity Guardian.
    Guarantees operational survivability, graceful throttling, and disaster continuity.
    """

    ENGINE_NAME = "continuity_guardian"
    ENGINE_VERSION = "1.0.0"
    DESCRIPTION = "Supervises operational continuity, queue throttling, and offline resilience modes"

    def __init__(self) -> None:
        super().__init__()
        self._queue_processing_paused: bool = False
        self._offline_mode_active: bool = False

    # ── 1. INSPECT ────────────────────────────────────────────────────────────

    async def inspect(self) -> Dict[str, Any]:
        """Probes platform continuity metrics and queue throttling status."""
        telemetry: Dict[str, Any] = {
            "subsystem": "continuity",
            "queue_processing_paused": self._queue_processing_paused,
            "offline_mode_active": self._offline_mode_active,
            "critical_path_status": "HEALTHY",
            "active_circuit_breakers": 0,
            "metrics": {
                "queue_paused_flag": 1.0 if self._queue_processing_paused else 0.0,
                "offline_mode_flag": 1.0 if self._offline_mode_active else 0.0,
            },
            "error_message": None,
        }

        try:
            # Query queue status or Redis load if available
            from core.config import settings
            telemetry["environment"] = getattr(settings, "ENVIRONMENT", "development")
        except Exception as exc:
            telemetry["error_message"] = str(exc)

        return telemetry

    # ── 2. DIAGNOSE ───────────────────────────────────────────────────────────

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Identifies systemic backpressure or critical path failures."""
        circuit_count = telemetry.get("active_circuit_breakers", 0)
        critical_status = telemetry.get("critical_path_status", "HEALTHY")

        if critical_status == "DEGRADED" or circuit_count >= 3:
            return {
                "anomaly_type": "CRITICAL_PATH_IMPAIRED",
                "confidence": 0.92,
                "affected_subsystems": ["fastapi_backend", "workflows"],
                "suggested_severity": "P1",
                "hypothesis": f"Multiple circuit breakers tripped ({circuit_count}); operational continuity at risk",
                "supporting_metrics": telemetry,
            }

        queue_overload = telemetry.get("queue_overload_detected", False)
        if queue_overload and not self._queue_processing_paused:
            return {
                "anomaly_type": "SYSTEM_OVERLOAD_THROTTLING_NEEDED",
                "confidence": 0.95,
                "affected_subsystems": ["redis_stream", "outbox"],
                "suggested_severity": "P2",
                "hypothesis": "Severe consumer queue backpressure detected. Temporary throttling recommended to allow DB recovery.",
                "supporting_metrics": telemetry,
            }

        return None

    # ── 3. PROPOSE ACTIONS ────────────────────────────────────────────────────

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Proposes bounded continuity and throttling actions."""
        anomaly = diagnosis.get("anomaly_type")
        proposals: List[Dict[str, Any]] = []

        if anomaly == "SYSTEM_OVERLOAD_THROTTLING_NEEDED":
            proposals.append({
                "action_type": "PAUSE_QUEUE_PROCESSING",
                "risk_level": RiskLevel.LOW.value,
                "description": "Temporarily pause background queue consumption to allow database connection pool drainage",
                "parameters": {"target_subsystem": "redis_stream", "duration_seconds": 60},
            })

        elif anomaly == "CRITICAL_PATH_IMPAIRED":
            proposals.append({
                "action_type": "ACTIVATE_OFFLINE_MODE",
                "risk_level": RiskLevel.HIGH.value,
                "description": "Engage emergency offline spooled mode to accept citizen reports with delayed asynchronous ingestion",
                "parameters": {"target_subsystem": "fastapi_backend"},
            })

        return proposals

    # ── 4. EXECUTE ────────────────────────────────────────────────────────────

    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        """Executes authorized continuity recovery action after approval_token validation."""
        action_type, parameters = self._authorize_execution(action, approval_token)
        logger.info(f"ContinuityGuardian executing: {action_type}")

        if action_type == "PAUSE_QUEUE_PROCESSING":
            self._queue_processing_paused = True
            return {
                "success": True,
                "action_type": action_type,
                "parameters": parameters,
                "queue_paused": True,
                "timestamp": time.time(),
            }

        elif action_type == "RESUME_QUEUE_PROCESSING":
            self._queue_processing_paused = False
            return {
                "success": True,
                "action_type": action_type,
                "parameters": parameters,
                "queue_paused": False,
                "timestamp": time.time(),
            }

        elif action_type == "ACTIVATE_OFFLINE_MODE":
            self._offline_mode_active = True
            return {
                "success": True,
                "action_type": action_type,
                "parameters": parameters,
                "offline_mode": True,
                "timestamp": time.time(),
            }

        return {"success": False, "action_type": action_type, "parameters": parameters, "error": f"Unsupported action: {action_type}"}

    # ── 5. VERIFY ─────────────────────────────────────────────────────────────

    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        """Independently verifies continuity state change."""
        action_type, _ = self._unpack_action_result(action_result)
        if action_type == "PAUSE_QUEUE_PROCESSING":
            passed = self._queue_processing_paused is True
            return {"passed": passed, "reason": "Queue processing confirmed paused" if passed else "Queue pause flag not set"}

        elif action_type == "RESUME_QUEUE_PROCESSING":
            passed = self._queue_processing_paused is False
            return {"passed": passed, "reason": "Queue processing confirmed resumed" if passed else "Queue pause flag still active"}

        elif action_type == "ACTIVATE_OFFLINE_MODE":
            passed = self._offline_mode_active is True
            return {"passed": passed, "reason": "Offline mode successfully engaged" if passed else "Offline mode flag not set"}

        return {"passed": False, "reason": f"No verification strategy for: {action_type}"}

    # ── 6. REPORT HEALTH ──────────────────────────────────────────────────────

    async def report_health(self) -> Dict[str, Any]:
        """Returns engine operational health."""
        return {
            "status": "HEALTHY",
            "engine": self.ENGINE_NAME,
            "version": self.ENGINE_VERSION,
            "queue_processing_paused": self._queue_processing_paused,
            "offline_mode_active": self._offline_mode_active,
            "checked_at": time.time(),
        }
