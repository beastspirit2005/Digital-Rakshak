"""
Guardian Engine Base Class
===========================
Every Guardian engine MUST inherit GuardianEngineBase and implement all
six lifecycle methods. The coordinator will only dispatch to engines that
pass the isinstance check against this ABC.

Lifecycle contract:
    1. inspect()          → collect raw telemetry from the supervised subsystem
    2. diagnose()         → analyse telemetry; return None if no anomaly detected
    3. propose_actions()  → generate bounded, reversible recovery proposals
    4. execute()          → run a pre-approved, allowlisted action
    5. verify()           → independently confirm recovery succeeded
    6. report_health()    → return self-health of this engine (meta-monitoring)

An engine MUST NOT:
    - Modify the financial ledger or evidence hash chain.
    - Issue statutory certificates or legal notices.
    - Expand its own permissions or the coordinator's permissions.
    - Skip the verify() step before marking an incident as RESOLVED.
    - Cache or reuse a stale approval_token across different action calls.
"""

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from guardian.schemas.events import GuardianEventEnvelope


logger = logging.getLogger(__name__)


class GuardianEngineBase(ABC):
    """
    Abstract base class defining the standard lifecycle contract for all
    Rakshak Guardian specialised engines.
    """

    # Subclasses must declare these class-level attributes.
    ENGINE_NAME:    str = "unknown"
    ENGINE_VERSION: str = "1.0.0"
    DESCRIPTION:    str = ""

    def __init__(self) -> None:
        self._logger = logging.getLogger(
            f"guardian.engines.{self.ENGINE_NAME}"
        )

    # ── Lifecycle Methods (must implement) ────────────────────────────────────

    @abstractmethod
    async def inspect(self) -> Dict[str, Any]:
        """
        Collect raw health signals and metrics from the supervised subsystem(s).

        Returns:
            A dict containing telemetry data. Schema is engine-specific.
            Must never raise — catch all exceptions internally and include
            error_message in the returned dict.

        Example return:
            {
                "subsystem": "postgres",
                "pool_size": 15,
                "checked_out": 12,
                "latency_ms": 24.3,
                "error_message": None,
            }
        """
        ...

    @abstractmethod
    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Analyse the telemetry dict from inspect() and identify failure modes.

        Returns:
            None if no anomaly detected.
            A diagnosis dict if an anomaly is found:
            {
                "anomaly_type": "POOL_EXHAUSTION",
                "confidence": 0.95,
                "affected_subsystems": ["postgres"],
                "suggested_severity": "P1",
                "hypothesis": "Connection pool at 80% capacity under load spike",
                "supporting_metrics": {...},
            }
        """
        ...

    @abstractmethod
    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Generate a list of bounded, reversible recovery action proposals
        based on the diagnosis. The coordinator will evaluate each proposal
        against the policy authority before allowing execution.

        Returns:
            List of action dicts (may be empty if no safe action is available):
            [
                {
                    "action_type": "REINITIALISE_CONNECTION_POOL",
                    "action_description": "Dispose and recreate the SQLAlchemy async engine pool.",
                    "risk_level": "LOW",
                    "requires_approval": False,
                    "parameters": {"pool_size": 15, "max_overflow": 10},
                    "blast_radius": ["postgres", "api"],
                    "rollback_procedure": "Restart FastAPI process to restore default pool.",
                    "max_retries": 2,
                    "cooldown_seconds": 900,
                }
            ]
        """
        ...

    @abstractmethod
    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        """
        Execute a pre-approved, allowlisted recovery operation.

        Args:
            action:         The action dict (from propose_actions).
            approval_token: One-time token issued by the policy authority proving
                            this specific action was authorised. MUST NOT be reused.

        Returns:
            Execution result dict:
            {
                "success": True,
                "action_type": "REINITIALISE_CONNECTION_POOL",
                "output": {...},
                "error_message": None,
            }

        Raises:
            ValueError: if approval_token is invalid or already consumed.
            NotImplementedError: if action_type is not in this engine's allowlist.
        """
        ...

    @abstractmethod
    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        """
        Independently verify that the target subsystem has actually recovered.
        This check MUST be independent of the action itself — it re-runs inspect()
        and validates the expected post-state.

        Returns:
            Verification result dict:
            {
                "passed": True,
                "confidence": 0.98,
                "target_subsystem": "postgres",
                "expected_state": {"pool_checked_out": "<10"},
                "actual_state": {"pool_checked_out": 3},
                "failure_reason": None,
            }
        """
        ...

    @abstractmethod
    async def report_health(self) -> Dict[str, Any]:
        """
        Return the self-health status of this engine (meta-monitoring).
        The coordinator uses this to detect stuck or crashed engines.

        Returns:
            {
                "engine_name": "SentinelEngine",
                "status": "HEALTHY",
                "last_cycle_at": "2026-11-23T00:00:00+00:00",
                "last_cycle_duration_ms": 320,
                "error_count_1h": 0,
                "note": None,
            }
        """
        ...

    # ── Helpers available to all engines ─────────────────────────────────────

    def _authorize_execution(
        self,
        action: Any,
        approval_token: Optional[str],
    ) -> tuple[str, Dict[str, Any]]:
        """
        Parses canonical action dict (`{"action_type": ..., "parameters": ...}`)
        and enforces single-use approval_token verification before any engine acts.
        """
        if not isinstance(action, dict):
            raise ValueError("action must be a dict containing 'action_type' and 'parameters'.")

        action_type = action.get("action_type")
        parameters = action.get("parameters") or {}
        if not action_type or not isinstance(action_type, str):
            raise ValueError("action dict missing valid 'action_type'.")

        from guardian.core.tokens import approval_token_authority
        approval_token_authority.verify_and_consume(
            approval_token,
            engine_name=self.ENGINE_NAME,
            action_type=action_type,
            parameters=parameters,
        )
        return action_type, parameters

    @staticmethod
    def _unpack_action_result(action_result: Any) -> tuple[str, Dict[str, Any]]:
        if not isinstance(action_result, dict):
            return "", {}
        action_type = action_result.get("action_type") or action_result.get("action") or ""
        parameters = action_result.get("parameters") or {}
        return str(action_type), parameters if isinstance(parameters, dict) else {}

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _safe_call(self, fn_name: str, error: Exception) -> Dict[str, Any]:
        """
        Utility for returning a standardised error dict when an internal
        operation raises an unexpected exception. Engines should use this
        rather than propagating raw exceptions to the coordinator.
        """
        self._logger.exception("Engine %s: unhandled error in %s: %s",
                               self.ENGINE_NAME, fn_name, error)
        return {
            "error": True,
            "error_message": str(error),
            "engine_name": self.ENGINE_NAME,
        }

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} name={self.ENGINE_NAME!r} v{self.ENGINE_VERSION}>"
