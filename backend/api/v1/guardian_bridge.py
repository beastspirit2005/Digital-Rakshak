"""
Guardian Platform Telemetry & Control Bridge
=============================================
Minimal, fail-closed internal API exposed by Digital Rakshak for the
independent Guardian supervisory control plane.

Security & Privacy Guarantees:
  1. Authenticated via HMAC-SHA256 + timestamp + fail-closed Redis nonce check.
  2. Exposes ONLY aggregated counts, latencies, and boolean/enum health statuses.
     Never returns PII, user emails/IDs, case narratives, credentials, or raw rows.
  3. Remote action execution endpoint is hard-disabled at L0 until Phase 0.5A
     certification (`GUARDIAN_CERTIFIED=True`) and `GUARDIAN_REMOTE_ACTIONS_ENABLED=True`.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from core.analysis_state import is_analysis_degraded
from core.config import settings
from core.guardian_hmac import verify_guardian_hmac_request
from domain.models.audit_event import AuditEvent
from domain.models.bank import (
    BankEscalation,
    EscalationStatus,
    EvidenceCheckpoint,
    InstitutionalOutboxEvent,
)
from domain.models.deception import (
    DeceptionEnvironment,
    DeceptionIncident,
    DeceptionInteraction,
    ThreatIndicator,
)
from domain.models.user import User
from infrastructure.db.session import engine as sa_engine, get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal/guardian", tags=["Guardian Platform Bridge"])


class BridgeActionRequest(BaseModel):
    plan_id: str = Field(..., min_length=1, max_length=128)
    parameters: Dict[str, Any] = Field(default_factory=dict)


@router.get("/telemetry/platform", response_model=Dict[str, Any])
async def get_minimal_platform_telemetry(
    db: AsyncSession = Depends(get_db),
    auth_meta: Tuple[str, str] = Depends(verify_guardian_hmac_request),
) -> Dict[str, Any]:
    """
    Returns strictly aggregated operational telemetry for Guardian's L0 observation.
    Contains zero PII, zero case text, and zero user records.
    """
    snapshot: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environment": getattr(settings, "ENVIRONMENT", "development"),
        "postgres": {"status": "UNKNOWN"},
        "redis": {"status": "UNKNOWN"},
        "neo4j": {"status": "UNKNOWN"},
        "outbox": {"status": "UNKNOWN"},
        "bank_escalations": {"status": "UNKNOWN"},
        "auth_security": {"status": "UNKNOWN"},
        "evidence_integrity": {"status": "UNKNOWN"},
        "ai_providers": {"status": "UNKNOWN"},
    }

    # 1. PostgreSQL latency & pool saturation
    try:
        t0 = time.monotonic()
        await db.execute(text("SELECT 1"))
        latency_ms = round((time.monotonic() - t0) * 1000, 2)
        pool = sa_engine.pool
        pool_size = pool.size() if hasattr(pool, "size") else 0
        checked_out = pool.checkedout() if hasattr(pool, "checkedout") else 0
        overflow = pool.overflow() if hasattr(pool, "overflow") else 0
        snapshot["postgres"] = {
            "status": "HEALTHY",
            "latency_ms": latency_ms,
            "pool_size": int(pool_size),
            "checked_out": int(checked_out),
            "overflow": int(overflow),
        }
    except Exception:
        snapshot["postgres"] = {"status": "DOWN"}

    # 2. Redis status (connected because HMAC nonce check succeeded)
    try:
        from infrastructure.event_bus.redis_streams import event_bus

        t0 = time.monotonic()
        r_client = event_bus._redis
        if r_client:
            await r_client.ping()
            r_lat = round((time.monotonic() - t0) * 1000, 2)
            snapshot["redis"] = {"status": "HEALTHY", "latency_ms": r_lat}
    except Exception:
        snapshot["redis"] = {"status": "DEGRADED"}

    # 3. Neo4j connectivity (if configured)
    try:
        if getattr(settings, "NEO4J_URI", None):
            from infrastructure.graph.neo4j_client import IntelligenceGraph

            t0 = time.monotonic()
            graph = IntelligenceGraph()
            await graph.driver.verify_connectivity()
            await graph.close()
            snapshot["neo4j"] = {
                "status": "HEALTHY",
                "latency_ms": round((time.monotonic() - t0) * 1000, 2),
            }
        else:
            snapshot["neo4j"] = {"status": "UNCONFIGURED"}
    except Exception:
        snapshot["neo4j"] = {"status": "DOWN"}

    # 4. Transactional Outbox aggregate counts
    try:
        pending_count = int((await db.execute(
            select(func.count(InstitutionalOutboxEvent.id)).where(InstitutionalOutboxEvent.status == "PENDING")
        )).scalar() or 0)
        failed_count = int((await db.execute(
            select(func.count(InstitutionalOutboxEvent.id)).where(
                InstitutionalOutboxEvent.status.in_(["FAILED", "DEAD_LETTER"])
            )
        )).scalar() or 0)
        expired_leases = int((await db.execute(
            select(func.count(InstitutionalOutboxEvent.id)).where(
                InstitutionalOutboxEvent.status == "PROCESSING",
                InstitutionalOutboxEvent.lease_expires_at < text("NOW()"),
            )
        )).scalar() or 0)
        worker_runs_15m = int((await db.execute(
            text("SELECT COUNT(*) FROM outbox_worker_runs WHERE started_at >= NOW() - INTERVAL '15 minutes'")
        )).scalar() or 0)
        snapshot["outbox"] = {
            "status": "DEGRADED" if (expired_leases > 0 or failed_count > 5) else "HEALTHY",
            "pending_count": pending_count,
            "failed_count": failed_count,
            "expired_leases": expired_leases,
            "worker_runs_15m": worker_runs_15m,
        }
    except Exception:
        snapshot["outbox"] = {"status": "UNKNOWN"}

    # 5. Bank Escalation SLA count (count only, zero case/account info)
    try:
        stalled_30m = int((await db.execute(
            select(func.count(BankEscalation.id)).where(
                BankEscalation.status.in_([
                    EscalationStatus.PENDING_APPROVAL.value,
                    EscalationStatus.READY.value,
                    EscalationStatus.DISPATCHED.value,
                ]),
                BankEscalation.created_at < text("NOW() - INTERVAL '30 minutes'"),
            )
        )).scalar() or 0)
        snapshot["bank_escalations"] = {
            "status": "DEGRADED" if stalled_30m > 0 else "HEALTHY",
            "stalled_30m_count": stalled_30m,
        }
    except Exception:
        snapshot["bank_escalations"] = {"status": "UNKNOWN"}

    # 6. Auth security aggregate count (integer only, zero PII)
    try:
        locked_accounts = int((await db.execute(
            select(func.count(User.id)).where(User.otp_failed_attempts >= 5)
        )).scalar() or 0)
        snapshot["auth_security"] = {
            "status": "DEGRADED" if locked_accounts >= 10 else "HEALTHY",
            "locked_accounts_count": locked_accounts,
        }
    except Exception:
        snapshot["auth_security"] = {"status": "UNKNOWN"}

    # 7. Evidence checkpoint count
    try:
        checkpoints_count = int((await db.execute(
            select(func.count(EvidenceCheckpoint.id))
        )).scalar() or 0)
        snapshot["evidence_integrity"] = {
            "status": "HEALTHY",
            "checkpoints_count": checkpoints_count,
        }
    except Exception:
        snapshot["evidence_integrity"] = {"status": "UNKNOWN"}

    # 8. AI provider reachability & ANALYSIS_DEGRADED status
    groq_configured = bool(getattr(settings, "GROQ_API_KEY", None))
    ollama_reachable = False
    try:
        ollama_host = getattr(settings, "OLLAMA_HOST", "http://localhost:11434")
        async with httpx.AsyncClient(timeout=1.0) as client:
            r = await client.get(f"{ollama_host.rstrip('/')}/api/tags")
            ollama_reachable = r.status_code == 200
    except Exception:
        ollama_reachable = False

    degraded = await is_analysis_degraded()
    snapshot["ai_providers"] = {
        "groq_configured": groq_configured,
        "ollama_reachable": ollama_reachable,
        "analysis_degraded": degraded,
        "status": "DEGRADED" if degraded else ("HEALTHY" if (groq_configured or ollama_reachable) else "DOWN"),
    }

    return snapshot


@router.get("/telemetry/swarms", response_model=Dict[str, Any])
async def get_minimal_swarm_telemetry(
    db: AsyncSession = Depends(get_db),
    auth_meta: Tuple[str, str] = Depends(verify_guardian_hmac_request),
) -> Dict[str, Any]:
    """
    Minimal telemetry feed for Guardian Phase 6 Multi-Swarm Supervision.
    Returns swarm/agent registry state and 15m task failure/latency aggregates only.
    Contains zero case text, zero complainant data, and zero evidence content.
    """
    from domain.models.registry import AgentDefinition, InvestigationTask, SwarmDefinition
    from domain.services.registry_service import RegistryService

    swarms = await RegistryService.list_swarms(db)
    agents = await RegistryService.list_agents(db)

    since_15m = datetime.now(timezone.utc) - timedelta(minutes=15)
    now_utc = datetime.now(timezone.utc)

    task_rows = (
        await db.execute(
            select(
                InvestigationTask.swarm_id,
                InvestigationTask.status,
                func.count(InvestigationTask.id),
            )
            .where(InvestigationTask.created_at >= since_15m)
            .group_by(InvestigationTask.swarm_id, InvestigationTask.status)
        )
    ).all()

    swarm_id_to_key = {
        str(s.id): s.swarm_key
        for s in (await db.execute(select(SwarmDefinition))).scalars().all()
    }
    task_stats: Dict[str, Dict[str, int]] = {}
    for swarm_uuid, t_status, cnt in task_rows:
        skey = swarm_id_to_key.get(str(swarm_uuid), "UNASSIGNED")
        bucket = task_stats.setdefault(skey, {"SUCCEEDED": 0, "FAILED": 0, "RUNNING": 0, "PENDING": 0})
        bucket[str(t_status)] = bucket.get(str(t_status), 0) + int(cnt or 0)

    uncertain_expired = int(
        (
            await db.execute(
                select(func.count(InvestigationTask.id)).where(
                    InvestigationTask.status.in_(["RUNNING", "DISPATCHED"]),
                    InvestigationTask.lease_expires_at.isnot(None),
                    InvestigationTask.lease_expires_at < now_utc,
                )
            )
        ).scalar()
        or 0
    )

    sanitized_swarms: List[Dict[str, Any]] = []
    for sw in swarms:
        skey = sw["swarm_key"]
        st = task_stats.get(skey, {"SUCCEEDED": 0, "FAILED": 0, "RUNNING": 0, "PENDING": 0})
        completed = st["SUCCEEDED"] + st["FAILED"]
        calc_fail_rate = round(st["FAILED"] / completed, 4) if completed > 0 else 0.0
        perf = dict(sw.get("performance_metrics") or {})
        sanitized_swarms.append({
            "swarm_key": skey,
            "name": sw.get("name"),
            "category": sw.get("category"),
            "execution_mode": sw.get("execution_mode"),
            "health_status": sw.get("health_status"),
            "current_version": sw.get("current_version"),
            "available_versions": sw.get("available_versions") or [],
            "capabilities": sw.get("capabilities") or [],
            "security_evaluation_status": sw.get("security_evaluation_status"),
            "compatibility_info": sw.get("compatibility_info") or {},
            "member_agent_keys": [m["agent_key"] for m in (sw.get("members") or [])],
            "metrics_15m": {
                "succeeded": st["SUCCEEDED"],
                "failed": st["FAILED"],
                "running": st["RUNNING"],
                "pending": st["PENDING"],
                "failure_rate": max(calc_fail_rate, float(perf.get("failure_rate", 0.0) or 0.0)),
                "avg_latency_ms": float(perf.get("avg_latency_ms", 0.0) or 0.0),
                "invalid_output_rate": float(perf.get("invalid_output_rate", 0.0) or 0.0),
            },
        })

    sanitized_agents: List[Dict[str, Any]] = []
    for ag in agents:
        h = ag.get("health") or {}
        sanitized_agents.append({
            "agent_key": ag["agent_key"],
            "version": ag.get("version"),
            "model_version": ag.get("model_version"),
            "is_active": ag.get("is_active", True),
            "health_status": h.get("health_status", "UNKNOWN"),
            "availability": h.get("availability", True),
            "failure_rate": float(h.get("failure_rate", 0.0) or 0.0),
            "avg_latency_ms": float(h.get("avg_latency_ms", 0.0) or 0.0),
            "invalid_output_rate": float(h.get("invalid_output_rate", 0.0) or 0.0),
            "security_status": h.get("security_status", "CLEAN"),
        })

    return {
        "generated_at": now_utc.isoformat(),
        "swarms": sanitized_swarms,
        "agents": sanitized_agents,
        "uncertain_expired_tasks": uncertain_expired,
    }


@router.get("/telemetry/deception", response_model=Dict[str, Any])
async def get_deception_telemetry(
    db: AsyncSession = Depends(get_db),
    _auth_meta: Tuple[str, str] = Depends(verify_guardian_hmac_request),
) -> Dict[str, Any]:
    """
    Sanitized DR-DAE aggregate posture telemetry for Guardian.
    Returns counts only (zero payloads, zero client IPs, zero canary secrets).
    """
    now_utc = datetime.now(timezone.utc)
    cutoff_24h = now_utc - timedelta(hours=24)

    active_envs = int(
        (
            await db.execute(
                select(func.count(DeceptionEnvironment.id)).where(
                    DeceptionEnvironment.status == "ACTIVE"
                )
            )
        ).scalar()
        or 0
    )
    contained_envs = int(
        (
            await db.execute(
                select(func.count(DeceptionEnvironment.id)).where(
                    DeceptionEnvironment.status == "CONTAINED"
                )
            )
        ).scalar()
        or 0
    )
    open_incidents = int(
        (
            await db.execute(
                select(func.count(DeceptionIncident.id)).where(
                    DeceptionIncident.status.in_(["DETECTED", "ANALYZED", "ESCALATED"])
                )
            )
        ).scalar()
        or 0
    )
    critical_incidents = int(
        (
            await db.execute(
                select(func.count(DeceptionIncident.id)).where(
                    DeceptionIncident.status.in_(["DETECTED", "ANALYZED", "ESCALATED"]),
                    DeceptionIncident.severity == "CRITICAL",
                )
            )
        ).scalar()
        or 0
    )
    canary_triggers_24h = int(
        (
            await db.execute(
                select(func.count(DeceptionInteraction.id)).where(
                    DeceptionInteraction.canary_triggered == True,
                    DeceptionInteraction.observed_at >= cutoff_24h,
                )
            )
        ).scalar()
        or 0
    )
    active_indicator_blocks = int(
        (
            await db.execute(
                select(func.count(ThreatIndicator.id)).where(
                    ThreatIndicator.is_active_block == True
                )
            )
        ).scalar()
        or 0
    )

    return {
        "generated_at": now_utc.isoformat(),
        "environments": {
            "active": active_envs,
            "contained": contained_envs,
        },
        "incidents": {
            "open": open_incidents,
            "critical_open": critical_incidents,
        },
        "canary_triggers_24h": canary_triggers_24h,
        "active_indicator_blocks": active_indicator_blocks,
    }


@router.get("/telemetry/evolution", response_model=Dict[str, Any])
async def get_evolution_telemetry(
    db: AsyncSession = Depends(get_db),
    _auth_meta: Tuple[str, str] = Depends(verify_guardian_hmac_request),
) -> Dict[str, Any]:
    """
    Sanitized Phase 10 agent evolution telemetry for Guardian.
    Exposes release lifecycle stages, canary/shadow metrics, and evaluation benchmarks only.
    Zero case text, zero complainant data, zero evidence content.
    """
    from domain.models.evolution import PlatformAgentEvaluationRecord, PlatformAgentReleaseRecord

    releases = (
        await db.execute(
            select(PlatformAgentReleaseRecord)
            .order_by(PlatformAgentReleaseRecord.updated_at.desc())
            .limit(50)
        )
    ).scalars().all()
    evaluations = (
        await db.execute(
            select(PlatformAgentEvaluationRecord)
            .order_by(PlatformAgentEvaluationRecord.evaluated_at.desc())
            .limit(50)
        )
    ).scalars().all()

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "releases": [
            {
                "agent_key": r.agent_key,
                "version": r.version,
                "generation_number": r.generation_number,
                "previous_approved_version": r.previous_approved_version,
                "rollback_target_version": r.rollback_target_version,
                "lifecycle_stage": r.lifecycle_stage,
                "shadow_agreement_rate": r.shadow_agreement_rate,
                "canary_traffic_percent": r.canary_traffic_percent,
                "is_approved": r.is_approved,
                "guardian_release_approved": r.guardian_release_approved,
            }
            for r in releases
        ],
        "evaluations": [
            {
                "agent_key": e.agent_key,
                "candidate_version": e.candidate_version,
                "baseline_version": e.baseline_version,
                "accuracy": e.accuracy,
                "precision": e.precision,
                "recall": e.recall,
                "false_positive_rate": e.false_positive_rate,
                "false_negative_rate": e.false_negative_rate,
                "evidence_grounding_score": e.evidence_grounding_score,
                "avg_latency_ms": e.avg_latency_ms,
                "security_robustness_score": e.security_robustness_score,
                "regression_delta": e.regression_delta,
                "overall_passed": e.overall_passed,
            }
            for e in evaluations
        ],
    }


@router.post("/actions/{action_type}", response_model=Dict[str, Any])
async def execute_bridge_action(
    action_type: str,
    payload: BridgeActionRequest,
    db: AsyncSession = Depends(get_db),
    auth_meta: Tuple[str, str] = Depends(verify_guardian_hmac_request),
) -> Dict[str, Any]:
    """
    Controlled remote action bridge.
    Strictly disabled at L0 until Phase 0.5A certification and explicit enablement.
    """
    if not getattr(settings, "GUARDIAN_REMOTE_ACTIONS_ENABLED", False) or not getattr(
        settings, "GUARDIAN_CERTIFIED", False
    ):
        db.add(AuditEvent(
            actor_id=None,
            actor_role="guardian_service",
            action="GUARDIAN_BRIDGE_ACTION_BLOCKED_L0",
            resource_type="guardian_bridge",
            resource_id=action_type,
            metadata_json={"plan_id": payload.plan_id, "key_id": auth_meta[0]},
        ))
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ACTION_ENDPOINT_DISABLED_AT_L0: Remote actions are disabled until Phase 0.5A certification.",
        )

    from domain.models.registry import InvestigationTask, SwarmDefinition, SwarmVersion

    params = dict(payload.parameters or {})
    normalized_action = action_type.upper().strip()

    if normalized_action == "SWARM_FAILOVER_REDIRECT":
        primary_key = str(params.get("primary_swarm_key") or "").strip()
        standby_key = str(params.get("standby_swarm_key") or "").strip()
        idem_key = str(params.get("idempotency_key") or payload.plan_id).strip()
        if not primary_key or not standby_key or primary_key == standby_key:
            raise HTTPException(status_code=400, detail="Valid distinct primary_swarm_key and standby_swarm_key required.")

        # Idempotent duplicate check via AuditEvent
        existing_exec = (
            await db.execute(
                select(AuditEvent).where(
                    AuditEvent.action == "GUARDIAN_BRIDGE_SWARM_FAILOVER",
                    AuditEvent.resource_id == idem_key,
                )
            )
        ).scalar_one_or_none()
        if existing_exec is not None:
            return {
                "status": "ALREADY_EXECUTED_IDEMPOTENT",
                "action_type": normalized_action,
                "idempotency_key": idem_key,
                "primary_swarm_key": primary_key,
                "standby_swarm_key": standby_key,
            }

        primary = (await db.execute(select(SwarmDefinition).where(SwarmDefinition.swarm_key == primary_key))).scalar_one_or_none()
        standby = (await db.execute(select(SwarmDefinition).where(SwarmDefinition.swarm_key == standby_key))).scalar_one_or_none()
        if not primary or not standby:
            raise HTTPException(status_code=404, detail="Primary or standby swarm not found.")
        if standby.execution_mode == "ISOLATED":
            raise HTTPException(status_code=409, detail="Standby swarm is ISOLATED and ineligible for failover.")

        # Compatibility check: standby must satisfy primary's capabilities or requested capabilities
        req_caps = set(params.get("required_capabilities") or primary.capabilities or [])
        standby_caps = set(standby.capabilities or [])
        if req_caps and not req_caps.issubset(standby_caps):
            missing = sorted(req_caps - standby_caps)
            raise HTTPException(status_code=409, detail=f"Standby swarm lacks required capabilities: {missing}")

        # Reconcile uncertain tasks on primary before switching
        now_utc = datetime.now(timezone.utc)
        uncertain_tasks = (
            await db.execute(
                select(InvestigationTask).where(
                    InvestigationTask.swarm_id == primary.id,
                    InvestigationTask.status.in_(["PENDING", "DISPATCHED", "RUNNING"]),
                )
            )
        ).scalars().all()

        reconciled_redirected = 0
        reconciled_manual_review = 0
        for t in uncertain_tasks:
            if t.status in ("PENDING",) or (t.status == "RUNNING" and t.is_idempotent):
                t.swarm_id = standby.id
                t.status = "PENDING"
                reconciled_redirected += 1
            else:
                # Non-idempotent uncertain execution must NOT automatically retry without human reconciliation
                t.status = "RECONCILIATION_REQUIRED"
                reconciled_manual_review += 1

        primary.execution_mode = "ISOLATED"
        primary.health_status = "DEGRADED"
        standby.execution_mode = "ACTIVE"

        db.add(AuditEvent(
            actor_id=None,
            actor_role="guardian_service",
            action="GUARDIAN_BRIDGE_SWARM_FAILOVER",
            resource_type="swarm_failover",
            resource_id=idem_key,
            metadata_json={
                "plan_id": payload.plan_id,
                "primary_swarm_key": primary_key,
                "standby_swarm_key": standby_key,
                "redirected_tasks": reconciled_redirected,
                "manual_reconcile_tasks": reconciled_manual_review,
            },
        ))
        await db.commit()
        return {
            "status": "EXECUTED",
            "action_type": normalized_action,
            "idempotency_key": idem_key,
            "primary_swarm_key": primary_key,
            "standby_swarm_key": standby_key,
            "redirected_tasks": reconciled_redirected,
            "manual_reconcile_tasks": reconciled_manual_review,
        }

    if normalized_action == "SWARM_ISOLATE":
        swarm_key = str(params.get("swarm_key") or "").strip()
        target_mode = str(params.get("target_mode") or "ISOLATED").upper()
        if target_mode not in ("ACTIVE", "STANDBY", "ISOLATED"):
            raise HTTPException(status_code=400, detail="Invalid target_mode.")
        sw = (await db.execute(select(SwarmDefinition).where(SwarmDefinition.swarm_key == swarm_key))).scalar_one_or_none()
        if not sw:
            raise HTTPException(status_code=404, detail=f"Swarm '{swarm_key}' not found.")
        prev_mode = sw.execution_mode
        sw.execution_mode = target_mode
        db.add(AuditEvent(
            actor_id=None,
            actor_role="guardian_service",
            action="GUARDIAN_BRIDGE_SWARM_MODE_CHANGE",
            resource_type="swarm_definition",
            resource_id=swarm_key,
            metadata_json={"plan_id": payload.plan_id, "previous_mode": prev_mode, "new_mode": target_mode},
        ))
        await db.commit()
        return {"status": "EXECUTED", "swarm_key": swarm_key, "previous_mode": prev_mode, "new_mode": target_mode}

    if normalized_action == "SWARM_ROLLBACK":
        swarm_key = str(params.get("swarm_key") or "").strip()
        target_version = str(params.get("target_version") or "").strip()
        sw = (await db.execute(select(SwarmDefinition).where(SwarmDefinition.swarm_key == swarm_key))).scalar_one_or_none()
        if not sw:
            raise HTTPException(status_code=404, detail=f"Swarm '{swarm_key}' not found.")
        ver_q = select(SwarmVersion).where(SwarmVersion.swarm_id == sw.id, SwarmVersion.is_approved == True)
        if target_version:
            ver_q = ver_q.where(SwarmVersion.version == target_version)
        else:
            ver_q = ver_q.where(SwarmVersion.version != sw.current_version).order_by(SwarmVersion.created_at.desc())
        rollback_ver = (await db.execute(ver_q.limit(1))).scalar_one_or_none()
        if not rollback_ver:
            raise HTTPException(status_code=409, detail="No approved previous SwarmVersion available for rollback.")
        prev_ver = sw.current_version
        sw.current_version = rollback_ver.version
        db.add(AuditEvent(
            actor_id=None,
            actor_role="guardian_service",
            action="GUARDIAN_BRIDGE_SWARM_ROLLBACK",
            resource_type="swarm_version",
            resource_id=swarm_key,
            metadata_json={"plan_id": payload.plan_id, "from_version": prev_ver, "to_version": rollback_ver.version},
        ))
        await db.commit()
        return {"status": "EXECUTED", "swarm_key": swarm_key, "previous_version": prev_ver, "current_version": rollback_ver.version}

    if normalized_action == "AGENT_PROMOTE":
        from domain.models.evolution import PlatformAgentEvaluationRecord, PlatformAgentReleaseRecord
        from domain.models.registry import AgentDefinition, AgentVersion

        agent_key = str(params.get("agent_key") or "").strip()
        candidate_version = str(params.get("candidate_version") or "").strip()
        approved_by = str(params.get("approved_by") or "").strip()
        idem_key = str(params.get("idempotency_key") or payload.plan_id).strip()
        if not agent_key or not candidate_version or not approved_by:
            raise HTTPException(status_code=400, detail="agent_key, candidate_version, and approved_by are required.")

        already_done = (
            await db.execute(
                select(AuditEvent).where(
                    AuditEvent.action == "GUARDIAN_BRIDGE_AGENT_PROMOTED",
                    AuditEvent.resource_id == idem_key,
                )
            )
        ).scalar_one_or_none()
        if already_done is not None:
            return {"status": "IDEMPOTENT_REPLAY", "idempotency_key": idem_key, **(already_done.metadata_json or {})}

        eval_rec = (
            await db.execute(
                select(PlatformAgentEvaluationRecord)
                .where(
                    PlatformAgentEvaluationRecord.agent_key == agent_key,
                    PlatformAgentEvaluationRecord.candidate_version == candidate_version,
                )
                .order_by(PlatformAgentEvaluationRecord.evaluated_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if eval_rec is None or not eval_rec.overall_passed:
            raise HTTPException(status_code=409, detail="Promotion rejected: candidate has not passed evaluation/regression gates.")

        agent = (await db.execute(select(AgentDefinition).where(AgentDefinition.agent_key == agent_key))).scalar_one_or_none()
        release = (
            await db.execute(
                select(PlatformAgentReleaseRecord).where(
                    PlatformAgentReleaseRecord.agent_key == agent_key,
                    PlatformAgentReleaseRecord.version == candidate_version,
                )
            )
        ).scalar_one_or_none()
        if not agent or not release:
            raise HTTPException(status_code=404, detail=f"Candidate release '{agent_key}@{candidate_version}' not found.")

        prev_ver = agent.current_version
        ver_row = (
            await db.execute(
                select(AgentVersion).where(
                    AgentVersion.agent_id == agent.id,
                    AgentVersion.version == candidate_version,
                )
            )
        ).scalar_one_or_none()
        if ver_row is not None:
            ver_row.is_approved = True
            ver_row.status = "APPROVED"
            ver_row.approved_by_snapshot = approved_by

        agent.current_version = candidate_version
        release.previous_approved_version = prev_ver
        release.rollback_target_version = prev_ver
        release.lifecycle_stage = "PRODUCTION"
        release.is_approved = True
        release.guardian_release_approved = True
        release.canary_traffic_percent = 0
        release.human_approved_by_snapshot = approved_by
        release.human_approved_at = datetime.now(timezone.utc)

        db.add(AuditEvent(
            actor_id=None,
            actor_role="guardian_service",
            action="GUARDIAN_BRIDGE_AGENT_PROMOTED",
            resource_type="agent_release",
            resource_id=idem_key,
            metadata_json={"agent_key": agent_key, "previous_version": prev_ver, "current_version": candidate_version},
        ))
        await db.commit()
        return {"status": "EXECUTED", "agent_key": agent_key, "previous_version": prev_ver, "current_version": candidate_version}

    if normalized_action == "AGENT_ROLLBACK":
        from raic.evolution.service import EvolutionGovernanceError, EvolutionNotFoundError, agent_evolution_service

        agent_key = str(params.get("agent_key") or "").strip()
        target_version = str(params.get("target_version") or "").strip() or None
        reason = str(params.get("reason") or "Guardian remote rollback triggered.").strip()
        approved_by = str(params.get("approved_by") or "guardian_service").strip()
        try:
            res = await agent_evolution_service.rollback_generation(
                db,
                agent_key=agent_key,
                target_version=target_version,
                reason=reason,
                actor_label=approved_by,
            )
            return {"status": "EXECUTED", **res}
        except EvolutionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except EvolutionGovernanceError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Action '{normalized_action}' is not in certified allowlist.",
    )
