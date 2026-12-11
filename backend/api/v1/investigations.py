"""
DR-IO Investigative Orchestrator API Endpoints (Part 10)
======================================================
Exposes:
- POST /v1/investigations
- GET  /v1/investigations/{plan_id}
- GET  /v1/investigations/{plan_id}/plan
- GET  /v1/investigations/{plan_id}/tasks
- GET  /v1/investigations/{plan_id}/report
- POST /v1/investigations/{plan_id}/review

Enforces strict role authorization + object-level `can_user_access_case`
(BOLA prevention) and records `AuditEvent` entries for every transition.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_user, get_db, require_official_role
from core.case_access import can_user_access_case, record_audit_event_safe
from domain.models.case import Case
from domain.models.evidence import Evidence
from domain.models.registry import (
    AgentFinding,
    EvidenceReference,
    InvestigationPlan,
    InvestigationReport,
    InvestigationTask,
)
from domain.models.user import User
from raic.drio.orchestrator import DRIOOrchestrator
from raic.drio.schemas import (
    InvestigationReviewRequest,
    StartInvestigationRequest,
)

investigations_router = APIRouter()


def _parse_uuid(raw_id: str, label: str = "ID") -> uuid.UUID:
    try:
        return uuid.UUID(str(raw_id))
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} format.",
        )


async def _load_authorized_plan_and_case(
    db: AsyncSession,
    plan_id: str,
    user: User,
) -> tuple[InvestigationPlan, Case]:
    plan_uuid = _parse_uuid(plan_id, "plan_id")
    plan = (
        await db.execute(select(InvestigationPlan).where(InvestigationPlan.id == plan_uuid))
    ).scalar_one_or_none()
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation plan not found.",
        )

    case = (
        await db.execute(select(Case).where(Case.id == plan.case_id))
    ).scalar_one_or_none()
    if case is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Linked case not found.",
        )

    allowed, reason = can_user_access_case(case, user)
    if not allowed:
        await record_audit_event_safe(
            db,
            actor=user,
            action="DRIO_ACCESS_DENIED",
            resource_type="INVESTIGATION_PLAN",
            resource_id=plan.id,
            metadata_json={"case_id": str(case.id), "reason": reason},
            commit=True,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=reason or "Not authorized to access this investigation.",
        )

    return plan, case


@investigations_router.get("")
@investigations_router.get("/")
async def list_investigation_plans(
    case_id: Optional[str] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_official_role),
) -> Dict[str, Any]:
    """List DR-IO investigation plans scoped cleanly to authorized cases."""
    stmt = select(InvestigationPlan).order_by(desc(InvestigationPlan.created_at)).limit(limit)
    if case_id:
        stmt = stmt.where(InvestigationPlan.case_id == _parse_uuid(case_id, "case_id"))

    plans = (await db.execute(stmt)).scalars().all()
    if not plans:
        return {"total": 0, "investigations": []}

    case_ids = list({p.case_id for p in plans if p.case_id})
    cases = (
        await db.execute(select(Case).where(Case.id.in_(case_ids)))
    ).scalars().all()
    case_by_id = {c.id: c for c in cases}

    items: List[Dict[str, Any]] = []
    for p in plans:
        linked_case = case_by_id.get(p.case_id)
        if linked_case is None:
            continue
        allowed, _ = can_user_access_case(linked_case, current_user)
        if not allowed:
            continue
        items.append({
            "plan_id": str(p.id),
            "case_id": str(p.case_id),
            "case_number": linked_case.case_number,
            "correlation_id": p.correlation_id,
            "fraud_category": p.fraud_category,
            "policy_validation_status": p.policy_validation_status,
            "status": p.status,
            "selected_agents": p.selected_agents or [],
            "objectives": p.objectives or [],
            "created_at": p.created_at.isoformat() if p.created_at else None,
        })

    return {"total": len(items), "investigations": items}


@investigations_router.post("", status_code=status.HTTP_201_CREATED)
async def start_investigation(
    req: StartInvestigationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_official_role),
) -> Dict[str, Any]:
    """Initiate a DR-IO multi-agent investigation plan and execution for an authorized case."""
    case_uuid = _parse_uuid(req.case_id, "case_id")
    case = (await db.execute(select(Case).where(Case.id == case_uuid))).scalar_one_or_none()
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found.")

    allowed, reason = can_user_access_case(case, current_user)
    if not allowed:
        await record_audit_event_safe(
            db,
            actor=current_user,
            action="DRIO_START_DENIED",
            resource_type="CASE",
            resource_id=case.id,
            metadata_json={"reason": reason},
            commit=True,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)

    ev_rows = (
        await db.execute(select(Evidence).where(Evidence.case_id == case.id))
    ).scalars().all()

    orchestrator = DRIOOrchestrator()
    res = await orchestrator.run_investigation(
        db,
        case=case,
        evidence_records=ev_rows,
        actor=current_user,
        proposed_objectives=req.proposed_objectives,
        max_cost_tier=req.max_cost_tier,
        execute_tasks=req.execute_immediately,
    )

    return {
        "plan_id": str(res.plan.id),
        "case_id": str(case.id),
        "correlation_id": res.plan.correlation_id,
        "fraud_category": res.context.fraud_category,
        "status": res.plan.status,
        "policy_validation_status": res.validation.status,
        "policy_violations": res.validation.violations,
        "selected_agents": res.plan.selected_agents,
        "task_count": len(res.tasks),
        "report": res.report.model_dump(),
    }


@investigations_router.get("/{plan_id}")
@investigations_router.get("/{plan_id}/plan")
async def get_investigation_plan(
    plan_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Retrieve structured investigation plan and policy validation verdict."""
    plan, _ = await _load_authorized_plan_and_case(db, plan_id, current_user)
    return {
        "plan_id": str(plan.id),
        "case_id": str(plan.case_id),
        "correlation_id": plan.correlation_id,
        "fraud_category": plan.fraud_category,
        "objectives": plan.objectives,
        "structured_context": plan.structured_context,
        "selected_agents": plan.selected_agents,
        "policy_validation_status": plan.policy_validation_status,
        "policy_violations": plan.policy_violations,
        "status": plan.status,
        "created_at": plan.created_at.isoformat() if plan.created_at else None,
        "updated_at": plan.updated_at.isoformat() if plan.updated_at else None,
    }


