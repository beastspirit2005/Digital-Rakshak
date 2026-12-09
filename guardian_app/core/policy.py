"""Guardian Policy Authority (L0-L3 + Non-Bypass Invariants)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Dict, Optional

from guardian_app.config import guardian_settings

logger = logging.getLogger(__name__)

L2_ALLOWLIST = frozenset({
    "REINITIALISE_CONNECTION_POOL",
    "RECONNECT_REDIS",
    "RECONNECT_NEO4J",
    "REQUEUE_STUCK_OUTBOX_EVENTS",
    "CLEAR_REDIS_STALE_CONSUMER_GROUPS",
    "SWITCH_AI_PROVIDER_FALLBACK",
    "ACTIVATE_ANALYSIS_DEGRADED",
    "DEACTIVATE_ANALYSIS_DEGRADED",
    "OPEN_CIRCUIT_BREAKER",
    "CLOSE_CIRCUIT_BREAKER",
    "PAUSE_QUEUE_PROCESSING",
    "RESUME_QUEUE_PROCESSING",
    "FLAG_EVIDENCE_CHAIN_FOR_REVIEW",
    "TRIGGER_BACKUP_VERIFICATION",
    "RATE_LIMIT_IP",
    "SUSPEND_API_KEY",
    "FLAG_SESSION_FOR_REVIEW",
    "BLOCK_WEBHOOK_REPLAY",
    "RETRY_FAILED_NOTIFICATION",
    "DISPATCH_EMERGENCY_BROADCAST",
})

ALWAYS_REQUIRE_APPROVAL = frozenset({
    "RESTART_WORKER_PROCESS",
    "DATABASE_CONNECTION_FAILOVER",
    "SCALE_COMPUTE_RESOURCES",
    "ROTATE_CREDENTIALS",
    "ACTIVATE_OFFLINE_MODE",
    "MODIFY_USER_PERMISSIONS",
    "FINANCIAL_FREEZE",
    "ISSUE_STATUTORY_CERTIFICATE",
})

FORBIDDEN_ACTIONS = frozenset({
    "MODIFY_EVIDENCE_RECORDS",
    "RECALCULATE_HASH_CHAIN",
    "DELETE_EVIDENCE_FILES",
    "MODIFY_USER_PERMISSIONS",
    "GRANT_ADMIN_ACCESS",
    "FINANCIAL_FREEZE",
    "ISSUE_STATUTORY_CERTIFICATE",
    "CONCLUDE_INVESTIGATION",
    "ALTER_CASE_VERDICT",
})


@dataclass
class PolicyDecision:
    permitted: bool
    requires_approval: bool
    reason: str
    risk_level: str = "LOW"
    block_reason: Optional[str] = None


@dataclass
class _CooldownEntry:
    last_attempt: float
    attempt_count: int


class PolicyAuthority:
    def __init__(self) -> None:
        self._cooldowns: Dict[str, _CooldownEntry] = {}

    @staticmethod
    def enforce_certification(target_level: str) -> None:
        if target_level != "L0" and not getattr(guardian_settings, "GUARDIAN_CERTIFIED", False):
            raise PermissionError(
                "Autonomy elevation above L0 is blocked until Phase 0.5A certification "
                "(GUARDIAN_CERTIFIED=True) is completed."
            )

    def evaluate_proposal(
        self,
        engine_name: str,
        action_type: str,
        risk_level: str,
        autonomy_level: str,
        affected_subsystems: Optional[list] = None,
        blast_radius: Optional[int] = None,
    ) -> PolicyDecision:
        subsystems = affected_subsystems or []
        effective_blast_radius = blast_radius if blast_radius is not None else max(len(subsystems), 1)

        if subsystems:
            primary_sub = subsystems[0]
            if not self.check_cooldown(engine_name, action_type, primary_sub):
                return PolicyDecision(
                    permitted=False,
                    requires_approval=True,
                    reason=f"Cooldown active for action '{action_type}' on '{primary_sub}'",
                    risk_level=risk_level,
                    block_reason=f"Cooldown active: wait {guardian_settings.GUARDIAN_COOLDOWN_MINUTES}m",
                )
            if self.has_exceeded_max_retries(engine_name, action_type, primary_sub):
                return PolicyDecision(
                    permitted=False,
                    requires_approval=True,
                    reason=f"Max auto-retries ({guardian_settings.GUARDIAN_MAX_AUTO_RETRIES}) exceeded",
                    risk_level=risk_level,
                    block_reason="Exceeded maximum automatic retry attempts.",
                )

        return self.evaluate(
            action_type=action_type,
            risk_level=risk_level,
            engine_name=engine_name,
            autonomy_level=autonomy_level,
            blast_radius=effective_blast_radius,
        )

    def record_execution(self, engine_name: str, action_type: str, subsystem: str) -> None:
        self.record_attempt(engine_name, action_type, subsystem)

    def evaluate(
        self,
        action_type: str,
        risk_level: str,
        engine_name: str,
        autonomy_level: str,
        blast_radius: int = 1,
    ) -> PolicyDecision:
        effective_autonomy = autonomy_level
        if effective_autonomy != "L0" and not getattr(guardian_settings, "GUARDIAN_CERTIFIED", False):
            effective_autonomy = "L0"

        if action_type in FORBIDDEN_ACTIONS:
            return PolicyDecision(
                permitted=False,
                requires_approval=False,
                reason="FORBIDDEN",
                block_reason=f"Action '{action_type}' is categorically forbidden.",
            )

        if effective_autonomy == "L0":
            return PolicyDecision(
                permitted=False,
                requires_approval=False,
                reason="AUTONOMY_L0_OBSERVE_ONLY",
                block_reason="Engine is at L0 (observe only). No actions permitted.",
            )

        if effective_autonomy == "L1":
            return PolicyDecision(
                permitted=False,
                requires_approval=True,
                reason="AUTONOMY_L1_RECOMMEND_ONLY",
                block_reason="Engine is at L1 (recommend). Awaiting human approval.",
            )

        if blast_radius > guardian_settings.GUARDIAN_MAX_BLAST_RADIUS_SUBSYSTEMS:
            return PolicyDecision(
                permitted=True,
                requires_approval=True,
                reason="BLAST_RADIUS_EXCEEDED",
                risk_level=risk_level,
            )

        if action_type in ALWAYS_REQUIRE_APPROVAL:
            return PolicyDecision(
                permitted=True,
                requires_approval=True,
                reason="ALWAYS_REQUIRE_APPROVAL",
                risk_level=risk_level,
            )

        if risk_level in ("HIGH", "CRITICAL") and effective_autonomy in ("L2", "L3"):
            return PolicyDecision(
                permitted=True,
                requires_approval=True,
                reason="HIGH_RISK_REQUIRES_APPROVAL",
                risk_level=risk_level,
            )

        if action_type not in L2_ALLOWLIST:
            return PolicyDecision(
                permitted=True,
                requires_approval=True,
                reason="ACTION_NOT_IN_L2_ALLOWLIST",
                risk_level=risk_level,
            )

        return PolicyDecision(
            permitted=True,
            requires_approval=False,
            reason="PERMITTED_AUTO_EXECUTE",
            risk_level=risk_level,
        )

    def check_cooldown(self, engine_name: str, action_type: str, subsystem: str) -> bool:
        key = f"{engine_name}:{action_type}:{subsystem}"
        entry = self._cooldowns.get(key)
        if entry is None:
            return True
        cooldown_secs = guardian_settings.GUARDIAN_COOLDOWN_MINUTES * 60
        return (time.monotonic() - entry.last_attempt) >= cooldown_secs

    def record_attempt(self, engine_name: str, action_type: str, subsystem: str) -> None:
        key = f"{engine_name}:{action_type}:{subsystem}"
        entry = self._cooldowns.get(key)
        if entry:
            entry.last_attempt = time.monotonic()
            entry.attempt_count += 1
        else:
            self._cooldowns[key] = _CooldownEntry(last_attempt=time.monotonic(), attempt_count=1)

    def has_exceeded_max_retries(self, engine_name: str, action_type: str, subsystem: str) -> bool:
        key = f"{engine_name}:{action_type}:{subsystem}"
        entry = self._cooldowns.get(key)
        return bool(entry and entry.attempt_count >= guardian_settings.GUARDIAN_MAX_AUTO_RETRIES)

    def reset_cooldown(self, engine_name: str, action_type: str, subsystem: str) -> None:
        self._cooldowns.pop(f"{engine_name}:{action_type}:{subsystem}", None)
