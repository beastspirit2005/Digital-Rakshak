"""
Guardian Policy Authority
==========================
Enforces the four-level autonomy model (L0–L3) and all non-bypass invariants.
Every recovery action proposed by an engine MUST pass through this module
before the coordinator permits execution.

Autonomy levels:
    L0  Observe only  — no actions permitted, only signal collection and reporting
    L1  Recommend     — proposals are written to the DB and surfaced to admins, never auto-executed
    L2  Controlled    — LOW/MEDIUM risk actions may be auto-executed; HIGH requires human approval
    L3  Governed      — HIGH risk actions may be auto-executed with a human approval gate

Non-bypass invariants (enforced at this layer, NOT configurable via admin UI):
    1. Financial freeze / statutory actions → ALWAYS require_approval = True, minimum L3.
    2. Evidence modification → ALWAYS blocked (not representable as a valid action type).
    3. RBAC or permission changes → ALWAYS blocked.
    4. Max blast radius exceeded → escalate to human regardless of risk_level.
    5. Cooldown not elapsed → block re-execution to prevent flapping.

The policy authority is intentionally stateless except for cooldown tracking,
which uses an in-memory dict. In a multi-process deployment this dict would
be backed by Redis; for the initial release in-process tracking is sufficient
because Guardian runs as a single daemon process.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Dict, Optional

from guardian.config import guardian_settings

logger = logging.getLogger(__name__)


# ── Action type allowlists per autonomy level ─────────────────────────────────

# Actions in L2_ALLOWLIST may be auto-executed at autonomy L2+
# They MUST be bounded, reversible, and have no financial or evidentiary impact.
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
    "FLAG_EVIDENCE_CHAIN_FOR_REVIEW",    # Read-only flag only, never modifies chain
    "TRIGGER_BACKUP_VERIFICATION",
    "RATE_LIMIT_IP",
    "SUSPEND_API_KEY",
    "FLAG_SESSION_FOR_REVIEW",
    "BLOCK_WEBHOOK_REPLAY",
    "RETRY_FAILED_NOTIFICATION",
    "DISPATCH_EMERGENCY_BROADCAST",
})

# Actions ALWAYS requiring human approval (require_approval always forced True)
ALWAYS_REQUIRE_APPROVAL = frozenset({
    "RESTART_WORKER_PROCESS",
    "DATABASE_CONNECTION_FAILOVER",
    "SCALE_COMPUTE_RESOURCES",
    "ROTATE_CREDENTIALS",
    "ACTIVATE_OFFLINE_MODE",
    "MODIFY_USER_PERMISSIONS",   # Categorically forbidden — listed here for clarity
    "FINANCIAL_FREEZE",          # Categorically forbidden — statutory action
    "ISSUE_STATUTORY_CERTIFICATE",  # Categorically forbidden — legal action
})

# Actions that are categorically forbidden regardless of autonomy level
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


# ── Policy Decision ───────────────────────────────────────────────────────────

@dataclass
class PolicyDecision:
    permitted:        bool
    requires_approval: bool
    reason:           str
    risk_level:       str = "LOW"
    block_reason:     Optional[str] = None


# ── Cooldown Tracker ──────────────────────────────────────────────────────────

@dataclass
class _CooldownEntry:
    last_attempt: float
    attempt_count: int


class PolicyAuthority:
    """
    Stateless (except for cooldown tracking) policy evaluator.
    Instantiated once inside GuardianCoordinator.
    """

    def __init__(self) -> None:
        # key: (engine_name, action_type, subsystem) → CooldownEntry
        self._cooldowns: Dict[str, _CooldownEntry] = {}

    # ── Public API ────────────────────────────────────────────────────────────

    def evaluate_proposal(
        self,
        engine_name: str,
        action_type: str,
        risk_level: str,
        autonomy_level: str,
        affected_subsystems: Optional[list] = None,
        blast_radius: Optional[int] = None,
    ) -> PolicyDecision:
        """
        High-level proposal evaluator that checks anti-flapping cooldown,
        max retry budgets, and autonomy permission boundaries.
        """
        subsystems = affected_subsystems or []
        effective_blast_radius = blast_radius if blast_radius is not None else max(len(subsystems), 1)

        # Check cooldown on primary affected subsystem
        if subsystems:
            primary_sub = subsystems[0]
            if not self.check_cooldown(engine_name, action_type, primary_sub):
                return PolicyDecision(
                    permitted=False,
                    requires_approval=True,
                    reason=f"Cooldown active for action '{action_type}' on '{primary_sub}'",
                    risk_level=risk_level,
                    block_reason=f"Cooldown active: wait {guardian_settings.GUARDIAN_COOLDOWN_MINUTES}m between automated attempts",
                )
            if self.has_exceeded_max_retries(engine_name, action_type, primary_sub):
                return PolicyDecision(
                    permitted=False,
                    requires_approval=True,
                    reason=f"Max auto-retries ({guardian_settings.GUARDIAN_MAX_AUTO_RETRIES}) exceeded for '{action_type}' on '{primary_sub}'",
                    risk_level=risk_level,
                    block_reason="Exceeded maximum automatic retry attempts. Human intervention required.",
                )

        return self.evaluate(
            action_type=action_type,
            risk_level=risk_level,
            engine_name=engine_name,
            autonomy_level=autonomy_level,
            blast_radius=effective_blast_radius,
        )

    def record_execution(self, engine_name: str, action_type: str, subsystem: str) -> None:
        """Alias for record_attempt."""
        self.record_attempt(engine_name, action_type, subsystem)

    @staticmethod
    def enforce_certification(target_level: str) -> None:
        """
        Server-side Phase 0.5A certification gate.
        Guardian cannot leave L0 (Observe Only) until GUARDIAN_CERTIFIED=True.
        """
        if target_level != "L0" and not getattr(guardian_settings, "GUARDIAN_CERTIFIED", False):
            raise PermissionError(
                "Autonomy elevation above L0 is blocked until Phase 0.5A certification "
                "(GUARDIAN_CERTIFIED=True) is completed."
            )

    def evaluate(
        self,
        action_type:    str,
        risk_level:     str,
        engine_name:    str,
        autonomy_level: str,
        blast_radius:   int = 1,
    ) -> PolicyDecision:
        """
        Central evaluation point for every proposed recovery action.

        Args:
            action_type:    The proposed action (string constant).
            risk_level:     Risk level asserted by the engine (LOW/MEDIUM/HIGH/CRITICAL).
            engine_name:    Originating engine (for cooldown tracking).
            autonomy_level: Current autonomy level of the engine (L0–L3).
            blast_radius:   Number of downstream subsystems affected.

        Returns:
            PolicyDecision describing whether the action is permitted and
            whether human approval is required.
        """
        # 0. Server-side Phase 0.5A certification lock forces L0 if uncertified.
        effective_autonomy = autonomy_level
        if effective_autonomy != "L0" and not getattr(guardian_settings, "GUARDIAN_CERTIFIED", False):
            effective_autonomy = "L0"

        # 1. Categorically forbidden actions — block unconditionally.
        if action_type in FORBIDDEN_ACTIONS:
            return PolicyDecision(
                permitted=False,
                requires_approval=False,
                reason="FORBIDDEN",
                block_reason=(
                    f"Action '{action_type}' is categorically forbidden. "
                    "No autonomy level, human approval, or coordinator override "
                    "can permit this action."
                ),
            )

        # 2. L0 — observe only, no actions.
        if effective_autonomy == "L0":
            return PolicyDecision(
                permitted=False,
                requires_approval=False,
                reason="AUTONOMY_L0_OBSERVE_ONLY",
                block_reason="Engine is at L0 (observe only). No actions permitted.",
            )

        # 3. L1 — recommend only; never execute.
        if effective_autonomy == "L1":
            return PolicyDecision(
                permitted=False,
                requires_approval=True,
                reason="AUTONOMY_L1_RECOMMEND_ONLY",
                block_reason=(
                    "Engine is at L1 (recommend). "
                    "Proposal recorded — awaiting human approval before execution."
                ),
            )

        # 4. Blast radius check — too many affected subsystems forces human review.
        if blast_radius > guardian_settings.GUARDIAN_MAX_BLAST_RADIUS_SUBSYSTEMS:
            return PolicyDecision(
                permitted=True,
                requires_approval=True,
                reason="BLAST_RADIUS_EXCEEDED",
                risk_level=risk_level,
                block_reason=None,
            )

        # 5. Actions that always require human approval.
        if action_type in ALWAYS_REQUIRE_APPROVAL:
            return PolicyDecision(
                permitted=True,
                requires_approval=True,
                reason="ALWAYS_REQUIRE_APPROVAL",
                risk_level=risk_level,
            )

        # 6. High/Critical risk always requires human approval at L2 and L3.
        if risk_level in ("HIGH", "CRITICAL") and effective_autonomy in ("L2", "L3"):
            return PolicyDecision(
                permitted=True,
                requires_approval=True,
                reason="HIGH_RISK_REQUIRES_APPROVAL",
                risk_level=risk_level,
            )

        # 7. L2 / L3 — LOW/MEDIUM risk actions in allowlist may auto-execute.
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
        """
        Returns True if the cooldown period has elapsed and the action may proceed.
        Returns False if the action was attempted too recently (anti-flapping gate).
        """
        key = f"{engine_name}:{action_type}:{subsystem}"
        entry = self._cooldowns.get(key)
        if entry is None:
            return True

        cooldown_secs = guardian_settings.GUARDIAN_COOLDOWN_MINUTES * 60
        elapsed = time.monotonic() - entry.last_attempt
        if elapsed >= cooldown_secs:
            return True

        logger.warning(
            "Cooldown active: engine=%s action=%s subsystem=%s "
            "remaining=%.0fs",
            engine_name, action_type, subsystem, cooldown_secs - elapsed,
        )
        return False

    def record_attempt(self, engine_name: str, action_type: str, subsystem: str) -> None:
        """Record that an action was attempted (for cooldown tracking)."""
        key = f"{engine_name}:{action_type}:{subsystem}"
        entry = self._cooldowns.get(key)
        if entry:
            entry.last_attempt = time.monotonic()
            entry.attempt_count += 1
        else:
            self._cooldowns[key] = _CooldownEntry(
                last_attempt=time.monotonic(),
                attempt_count=1,
            )

    def has_exceeded_max_retries(
        self, engine_name: str, action_type: str, subsystem: str
    ) -> bool:
        """Returns True if the engine has exhausted its retry budget."""
        key = f"{engine_name}:{action_type}:{subsystem}"
        entry = self._cooldowns.get(key)
        if entry is None:
            return False
        return entry.attempt_count >= guardian_settings.GUARDIAN_MAX_AUTO_RETRIES

    def reset_cooldown(self, engine_name: str, action_type: str, subsystem: str) -> None:
        """Clear cooldown after a successful recovery (allow fresh retries next time)."""
        key = f"{engine_name}:{action_type}:{subsystem}"
        self._cooldowns.pop(key, None)
