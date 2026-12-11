"""
Guardian Admin API Routes
=========================
Protected REST endpoints for supervisory visibility and human governance of
Rakshak Guardian.

All routes require administrator privileges (`get_current_admin`).
"""

import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from api.deps import get_current_admin, get_db
from domain.models.audit_event import AuditEvent
from domain.models.user import User
from guardian.config import guardian_settings
from guardian.core.coordinator import get_guardian_coordinator
from guardian.core.policy import PolicyAuthority
from guardian.models.engine import GuardianEngine, AutonomyLevel
from guardian.models.incident import (
    GuardianIncident,
    GuardianIncidentEvent,
    IncidentStatus,
    IncidentSeverity,
    IncidentEventType,
)
from guardian.models.recovery import (
    GuardianRecoveryPlan,
    GuardianExecutionRecord,
    GuardianVerificationRecord,
    PlanStatus,
)
from guardian.models.notification import GuardianNotification
from guardian.models.metrics import GuardianMetric
from guardian.schemas.events import (
    PlatformPulseSnapshot,
    IncidentSummary,
    IncidentDetail,
    IncidentTimelineEntry,
    ManualIncidentRequest,
    RecoveryPlanSummary,
    ApprovalRequest,
    RejectionRequest,
    GuardianSettingsResponse,
    EngineAutonomyUpdate,
)

guardian_router = APIRouter(prefix="", tags=["Guardian Supervisory System"])


# ── Platform Pulse ────────────────────────────────────────────────────────────

@guardian_router.get("/pulse", response_model=PlatformPulseSnapshot)
async def get_pulse(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Returns real-time top-level health snapshot of the Digital Rakshak platform."""
    coordinator = get_guardian_coordinator()
    return await coordinator.get_platform_pulse(db)


# ── Engines ───────────────────────────────────────────────────────────────────

@guardian_router.get("/engines")
async def list_engines(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Lists all registered Guardian engines, their status, health, and autonomy level."""
    coordinator = get_guardian_coordinator()
    await coordinator.ensure_all_engines_registered(db)

    stmt = select(GuardianEngine).order_by(GuardianEngine.engine_name)
    res = await db.execute(stmt)
    engines = res.scalars().all()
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
async def get_engine_detail(
    name: str,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Returns configuration and latest health report for a specific engine."""
    stmt = select(GuardianEngine).where(GuardianEngine.engine_name == name)
    res = await db.execute(stmt)
    e = res.scalar_one_or_none()
    if not e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Engine {name} not found")

    coordinator = get_guardian_coordinator()
    instance = coordinator.get_engine(name)
    live_health = await instance.report_health() if instance else {"status": "NOT_LOADED_IN_PROCESS"}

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


# ── Incidents ─────────────────────────────────────────────────────────────────

@guardian_router.get("/incidents", response_model=List[IncidentSummary])
async def list_incidents(
    severity: Optional[str] = Query(None, description="P0|P1|P2|P3|P4"),
    incident_status: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Lists operational failure incidents with optional severity and status filtering."""
    query = select(GuardianIncident).order_by(desc(GuardianIncident.detected_at))

    if severity:
        query = query.where(GuardianIncident.severity == severity.upper())
    if incident_status:
        query = query.where(GuardianIncident.status == incident_status.upper())

    query = query.offset(offset).limit(limit)
    res = await db.execute(query)
    incidents = res.scalars().all()

    return [
        IncidentSummary(
            id=str(inc.id),
            incident_number=inc.incident_number,
            title=inc.title,
            severity=inc.severity,
            status=inc.status,
            source_engine=inc.source_engine,
            affected_subsystems=inc.affected_subsystems or [],
            detected_at=inc.detected_at.isoformat() if inc.detected_at else "",
            resolved_at=inc.resolved_at.isoformat() if inc.resolved_at else None,
        )
        for inc in incidents
    ]


@guardian_router.get("/incidents/{incident_id}", response_model=IncidentDetail)
async def get_incident_detail(
    incident_id: str,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Returns full incident record along with its complete cryptographic event timeline."""
    try:
        inc_uuid = uuid.UUID(incident_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid incident UUID format")

    stmt = (
        select(GuardianIncident)
        .where(GuardianIncident.id == inc_uuid)
        .options(selectinload(GuardianIncident.events))
    )
    res = await db.execute(stmt)
    inc = res.scalar_one_or_none()

    if not inc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")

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
    admin: User = Depends(get_current_admin),
):
    """Allows an administrator to manually declare an incident."""
    coordinator = get_guardian_coordinator()
    inc = await coordinator.create_manual_incident(db, req, created_by_email=admin.email)
    return {
        "id": str(inc.id),
        "incident_number": inc.incident_number,
        "title": inc.title,
        "severity": inc.severity,
        "status": inc.status,
    }


@guardian_router.patch("/incidents/{incident_id}/status")
async def update_incident_status(
    incident_id: str,
    target_status: str = Query(..., description="RESOLVED|CLOSED|FALSE_POSITIVE"),
    notes: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Administrative status override (e.g. marking false positive or manual close)."""
    valid_overrides = {
        IncidentStatus.RESOLVED.value,
        IncidentStatus.CLOSED.value,
        IncidentStatus.FALSE_POSITIVE.value,
    }
    target_status = target_status.upper()
    if target_status not in valid_overrides:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Status must be one of {valid_overrides}",
        )

    try:
        inc_uuid = uuid.UUID(incident_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid incident UUID format")

    stmt = select(GuardianIncident).where(GuardianIncident.id == inc_uuid)
    res = await db.execute(stmt)
    inc = res.scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")

    old_status = inc.status

    if target_status == IncidentStatus.RESOLVED.value:
        ver_stmt = select(GuardianVerificationRecord).where(
            GuardianVerificationRecord.incident_id == inc_uuid,
            GuardianVerificationRecord.passed.is_(True),
        ).limit(1)
        ver_res = await db.execute(ver_stmt)
        if not ver_res.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Cannot mark incident RESOLVED without a passing GuardianVerificationRecord. "
                    "Use CLOSED or FALSE_POSITIVE for administrative closure."
                ),
            )

    inc.status = target_status
    if target_status == IncidentStatus.RESOLVED.value:
        inc.resolved_at = datetime.now(timezone.utc)

    coordinator = get_guardian_coordinator()
    await coordinator._append_incident_event(
        db=db,
        incident_id=incident_id,
        event_type=IncidentEventType.NOTE.value,
        engine_name="GuardianCore",
        actor=admin.email,
        payload={"action": "ADMIN_STATUS_OVERRIDE", "from": old_status, "to": target_status, "notes": notes},
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_INCIDENT_STATUS_OVERRIDE",
        resource_type="guardian_incident",
        resource_id=incident_id,
        metadata_json={"from": old_status, "to": target_status, "notes": notes},
    ))
    await db.commit()
    return {"id": incident_id, "status": inc.status, "previous_status": old_status}


