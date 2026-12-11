"""
Guardian Phase 6 Multi-Swarm Supervisor
=======================================
Independently supervises swarm health, circuit breakers, capability-compatible
failover eligibility, cooldowns, uncertain task reconciliation, version rollback,
and emergency isolation in Guardian's dedicated database.

Strict Security Guarantees:
  1. Never switches swarms on a single transient error (`consecutive_failures >= threshold`).
  2. Never redirects incompatible workloads (verifies capability & security status).
  3. Uses idempotency keys & reconciles uncertain tasks before redirecting.
  4. Never executes remote mutations while `GUARDIAN_CERTIFIED=False` (strict L0 lock).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from guardian_app.clients.platform_client import platform_client
from guardian_app.config import guardian_settings
from guardian_app.core.policy import PolicyAuthority
from guardian_app.db.models.swarm import (
    AgentEvaluationRecord,
    AgentReleaseRecord,
    GuardianSwarmState,
    SwarmFailoverEvent,
    SwarmHealthEvent,
)

logger = logging.getLogger(__name__)


class GuardianSwarmSupervisor:
    """Supervisory state machine for multi-swarm health, circuit breaking, and failover."""

    def __init__(
        self,
        *,
        failure_rate_threshold: float = 0.25,
        latency_ms_threshold: float = 3000.0,
        invalid_output_rate_threshold: float = 0.15,
        consecutive_failures_to_open: int = 2,
        failover_cooldown_minutes: Optional[int] = None,
    ) -> None:
        self.failure_rate_threshold = failure_rate_threshold
        self.latency_ms_threshold = latency_ms_threshold
        self.invalid_output_rate_threshold = invalid_output_rate_threshold
        self.consecutive_failures_to_open = max(2, consecutive_failures_to_open)
        self.failover_cooldown_minutes = (
            failover_cooldown_minutes
            if failover_cooldown_minutes is not None
            else guardian_settings.GUARDIAN_COOLDOWN_MINUTES
        )

    def _classify_swarm_sample(self, sw_payload: Dict[str, Any]) -> tuple[str, List[str]]:
        metrics = dict(sw_payload.get("metrics_15m") or {})
        fail_rate = float(metrics.get("failure_rate", 0.0) or 0.0)
        latency = float(metrics.get("avg_latency_ms", 0.0) or 0.0)
        invalid_rate = float(metrics.get("invalid_output_rate", 0.0) or 0.0)
        raw_health = str(sw_payload.get("health_status") or "HEALTHY").upper()
        sec_status = str(sw_payload.get("security_evaluation_status") or "PASSED").upper()

        reasons: List[str] = []
        if raw_health in ("UNHEALTHY", "DOWN", "CRITICAL"):
            reasons.append(f"registry_health={raw_health}")
        if sec_status in ("FAILED", "VIOLATION", "BLOCKED"):
            reasons.append(f"security_status={sec_status}")
        if fail_rate >= self.failure_rate_threshold:
            reasons.append(f"failure_rate={fail_rate:.2f}>={self.failure_rate_threshold:.2f}")
        if latency >= self.latency_ms_threshold:
            reasons.append(f"latency_ms={latency:.0f}>={self.latency_ms_threshold:.0f}")
        if invalid_rate >= self.invalid_output_rate_threshold:
            reasons.append(f"invalid_output_rate={invalid_rate:.2f}>={self.invalid_output_rate_threshold:.2f}")

        if reasons:
            return ("UNHEALTHY" if raw_health in ("UNHEALTHY", "DOWN") or len(reasons) >= 2 else "DEGRADED"), reasons
        if raw_health == "DEGRADED":
            return "DEGRADED", ["registry_health=DEGRADED"]
        return "HEALTHY", []

    @staticmethod
    def _is_compatible_standby(
        primary: GuardianSwarmState,
        candidate: GuardianSwarmState,
        required_capabilities: Optional[List[str]] = None,
    ) -> bool:
        if candidate.swarm_key == primary.swarm_key:
            return False
        if candidate.execution_mode == "ISOLATED":
            return False
        if candidate.health_status not in ("HEALTHY", "UNKNOWN"):
            return False
        if candidate.circuit_state == "OPEN":
            return False
        if str(candidate.security_evaluation_status or "PASSED").upper() not in ("PASSED", "APPROVED"):
            return False

        req_caps = set(required_capabilities if required_capabilities is not None else (primary.capabilities or []))
        cand_caps = set(candidate.capabilities or [])
        if req_caps and not req_caps.issubset(cand_caps):
            return False
        return True

    def _in_cooldown(self, swarm: GuardianSwarmState, now_utc: datetime) -> bool:
        if not swarm.last_failover_at:
            return False
        last = swarm.last_failover_at
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        return (now_utc - last) < timedelta(minutes=self.failover_cooldown_minutes)

    async def reconcile_swarm_telemetry(
        self,
        db: AsyncSession,
        telemetry: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Syncs telemetry snapshot into GuardianSwarmState, tracks anti-flapping failure counts,
        opens circuit breakers only after consecutive abnormal samples, and produces L0/L1
        failover recommendations (or executes if L2 & certified).
        """
        now_utc = datetime.now(timezone.utc)
        swarms_data = telemetry.get("swarms") or []
        agents_data = telemetry.get("agents") or []

        states_by_key: Dict[str, GuardianSwarmState] = {}
        abnormal_events = 0
        failover_events_created: List[str] = []

        # Sync agent baseline release records lazily
        for ag in agents_data:
            ag_key = ag.get("agent_key")
            ver = str(ag.get("version") or "1.0.0")
            if not ag_key:
                continue
            existing_rel = (
                await db.execute(
                    select(AgentReleaseRecord).where(
                        AgentReleaseRecord.agent_key == ag_key,
                        AgentReleaseRecord.version == ver,
                    )
                )
            ).scalar_one_or_none()
            if existing_rel is None:
                db.add(AgentReleaseRecord(
                    agent_key=ag_key,
                    version=ver,
                    release_stage="PRODUCTION",
                    is_approved=True,
                    notes="Synced baseline release from platform telemetry.",
                ))

        for sw_payload in swarms_data:
            skey = sw_payload["swarm_key"]
            state = (
                await db.execute(select(GuardianSwarmState).where(GuardianSwarmState.swarm_key == skey))
            ).scalar_one_or_none()

            classified_health, reasons = self._classify_swarm_sample(sw_payload)
            metrics = dict(sw_payload.get("metrics_15m") or {})

            if state is None:
                state = GuardianSwarmState(
                    swarm_key=skey,
                    name=sw_payload.get("name") or skey,
                    category=sw_payload.get("category") or "GENERAL",
                    execution_mode=sw_payload.get("execution_mode") or "ACTIVE",
                    current_version=str(sw_payload.get("current_version") or "1.0.0"),
                    available_versions=list(sw_payload.get("available_versions") or ["1.0.0"]),
                    capabilities=list(sw_payload.get("capabilities") or []),
                    compatibility_info=dict(sw_payload.get("compatibility_info") or {}),
                    security_evaluation_status=str(sw_payload.get("security_evaluation_status") or "PASSED"),
                    health_status=classified_health,
                    circuit_state="CLOSED",
                    consecutive_failures=0,
                    metrics_snapshot=metrics,
                    last_health_check=now_utc,
                )
                db.add(state)
                await db.flush()
            else:
                state.name = sw_payload.get("name") or state.name
                state.category = sw_payload.get("category") or state.category
                state.execution_mode = sw_payload.get("execution_mode") or state.execution_mode
                state.current_version = str(sw_payload.get("current_version") or state.current_version)
                state.available_versions = list(sw_payload.get("available_versions") or state.available_versions)
                state.capabilities = list(sw_payload.get("capabilities") or state.capabilities)
                state.security_evaluation_status = str(sw_payload.get("security_evaluation_status") or state.security_evaluation_status)
                state.health_status = classified_health
                state.metrics_snapshot = metrics
                state.last_health_check = now_utc

            if reasons:
                state.consecutive_failures = int(state.consecutive_failures or 0) + 1
                event_type = "DEGRADED"
                if state.consecutive_failures >= self.consecutive_failures_to_open and state.circuit_state != "OPEN":
                    state.circuit_state = "OPEN"
                    state.circuit_opened_at = now_utc
                    event_type = "CIRCUIT_OPEN"
                abnormal_events += 1
                db.add(SwarmHealthEvent(
                    swarm_key=skey,
                    event_type=event_type,
                    health_status=classified_health,
                    failure_rate=float(metrics.get("failure_rate", 0.0) or 0.0),
                    avg_latency_ms=float(metrics.get("avg_latency_ms", 0.0) or 0.0),
                    invalid_output_rate=float(metrics.get("invalid_output_rate", 0.0) or 0.0),
                    details={"reasons": reasons, "consecutive_failures": state.consecutive_failures},
                ))
            else:
                if state.circuit_state == "OPEN":
                    db.add(SwarmHealthEvent(
                        swarm_key=skey,
                        event_type="RECOVERED",
                        health_status="HEALTHY",
                        details={"previous_failures": state.consecutive_failures},
                    ))
                state.consecutive_failures = 0
                state.circuit_state = "CLOSED"

            states_by_key[skey] = state

        await db.flush()

        # Evaluate failover eligibility for any OPEN circuit
        all_states = list(states_by_key.values())
        for primary in all_states:
            if primary.circuit_state != "OPEN" or primary.execution_mode == "ISOLATED":
                continue
            if self._in_cooldown(primary, now_utc):
                continue

            standby = next(
                (cand for cand in all_states if self._is_compatible_standby(primary, cand)),
                None,
            )
            if standby is None:
                continue

            window_bucket = now_utc.strftime("%Y%m%d%H") + f"{now_utc.minute // 5:02d}"
            idem_key = f"auto-failover:{primary.swarm_key}->{standby.swarm_key}:{window_bucket}"
            existing_fo = (
                await db.execute(select(SwarmFailoverEvent).where(SwarmFailoverEvent.idempotency_key == idem_key))
            ).scalar_one_or_none()
            if existing_fo is not None:
                continue

            certified = bool(getattr(guardian_settings, "GUARDIAN_CERTIFIED", False))
            fo_ev = SwarmFailoverEvent(
                idempotency_key=idem_key,
                primary_swarm_key=primary.swarm_key,
                standby_swarm_key=standby.swarm_key,
                trigger_reason=f"Circuit OPEN after {primary.consecutive_failures} consecutive abnormal telemetry cycles.",
                autonomy_level="L2" if certified else "L0",
                requires_approval=not certified,
                status="RECOMMENDED" if not certified else "EXECUTED",
            )
            if certified:
                try:
                    bridge_res = await platform_client.invoke_bridge_action(
                        "SWARM_FAILOVER_REDIRECT",
                        plan_id=idem_key,
                        parameters={
                            "primary_swarm_key": primary.swarm_key,
                            "standby_swarm_key": standby.swarm_key,
                            "idempotency_key": idem_key,
                            "required_capabilities": list(primary.capabilities or []),
                        },
                    )
                    fo_ev.reconciled_task_count = int(bridge_res.get("redirected_tasks", 0))
                    fo_ev.outcome_verified = bridge_res.get("status") in ("EXECUTED", "ALREADY_EXECUTED_IDEMPOTENT")
                    fo_ev.status = "VERIFIED" if fo_ev.outcome_verified else "FAILED"
                    fo_ev.details = bridge_res
                    fo_ev.completed_at = now_utc
                    primary.last_failover_at = now_utc
                except Exception as exc:
                    fo_ev.status = "FAILED"
                    fo_ev.details = {"error": str(exc)}
            db.add(fo_ev)
            failover_events_created.append(idem_key)

        await db.commit()
        return {
            "synced_swarms": len(states_by_key),
            "abnormal_events": abnormal_events,
            "failover_events": failover_events_created,
        }

    async def trigger_failover(
        self,
        db: AsyncSession,
        *,
        primary_swarm_key: str,
        standby_swarm_key: str,
        reason: str,
        idempotency_key: Optional[str] = None,
        required_capabilities: Optional[List[str]] = None,
        force: bool = False,
    ) -> SwarmFailoverEvent:
        """
        Controlled failover API path.
        Enforces server-side L0 certification gate, compatibility checks, cooldown,
        and idempotency key deduplication.
        """
        PolicyAuthority.enforce_certification("L2")

        primary = (
            await db.execute(select(GuardianSwarmState).where(GuardianSwarmState.swarm_key == primary_swarm_key))
        ).scalar_one_or_none()
        standby = (
            await db.execute(select(GuardianSwarmState).where(GuardianSwarmState.swarm_key == standby_swarm_key))
        ).scalar_one_or_none()

        if not primary or not standby:
            raise KeyError("Primary or standby swarm is not registered in Guardian state.")
        if not self._is_compatible_standby(primary, standby, required_capabilities=required_capabilities):
            raise ValueError(
                f"Standby swarm '{standby_swarm_key}' is incompatible, ISOLATED, or unhealthy for '{primary_swarm_key}'."
            )

        now_utc = datetime.now(timezone.utc)
        if not force and self._in_cooldown(primary, now_utc):
            raise ValueError(
                f"Failover cooldown active for '{primary_swarm_key}' ({self.failover_cooldown_minutes}m)."
            )

        idem = idempotency_key or f"manual-failover:{primary_swarm_key}->{standby_swarm_key}:{uuid.uuid4().hex[:8]}"
        existing = (
            await db.execute(select(SwarmFailoverEvent).where(SwarmFailoverEvent.idempotency_key == idem))
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        bridge_res = await platform_client.invoke_bridge_action(
            "SWARM_FAILOVER_REDIRECT",
            plan_id=idem,
            parameters={
                "primary_swarm_key": primary_swarm_key,
                "standby_swarm_key": standby_swarm_key,
                "idempotency_key": idem,
                "required_capabilities": required_capabilities or list(primary.capabilities or []),
            },
        )
        ok = bridge_res.get("status") in ("EXECUTED", "ALREADY_EXECUTED_IDEMPOTENT")
        fo_ev = SwarmFailoverEvent(
            idempotency_key=idem,
            primary_swarm_key=primary_swarm_key,
            standby_swarm_key=standby_swarm_key,
            trigger_reason=reason,
            autonomy_level="L2",
            requires_approval=False,
            status="VERIFIED" if ok else "FAILED",
            reconciled_task_count=int(bridge_res.get("redirected_tasks", 0)),
            outcome_verified=ok,
            details=bridge_res,
            completed_at=now_utc,
        )
        db.add(fo_ev)
        primary.execution_mode = "ISOLATED"
        primary.circuit_state = "OPEN"
        primary.last_failover_at = now_utc
        standby.execution_mode = "ACTIVE"
        db.add(SwarmHealthEvent(
            swarm_key=primary_swarm_key,
            event_type="FAILOVER",
            health_status=primary.health_status,
            details={"standby": standby_swarm_key, "idempotency_key": idem, "reconciled": fo_ev.reconciled_task_count},
        ))
        await db.commit()
        return fo_ev

    async def set_swarm_mode(
        self,
        db: AsyncSession,
        *,
        swarm_key: str,
        target_mode: str,
        reason: str,
    ) -> Dict[str, Any]:
        PolicyAuthority.enforce_certification("L2")

        mode = target_mode.upper().strip()
        if mode not in ("ACTIVE", "STANDBY", "ISOLATED"):
            raise ValueError(f"Unsupported execution mode '{target_mode}'.")

        swarm = (
            await db.execute(select(GuardianSwarmState).where(GuardianSwarmState.swarm_key == swarm_key))
        ).scalar_one_or_none()
        if swarm is None:
            raise KeyError(f"Swarm '{swarm_key}' not registered.")

        res = await platform_client.invoke_bridge_action(
            "SWARM_ISOLATE",
            plan_id=f"mode-{swarm_key}-{uuid.uuid4().hex[:8]}",
            parameters={"swarm_key": swarm_key, "target_mode": mode, "reason": reason},
        )
        prev = swarm.execution_mode
        swarm.execution_mode = mode
        if mode == "ISOLATED":
            swarm.circuit_state = "OPEN"
        elif mode in ("ACTIVE", "STANDBY"):
            swarm.circuit_state = "CLOSED"
            swarm.consecutive_failures = 0
        db.add(SwarmHealthEvent(
            swarm_key=swarm_key,
            event_type="ISOLATED" if mode == "ISOLATED" else "MODE_CHANGE",
            health_status=swarm.health_status,
            details={"previous_mode": prev, "new_mode": mode, "reason": reason},
        ))
        await db.commit()
        return {"swarm_key": swarm_key, "previous_mode": prev, "new_mode": mode, "bridge_status": res.get("status")}

    async def rollback_swarm_version(
        self,
        db: AsyncSession,
        *,
        swarm_key: str,
        target_version: Optional[str],
        reason: str,
    ) -> Dict[str, Any]:
        PolicyAuthority.enforce_certification("L2")

        swarm = (
            await db.execute(select(GuardianSwarmState).where(GuardianSwarmState.swarm_key == swarm_key))
        ).scalar_one_or_none()
        if swarm is None:
            raise KeyError(f"Swarm '{swarm_key}' not registered.")

        res = await platform_client.invoke_bridge_action(
            "SWARM_ROLLBACK",
            plan_id=f"rollback-{swarm_key}-{uuid.uuid4().hex[:8]}",
            parameters={"swarm_key": swarm_key, "target_version": target_version or "", "reason": reason},
        )
        prev_ver = swarm.current_version
        new_ver = str(res.get("current_version") or target_version or prev_ver)
        swarm.current_version = new_ver
        db.add(AgentReleaseRecord(
            agent_key=f"swarm:{swarm_key}",
            version=new_ver,
            previous_version=prev_ver,
            release_stage="ROLLED_BACK",
            is_approved=True,
            rollback_target_version=new_ver,
            notes=reason,
        ))
        await db.commit()
        return {"swarm_key": swarm_key, "previous_version": prev_ver, "current_version": new_ver}

    async def get_agent_lifecycle(self, db: AsyncSession, agent_key: str) -> Dict[str, Any]:
        releases = (
            await db.execute(
                select(AgentReleaseRecord)
                .where(AgentReleaseRecord.agent_key == agent_key)
                .order_by(desc(AgentReleaseRecord.created_at))
                .limit(20)
            )
        ).scalars().all()
        evaluations = (
            await db.execute(
                select(AgentEvaluationRecord)
                .where(AgentEvaluationRecord.agent_key == agent_key)
                .order_by(desc(AgentEvaluationRecord.evaluated_at))
                .limit(20)
            )
        ).scalars().all()

        return {
            "agent_key": agent_key,
            "certified_for_autonomy": bool(getattr(guardian_settings, "GUARDIAN_CERTIFIED", False)),
            "releases": [
                {
                    "id": str(r.id),
                    "version": r.version,
                    "generation_number": getattr(r, "generation_number", 1),
                    "previous_version": r.previous_version,
                    "release_stage": r.release_stage,
                    "shadow_agreement_rate": getattr(r, "shadow_agreement_rate", 0.0),
                    "canary_percent": getattr(r, "canary_percent", 0),
                    "is_approved": r.is_approved,
                    "approved_by_snapshot": r.approved_by_snapshot,
                    "human_approved_at": r.human_approved_at.isoformat() if getattr(r, "human_approved_at", None) else None,
                    "rollback_target_version": r.rollback_target_version,
                    "notes": r.notes,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in releases
            ],
            "evaluations": [
                {
                    "id": str(e.id),
                    "candidate_version": e.candidate_version,
                    "baseline_version": e.baseline_version,
                    "evaluation_stage": getattr(e, "evaluation_stage", "OFFLINE_EVAL"),
                    "accuracy": e.accuracy,
                    "precision": e.precision,
                    "recall": e.recall,
                    "false_positive_rate": e.false_positive_rate,
                    "false_negative_rate": getattr(e, "false_negative_rate", 0.0),
                    "evidence_grounding_score": getattr(e, "evidence_grounding_score", 0.0),
                    "avg_latency_ms": e.avg_latency_ms,
                    "resource_consumption_mb": getattr(e, "resource_consumption_mb", 0.0),
                    "security_robustness_score": getattr(e, "security_robustness_score", 0.0),
                    "regression_delta": getattr(e, "regression_delta", 0.0),
                    "security_passed": e.security_passed,
                    "regression_passed": e.regression_passed,
                    "overall_passed": getattr(e, "overall_passed", False),
                    "evaluated_at": e.evaluated_at.isoformat() if e.evaluated_at else None,
                }
                for e in evaluations
            ],
        }


_swarm_supervisor = GuardianSwarmSupervisor()


def get_swarm_supervisor() -> GuardianSwarmSupervisor:
    return _swarm_supervisor