@investigations_router.get("/{plan_id}/tasks")
async def get_investigation_tasks(
    plan_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """List durable investigation tasks dispatched for a plan."""
    plan, _ = await _load_authorized_plan_and_case(db, plan_id, current_user)
    tasks = (
        await db.execute(
            select(InvestigationTask)
            .where(InvestigationTask.plan_id == plan.id)
            .order_by(InvestigationTask.created_at.asc())
        )
    ).scalars().all()

    return {
        "plan_id": str(plan.id),
        "case_id": str(plan.case_id),
        "tasks": [
            {
                "task_id": str(t.id),
                "agent_id": str(t.agent_id),
                "agent_version": t.agent_version,
                "task_type": t.task_type,
                "idempotency_key": t.idempotency_key,
                "depends_on_task_ids": t.depends_on_task_ids,
                "required_permissions": t.required_permissions,
                "status": t.status,
                "attempt_count": t.attempt_count,
                "timeout_seconds": t.timeout_seconds,
                "is_idempotent": t.is_idempotent,
                "dispatched_at": t.dispatched_at.isoformat() if t.dispatched_at else None,
                "completed_at": t.completed_at.isoformat() if t.completed_at else None,
            }
            for t in tasks
        ],
    }


@investigations_router.get("/{plan_id}/report")
async def get_investigation_report(
    plan_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Retrieve the consolidated InvestigationReport with Verified vs Analytical vs Unverified findings."""
    plan, _ = await _load_authorized_plan_and_case(db, plan_id, current_user)
    report = (
        await db.execute(
            select(InvestigationReport).where(InvestigationReport.plan_id == plan.id)
        )
    ).scalar_one_or_none()
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation report has not been generated yet.",
        )

    findings = (
        await db.execute(
            select(AgentFinding).where(AgentFinding.case_id == plan.case_id)
        )
    ).scalars().all()
    ev_refs = (
        await db.execute(
            select(EvidenceReference).where(EvidenceReference.case_id == plan.case_id)
        )
    ).scalars().all()

    return {
        "report_id": str(report.id),
        "plan_id": str(report.plan_id),
        "case_id": str(report.case_id),
        "summary": report.summary,
        "verified_findings": report.verified_findings,
        "analytical_inferences": report.analytical_inferences,
        "unverified_intelligence": report.unverified_intelligence,
        "contradictions": report.contradictions,
        "missing_information": report.missing_information,
        "next_steps": report.next_steps,
        "human_review_status": report.human_review_status,
        "reviewed_by": str(report.reviewed_by) if report.reviewed_by else None,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "agent_finding_count": len(findings),
        "evidence_reference_count": len(ev_refs),
    }


@investigations_router.post("/{plan_id}/review")
async def review_investigation_report(
    plan_id: str,
    req: InvestigationReviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_official_role),
) -> Dict[str, Any]:
    """Record Human Investigator Review outcome for an InvestigationReport."""
    if (getattr(current_user, "role", "") or "").lower() not in ("admin", "police", "cyber_cell"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only investigators or administrators may certify human review status.",
        )

    plan, case = await _load_authorized_plan_and_case(db, plan_id, current_user)
    report = (
        await db.execute(
            select(InvestigationReport).where(InvestigationReport.plan_id == plan.id)
        )
    ).scalar_one_or_none()
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investigation report not found.")

    report.human_review_status = req.review_status
    report.reviewed_by = current_user.id

    await record_audit_event_safe(
        db,
        actor=current_user,
        action="DRIO_REPORT_REVIEWED",
        resource_type="INVESTIGATION_REPORT",
        resource_id=report.id,
        metadata_json={
            "plan_id": str(plan.id),
            "case_id": str(case.id),
            "review_status": req.review_status,
            "review_notes": req.review_notes,
        },
        commit=False,
    )
    await db.commit()

    return {
        "report_id": str(report.id),
        "plan_id": str(plan.id),
        "human_review_status": report.human_review_status,
        "reviewed_by": str(current_user.id),
    }