# ── Recovery Plans & Human-in-the-Loop Governance ─────────────────────────────

@guardian_router.get("/recovery", response_model=List[RecoveryPlanSummary])
async def list_recovery_plans(
    plan_status: Optional[str] = Query(None, alias="status"),
    incident_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Lists proposed, pending, and completed recovery plans."""
    query = select(GuardianRecoveryPlan).order_by(desc(GuardianRecoveryPlan.created_at))

    if plan_status:
        query = query.where(GuardianRecoveryPlan.status == plan_status.upper())
    if incident_id:
        try:
            query = query.where(GuardianRecoveryPlan.incident_id == uuid.UUID(incident_id))
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid incident_id")

    query = query.limit(limit)
    res = await db.execute(query)
    plans = res.scalars().all()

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
async def get_recovery_plan_detail(
    plan_id: str,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Returns recovery plan detail along with execution and verification records."""
    try:
        p_uuid = uuid.UUID(plan_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid plan UUID format")

    stmt = (
        select(GuardianRecoveryPlan)
        .where(GuardianRecoveryPlan.id == p_uuid)
        .options(
            selectinload(GuardianRecoveryPlan.execution_records).selectinload(
                GuardianExecutionRecord.verification_records
            )
        )
    )
    res = await db.execute(stmt)
    plan = res.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recovery plan not found")

    executions = []
    for ex in plan.execution_records:
        verifications = [
            {
                "id": str(v.id),
                "verification_type": v.verification_type,
                "passed": v.passed,
                "confidence_score": v.confidence_score,
                "failure_reason": v.failure_reason,
                "verified_at": v.verified_at.isoformat() if v.verified_at else None,
            }
            for v in ex.verification_records
        ]
        executions.append(
            {
                "id": str(ex.id),
                "engine_name": ex.engine_name,
                "action_type": ex.action_type,
                "status": ex.status,
                "attempt_number": ex.attempt_number,
                "error_message": ex.error_message,
                "duration_ms": ex.duration_ms,
                "started_at": ex.started_at.isoformat() if ex.started_at else None,
                "completed_at": ex.completed_at.isoformat() if ex.completed_at else None,
                "verifications": verifications,
            }
        )

    return {
        "id": str(plan.id),
        "incident_id": str(plan.incident_id),
        "proposed_by_engine": plan.proposed_by_engine,
        "action_type": plan.action_type,
        "action_parameters": plan.action_parameters,
        "action_description": plan.action_description,
        "risk_level": plan.risk_level,
        "requires_approval": plan.requires_approval,
        "approved_by": str(plan.approved_by) if plan.approved_by else None,
        "approved_at": plan.approved_at.isoformat() if plan.approved_at else None,
        "rejected_by": str(plan.rejected_by) if plan.rejected_by else None,
        "rejected_at": plan.rejected_at.isoformat() if plan.rejected_at else None,
        "rejection_reason": plan.rejection_reason,
        "status": plan.status,
        "blast_radius_assessment": plan.blast_radius_assessment,
        "max_retries": plan.max_retries,
        "cooldown_seconds": plan.cooldown_seconds,
        "created_at": plan.created_at.isoformat() if plan.created_at else None,
        "executions": executions,
    }


@guardian_router.post("/recovery/{plan_id}/approve")
async def approve_recovery_plan(
    plan_id: str,
    req: ApprovalRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Admin human-in-the-loop approval: immediately releases and triggers execution of a plan."""
    coordinator = get_guardian_coordinator()
    try:
        plan = await coordinator.approve_recovery_plan(
            db=db,
            plan_id=plan_id,
            admin_user_id=admin.id,
            notes=req.notes,
        )
        db.add(AuditEvent(
            actor_id=admin.id,
            actor_role=admin.role,
            action="GUARDIAN_RECOVERY_PLAN_APPROVED",
            resource_type="guardian_recovery_plan",
            resource_id=plan_id,
            metadata_json={"action_type": plan.action_type, "notes": req.notes},
        ))
        await db.commit()
        return {"id": str(plan.id), "status": plan.status, "approved_by": str(admin.id)}
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to approve recovery plan")


@guardian_router.post("/recovery/{plan_id}/reject")
async def reject_recovery_plan(
    plan_id: str,
    req: RejectionRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Admin human-in-the-loop rejection: permanently blocks execution of this plan."""
    coordinator = get_guardian_coordinator()
    try:
        plan = await coordinator.reject_recovery_plan(
            db=db,
            plan_id=plan_id,
            admin_user_id=admin.id,
            reason=req.reason,
        )
        db.add(AuditEvent(
            actor_id=admin.id,
            actor_role=admin.role,
            action="GUARDIAN_RECOVERY_PLAN_REJECTED",
            resource_type="guardian_recovery_plan",
            resource_id=plan_id,
            metadata_json={"action_type": plan.action_type, "reason": req.reason},
        ))
        await db.commit()
        return {"id": str(plan.id), "status": plan.status, "rejected_by": str(admin.id)}
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


# ── Metrics & Notifications ───────────────────────────────────────────────────

@guardian_router.get("/metrics")
async def get_metrics(
    subsystem: Optional[str] = Query(None),
    metric_name: Optional[str] = Query(None),
    hours: int = Query(24, ge=1, le=720),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Returns time-series telemetry metrics recorded by Guardian."""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    query = select(GuardianMetric).where(GuardianMetric.recorded_at >= since)

    if subsystem:
        query = query.where(GuardianMetric.subsystem == subsystem.lower())
    if metric_name:
        query = query.where(GuardianMetric.metric_name == metric_name)

    query = query.order_by(GuardianMetric.recorded_at.asc()).limit(500)
    res = await db.execute(query)
    rows = res.scalars().all()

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
async def list_notifications(
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Lists recent dispatch notifications and escalation alerts."""
    stmt = (
        select(GuardianNotification)
        .order_by(desc(GuardianNotification.created_at))
        .limit(limit)
    )
    res = await db.execute(stmt)
    items = res.scalars().all()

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


# ── Configuration & Autonomy Settings ─────────────────────────────────────────

@guardian_router.get("/settings", response_model=GuardianSettingsResponse)
async def get_settings(admin: User = Depends(get_current_admin)):
    """Returns active runtime configuration settings for Guardian."""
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
    admin: User = Depends(get_current_admin),
):
    """Updates the autonomy level (L0–L3) for a specific Guardian engine."""
    try:
        PolicyAuthority.enforce_certification(update.autonomy_level)
    except PermissionError as exc:
        db.add(AuditEvent(
            actor_id=admin.id,
            actor_role=admin.role,
            action="GUARDIAN_AUTONOMY_ELEVATION_BLOCKED",
            resource_type="guardian_engine",
            resource_id=update.engine_name,
            metadata_json={"requested_level": update.autonomy_level, "reason": update.reason},
        ))
        await db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))

    stmt = select(GuardianEngine).where(GuardianEngine.engine_name == update.engine_name)
    res = await db.execute(stmt)
    engine = res.scalar_one_or_none()
    if not engine:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Engine {update.engine_name} not registered",
        )

    old_level = engine.autonomy_level
    engine.autonomy_level = update.autonomy_level
    engine.updated_at = datetime.now(timezone.utc)
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_AUTONOMY_UPDATED",
        resource_type="guardian_engine",
        resource_id=update.engine_name,
        metadata_json={
            "previous_level": old_level,
            "new_level": update.autonomy_level,
            "reason": update.reason,
            "certification_ref": getattr(guardian_settings, "GUARDIAN_CERTIFICATION_REF", None),
        },
    ))
    await db.commit()

    return {
        "engine_name": engine.engine_name,
        "previous_autonomy_level": old_level,
        "new_autonomy_level": engine.autonomy_level,
    }
