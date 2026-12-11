"""
Guardian Service API Routes
===========================
Protected by fail-closed HMAC-SHA256 + Redis nonce verification (`verify_inbound_service_hmac`).
Called by Digital Rakshak's Admin BFF Proxy (`guardian_proxy.py`).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from guardian_app.clients.auth import verify_inbound_service_hmac
from guardian_app.config import guardian_settings
from guardian_app.core.coordinator import get_guardian_coordinator
from guardian_app.core.policy import PolicyAuthority
from guardian_app.db.models.engine import GuardianEngine
from guardian_app.db.models.incident import (
    GuardianIncident,
    IncidentEventType,
    IncidentStatus,
)
from guardian_app.db.models.metrics import GuardianMetric
from guardian_app.db.models.notification import GuardianNotification
from guardian_app.db.models.recovery import (
    GuardianExecutionRecord,
    GuardianRecoveryPlan,
    GuardianVerificationRecord,
)
from guardian_app.db.session import get_db
from guardian_app.schemas.events import (
    ApprovalRequest,
    EngineAutonomyUpdate,
    GuardianSettingsResponse,
    IncidentDetail,
    IncidentSummary,
    IncidentTimelineEntry,
    ManualIncidentRequest,
    PlatformPulseSnapshot,
    RecoveryPlanSummary,
    RejectionRequest,
)

guardian_router = APIRouter(
    prefix="/v1/guardian",
    tags=["Guardian Control Plane"],
    dependencies=[Depends(verify_inbound_service_hmac)],
)


def _actor_snapshot(
    x_admin_actor_id: Optional[str] = Header(None, alias="X-Admin-Actor-Id"),
    x_admin_actor_email: Optional[str] = Header(None, alias="X-Admin-Actor-Email"),
) -> tuple[uuid.UUID, str]:
    try:
        actor_uuid = uuid.UUID(x_admin_actor_id) if x_admin_actor_id else uuid.UUID(int=0)
    except ValueError:
        actor_uuid = uuid.UUID(int=0)
    actor_email = (x_admin_actor_email or "admin@digitalrakshak.in").strip()[:255]
    return actor_uuid, actor_email


@guardian_router.get("/pulse", response_model=PlatformPulseSnapshot)
async def get_pulse(db: AsyncSession = Depends(get_db)):
    coord = get_guardian_coordinator()
    return await coord.get_platform_pulse(db)


@guardian_router.get("/engines")
async def list_engines(db: AsyncSession = Depends(get_db)):
    coord = get_guardian_coordinator()
    await coord.ensure_all_engines_registered(db)
    engines = (await db.execute(select(GuardianEngine).order_by(GuardianEngine.engine_name))).scalars().all()
    return [
        {
            "id": str(e.id),
            "engine_name": e.engine_name,
            "version": e.version,
            "description": e.description,
            "status": e.status,
            "autonomy_level": e.autonomy_level,
            "health_status": e.health_status,
            "last_heartbeat": e.last_heartbeat.isoformat() if e.last_heartbeat else None,
            "configuration": e.configuration,
            "registered_at": e.registered_at.isoformat() if e.registered_at else None,
        }
        for e in engines
    ]


@guardian_router.get("/engines/{name}")
async def get_engine_detail(name: str, db: AsyncSession = Depends(get_db)):
    e = (await db.execute(select(GuardianEngine).where(GuardianEngine.engine_name == name))).scalar_one_or_none()
    if not e:
        raise HTTPException(status_code=404, detail=f"Engine {name} not found")
    instance = get_guardian_coordinator().get_engine(name)
    live_health = await instance.report_health() if instance else {"status": "NOT_LOADED"}
    return {
        "id": str(e.id),
        "engine_name": e.engine_name,
        "version": e.version,
        "description": e.description,
        "status": e.status,
        "autonomy_level": e.autonomy_level,
        "health_status": e.health_status,
        "last_heartbeat": e.last_heartbeat.isoformat() if e.last_heartbeat else None,
        "configuration": e.configuration,
        "live_health_report": live_health,
    }


@guardian_router.get("/incidents", response_model=List[IncidentSummary])
async def list_incidents(
    severity: Optional[str] = Query(None),
    incident_status: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    q = select(GuardianIncident).order_by(desc(GuardianIncident.detected_at))
    if severity:
        q = q.where(GuardianIncident.severity == severity.upper())
    if incident_status:
        q = q.where(GuardianIncident.status == incident_status.upper())
    incidents = (await db.execute(q.offset(offset).limit(limit))).scalars().all()
    return [
        IncidentSummary(
            id=str(i.id),
            incident_number=i.incident_number,
            title=i.title,
            severity=i.severity,
            status=i.status,
            source_engine=i.source_engine,
            affected_subsystems=i.affected_subsystems or [],
            detected_at=i.detected_at.isoformat() if i.detected_at else "",
            resolved_at=i.resolved_at.isoformat() if i.resolved_at else None,
        )
        for i in incidents
    ]


@guardian_router.get("/incidents/{incident_id}", response_model=IncidentDetail)
async def get_incident_detail(incident_id: str, db: AsyncSession = Depends(get_db)):
    try:
        inc_uuid = uuid.UUID(incident_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid incident UUID format")
    inc = (await db.execute(
        select(GuardianIncident)
        .where(GuardianIncident.id == inc_uuid)
        .options(selectinload(GuardianIncident.events))
    )).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    timeline = [
        IncidentTimelineEntry(
            id=str(ev.id),
            event_type=ev.event_type,
            engine_name=ev.engine_name,
            actor=ev.actor,
            payload=ev.payload or {},
            previous_hash=ev.previous_hash,
            event_hash=ev.event_hash,
            created_at=ev.created_at.isoformat() if ev.created_at else "",
        )
        for ev in sorted(inc.events, key=lambda x: x.created_at)
    ]
    return IncidentDetail(
        id=str(inc.id),
        incident_number=inc.incident_number,
        title=inc.title,
        description=inc.description,
        severity=inc.severity,
        status=inc.status,
        source_engine=inc.source_engine,
        affected_subsystems=inc.affected_subsystems or [],
        affected_workflows=inc.affected_workflows or [],
        root_cause_hypothesis=inc.root_cause_hypothesis,
        confidence_score=inc.confidence_score,
        initial_telemetry=inc.initial_telemetry or {},
        detected_at=inc.detected_at.isoformat() if inc.detected_at else "",
        resolved_at=inc.resolved_at.isoformat() if inc.resolved_at else None,
        escalated_at=inc.escalated_at.isoformat() if inc.escalated_at else None,
        timeline=timeline,
    )


@guardian_router.post("/incidents", status_code=status.HTTP_201_CREATED)
async def create_manual_incident(
    req: ManualIncidentRequest,
    db: AsyncSession = Depends(get_db),
    actor: tuple[uuid.UUID, str] = Depends(_actor_snapshot),
):
    inc = await get_guardian_coordinator().create_manual_incident(db, req, created_by_email=actor[1])
    return {"id": str(inc.id), "incident_number": inc.incident_number, "title": inc.title, "severity": inc.severity, "status": inc.status}


@guardian_router.patch("/incidents/{incident_id}/status")
async def update_incident_status(
    incident_id: str,
    target_status: str = Query(...),
    notes: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    actor: tuple[uuid.UUID, str] = Depends(_actor_snapshot),
):
    valid = {IncidentStatus.RESOLVED.value, IncidentStatus.CLOSED.value, IncidentStatus.FALSE_POSITIVE.value}
    target_status = target_status.upper()
    if target_status not in valid:
        raise HTTPException(status_code=400, detail=f"Status must be one of {valid}")
    try:
        inc_uuid = uuid.UUID(incident_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid incident UUID")

    inc = (await db.execute(select(GuardianIncident).where(GuardianIncident.id == inc_uuid))).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")

    if target_status == IncidentStatus.RESOLVED.value:
        passed_ver = (await db.execute(
            select(GuardianVerificationRecord).where(
                GuardianVerificationRecord.incident_id == inc_uuid,
                GuardianVerificationRecord.passed.is_(True),
            ).limit(1)
        )).scalar_one_or_none()
        if not passed_ver:
            raise HTTPException(status_code=409, detail="Cannot mark RESOLVED without passing GuardianVerificationRecord.")

    old_status = inc.status
    inc.status = target_status
    if target_status == IncidentStatus.RESOLVED.value:
        inc.resolved_at = datetime.now(timezone.utc)

    await get_guardian_coordinator()._append_incident_event(
        db=db,
        incident_id=incident_id,
        event_type=IncidentEventType.NOTE.value,
        engine_name="GuardianCore",
        actor=actor[1],
        payload={"action": "ADMIN_STATUS_OVERRIDE", "from": old_status, "to": target_status, "notes": notes},
    )
    await db.commit()
    return {"id": incident_id, "status": inc.status, "previous_status": old_status}


@guardian_router.get("/recovery", response_model=List[RecoveryPlanSummary])
async def list_recovery_plans(
    plan_status: Optional[str] = Query(None, alias="status"),
    incident_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    q = select(GuardianRecoveryPlan).order_by(desc(GuardianRecoveryPlan.created_at))
    if plan_status:
        q = q.where(GuardianRecoveryPlan.status == plan_status.upper())
    if incident_id:
        try:
            q = q.where(GuardianRecoveryPlan.incident_id == uuid.UUID(incident_id))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid incident_id")
    plans = (await db.execute(q.limit(limit))).scalars().all()
    return [
        RecoveryPlanSummary(
            id=str(p.id),
            incident_id=str(p.incident_id),
            proposed_by_engine=p.proposed_by_engine,
            action_type=p.action_type,
            action_description=p.action_description,
            risk_level=p.risk_level,
            requires_approval=p.requires_approval,
            status=p.status,
            created_at=p.created_at.isoformat() if p.created_at else "",
        )
        for p in plans
    ]


@guardian_router.get("/recovery/{plan_id}")
async def get_recovery_plan_detail(plan_id: str, db: AsyncSession = Depends(get_db)):
    try:
        p_uuid = uuid.UUID(plan_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid plan UUID")
    plan = (await db.execute(
        select(GuardianRecoveryPlan)
        .where(GuardianRecoveryPlan.id == p_uuid)
        .options(selectinload(GuardianRecoveryPlan.execution_records).selectinload(GuardianExecutionRecord.verification_records))
    )).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Recovery plan not found")
    return {
        "id": str(plan.id),
        "incident_id": str(plan.incident_id),
        "proposed_by_engine": plan.proposed_by_engine,
        "action_type": plan.action_type,
        "action_parameters": plan.action_parameters,
        "action_description": plan.action_description,
        "risk_level": plan.risk_level,
        "requires_approval": plan.requires_approval,
        "approved_by": str(plan.approved_by_id) if plan.approved_by_id else None,
        "approved_by_email": plan.approved_by_email,
        "approved_at": plan.approved_at.isoformat() if plan.approved_at else None,
        "rejected_by": str(plan.rejected_by_id) if plan.rejected_by_id else None,
        "rejected_by_email": plan.rejected_by_email,
        "rejected_at": plan.rejected_at.isoformat() if plan.rejected_at else None,
        "rejection_reason": plan.rejection_reason,
        "status": plan.status,
        "created_at": plan.created_at.isoformat() if plan.created_at else None,
        "executions": [
            {
                "id": str(ex.id),
                "action_type": ex.action_type,
                "status": ex.status,
                "attempt_number": ex.attempt_number,
                "duration_ms": ex.duration_ms,
                "error_message": ex.error_message,
                "verifications": [
                    {"id": str(v.id), "passed": v.passed, "failure_reason": v.failure_reason}
                    for v in ex.verification_records
                ],
            }
            for ex in plan.execution_records
        ],
    }


@guardian_router.post("/recovery/{plan_id}/approve")
async def approve_recovery_plan(
    plan_id: str,
    req: ApprovalRequest,
    db: AsyncSession = Depends(get_db),
    actor: tuple[uuid.UUID, str] = Depends(_actor_snapshot),
):
    try:
        plan = await get_guardian_coordinator().approve_recovery_plan(
            db=db, plan_id=plan_id, admin_user_id=actor[0], admin_email=actor[1], notes=req.notes
        )
        return {"id": str(plan.id), "status": plan.status, "approved_by": str(actor[0])}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@guardian_router.post("/recovery/{plan_id}/reject")
async def reject_recovery_plan(
    plan_id: str,
    req: RejectionRequest,
    db: AsyncSession = Depends(get_db),
    actor: tuple[uuid.UUID, str] = Depends(_actor_snapshot),
):
    try:
        plan = await get_guardian_coordinator().reject_recovery_plan(
            db=db, plan_id=plan_id, admin_user_id=actor[0], admin_email=actor[1], reason=req.reason
        )
        return {"id": str(plan.id), "status": plan.status, "rejected_by": str(actor[0])}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@guardian_router.get("/metrics")
async def get_metrics(
    subsystem: Optional[str] = Query(None),
    metric_name: Optional[str] = Query(None),
    hours: int = Query(24, ge=1, le=720),
    db: AsyncSession = Depends(get_db),
):
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    q = select(GuardianMetric).where(GuardianMetric.recorded_at >= since)
    if subsystem:
        q = q.where(GuardianMetric.subsystem == subsystem.lower())
    if metric_name:
        q = q.where(GuardianMetric.metric_name == metric_name)
    rows = (await db.execute(q.order_by(GuardianMetric.recorded_at.asc()).limit(500))).scalars().all()
    return [
        {
            "subsystem": r.subsystem,
            "metric_name": r.metric_name,
            "metric_value": r.metric_value,
            "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None,
        }
        for r in rows
    ]


@guardian_router.get("/notifications")
async def list_notifications(limit: int = Query(50, ge=1, le=200), db: AsyncSession = Depends(get_db)):
    items = (await db.execute(
        select(GuardianNotification).order_by(desc(GuardianNotification.created_at)).limit(limit)
    )).scalars().all()
    return [
        {
            "id": str(n.id),
            "incident_id": str(n.incident_id),
            "channel": n.channel,
            "priority": n.priority,
            "recipient": n.recipient,
            "subject": n.subject,
            "message": n.message,
            "status": n.status,
            "sent_at": n.sent_at.isoformat() if n.sent_at else None,
            "created_at": n.created_at.isoformat() if n.created_at else None,
        }
        for n in items
    ]


@guardian_router.get("/settings", response_model=GuardianSettingsResponse)
async def get_settings():
    return GuardianSettingsResponse(
        observation_interval_seconds=guardian_settings.GUARDIAN_OBSERVATION_INTERVAL_SECONDS,
        heartbeat_timeout_seconds=guardian_settings.GUARDIAN_HEARTBEAT_TIMEOUT_SECONDS,
        default_autonomy_level=guardian_settings.GUARDIAN_DEFAULT_AUTONOMY_LEVEL,
        max_auto_retries=guardian_settings.GUARDIAN_MAX_AUTO_RETRIES,
        cooldown_minutes=guardian_settings.GUARDIAN_COOLDOWN_MINUTES,
        escalation_timeout_minutes=guardian_settings.GUARDIAN_ESCALATION_TIMEOUT_MINUTES,
    )


@guardian_router.patch("/settings/engine-autonomy")
async def update_engine_autonomy(
    update: EngineAutonomyUpdate,
    db: AsyncSession = Depends(get_db),
):
    try:
        PolicyAuthority.enforce_certification(update.autonomy_level)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    engine = (await db.execute(
        select(GuardianEngine).where(GuardianEngine.engine_name == update.engine_name)
    )).scalar_one_or_none()
    if not engine:
        raise HTTPException(status_code=404, detail=f"Engine {update.engine_name} not registered")
    old_level = engine.autonomy_level
    engine.autonomy_level = update.autonomy_level
    engine.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return {
        "engine_name": engine.engine_name,
        "previous_autonomy_level": old_level,
        "new_autonomy_level": engine.autonomy_level,
    }


# ── Phase 6: Multi-Swarm Supervision Endpoints ───────────────────────────────────────────────

from guardian_app.clients.platform_client import platform_client  # noqa: E402
from guardian_app.core.evolution_governor import get_evolution_governor  # noqa: E402
from guardian_app.core.swarm_supervisor import get_swarm_supervisor  # noqa: E402
from guardian_app.db.models.swarm import (  # noqa: E402
    GuardianSwarmState,
    SwarmFailoverEvent,
    SwarmHealthEvent,
)
from guardian_app.schemas.events import (  # noqa: E402
    AgentEvaluationSubmissionRequest,
    AgentReleaseApprovalRequest,
    AgentRollbackRequest,
    SwarmFailoverRequest,
    SwarmIsolateRequest,
    SwarmRollbackRequest,
)


@guardian_router.get("/swarms")
async def list_supervised_swarms(
    sync_live: bool = Query(True),
    db: AsyncSession = Depends(get_db),
):
    supervisor = get_swarm_supervisor()
    if sync_live:
        try:
            tel = await platform_client.fetch_swarm_telemetry()
            await supervisor.reconcile_swarm_telemetry(db, tel)
        except Exception:
            pass

    swarms = (await db.execute(select(GuardianSwarmState).order_by(GuardianSwarmState.swarm_key.asc()))).scalars().all()
    return {
        "guardian_certified": bool(getattr(guardian_settings, "GUARDIAN_CERTIFIED", False)),
        "swarms": [
            {
                "swarm_key": s.swarm_key,
                "name": s.name,
                "category": s.category,
                "execution_mode": s.execution_mode,
                "current_version": s.current_version,
                "available_versions": s.available_versions,
                "capabilities": s.capabilities,
                "health_status": s.health_status,
                "circuit_state": s.circuit_state,
                "consecutive_failures": s.consecutive_failures,
                "security_evaluation_status": s.security_evaluation_status,
                "last_failover_at": s.last_failover_at.isoformat() if s.last_failover_at else None,
                "last_health_check": s.last_health_check.isoformat() if s.last_health_check else None,
                "metrics_snapshot": s.metrics_snapshot,
            }
            for s in swarms
        ],
    }


@guardian_router.get("/swarms/{swarm_key}/health")
async def get_swarm_health_detail(swarm_key: str, db: AsyncSession = Depends(get_db)):
    swarm = (
        await db.execute(select(GuardianSwarmState).where(GuardianSwarmState.swarm_key == swarm_key))
    ).scalar_one_or_none()
    if swarm is None:
        raise HTTPException(status_code=404, detail=f"Swarm '{swarm_key}' not registered in Guardian")

    events = (
        await db.execute(
            select(SwarmHealthEvent)
            .where(SwarmHealthEvent.swarm_key == swarm_key)
            .order_by(desc(SwarmHealthEvent.recorded_at))
            .limit(25)
        )
    ).scalars().all()
    failovers = (
        await db.execute(
            select(SwarmFailoverEvent)
            .where(SwarmFailoverEvent.primary_swarm_key == swarm_key)
            .order_by(desc(SwarmFailoverEvent.created_at))
            .limit(10)
        )
    ).scalars().all()

    return {
        "swarm_key": swarm.swarm_key,
        "execution_mode": swarm.execution_mode,
        "health_status": swarm.health_status,
        "circuit_state": swarm.circuit_state,
        "consecutive_failures": swarm.consecutive_failures,
        "current_version": swarm.current_version,
        "metrics_snapshot": swarm.metrics_snapshot,
        "recent_health_events": [
            {
                "event_type": e.event_type,
                "health_status": e.health_status,
                "failure_rate": e.failure_rate,
                "avg_latency_ms": e.avg_latency_ms,
                "details": e.details,
                "recorded_at": e.recorded_at.isoformat() if e.recorded_at else None,
            }
            for e in events
        ],
        "recent_failovers": [
            {
                "idempotency_key": f.idempotency_key,
                "standby_swarm_key": f.standby_swarm_key,
                "status": f.status,
                "reconciled_task_count": f.reconciled_task_count,
                "outcome_verified": f.outcome_verified,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in failovers
        ],
    }


@guardian_router.post("/swarms/{swarm_key}/failover")
async def trigger_swarm_failover(
    swarm_key: str,
    req: SwarmFailoverRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        ev = await get_swarm_supervisor().trigger_failover(
            db,
            primary_swarm_key=swarm_key,
            standby_swarm_key=req.standby_swarm_key,
            reason=req.reason,
            idempotency_key=req.idempotency_key,
            required_capabilities=req.required_capabilities,
            force=req.force,
        )
        return {
            "idempotency_key": ev.idempotency_key,
            "primary_swarm_key": ev.primary_swarm_key,
            "standby_swarm_key": ev.standby_swarm_key,
            "status": ev.status,
            "reconciled_task_count": ev.reconciled_task_count,
            "outcome_verified": ev.outcome_verified,
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@guardian_router.post("/swarms/{swarm_key}/isolate")
async def isolate_or_set_swarm_mode(
    swarm_key: str,
    req: SwarmIsolateRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        return await get_swarm_supervisor().set_swarm_mode(
            db, swarm_key=swarm_key, target_mode=req.target_mode, reason=req.reason
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@guardian_router.post("/swarms/{swarm_key}/rollback")
async def rollback_swarm_version(
    swarm_key: str,
    req: SwarmRollbackRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        return await get_swarm_supervisor().rollback_swarm_version(
            db, swarm_key=swarm_key, target_version=req.target_version, reason=req.reason
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@guardian_router.get("/agents/{agent_key}/lifecycle")
async def get_agent_lifecycle_history(agent_key: str, db: AsyncSession = Depends(get_db)):
    return await get_swarm_supervisor().get_agent_lifecycle(db, agent_key)


@guardian_router.post("/agents/{agent_key}/evaluations")
async def submit_agent_evaluation(
    agent_key: str,
    req: AgentEvaluationSubmissionRequest,
    db: AsyncSession = Depends(get_db),
):
    return await get_evolution_governor().evaluate_candidate(
        db,
        agent_key=agent_key,
        candidate_version=req.candidate_version,
        baseline_version=req.baseline_version,
        evaluation_stage=req.evaluation_stage,
        accuracy=req.accuracy,
        precision=req.precision,
        recall=req.recall,
        false_positive_rate=req.false_positive_rate,
        false_negative_rate=req.false_negative_rate,
        evidence_grounding_score=req.evidence_grounding_score,
        avg_latency_ms=req.avg_latency_ms,
        resource_consumption_mb=req.resource_consumption_mb,
        security_robustness_score=req.security_robustness_score,
        generation_number=req.generation_number,
        shadow_agreement_rate=req.shadow_agreement_rate,
        metrics_payload=req.metrics_payload,
    )


@guardian_router.post("/agents/{agent_key}/lifecycle/approve")
async def approve_agent_release_lifecycle(
    agent_key: str,
    req: AgentReleaseApprovalRequest,
    db: AsyncSession = Depends(get_db),
    actor: tuple[uuid.UUID, str] = Depends(_actor_snapshot),
):
    try:
        return await get_evolution_governor().approve_release(
            db,
            agent_key=agent_key,
            candidate_version=req.candidate_version,
            admin_email=actor[1],
            execute_remote=req.execute_remote,
            notes=req.notes,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@guardian_router.post("/agents/{agent_key}/lifecycle/rollback")
async def rollback_agent_release_lifecycle(
    agent_key: str,
    req: AgentRollbackRequest,
    db: AsyncSession = Depends(get_db),
    actor: tuple[uuid.UUID, str] = Depends(_actor_snapshot),
):
    try:
        return await get_evolution_governor().rollback_agent_version(
            db,
            agent_key=agent_key,
            target_version=req.target_version,
            reason=req.reason,
            admin_email=actor[1],
            execute_remote=req.execute_remote,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
