"""
DR-DAE Administrative & Threat Intelligence Endpoints (Part 10: /v1/deception/*)
================================================================================
Access control invariants:
  - Environment administration, canary minting, and resets -> `admin` ONLY.
  - Interactions, incidents, canary verification, and ThreatIndicator CTI feed
    -> `admin`, `police`, and `cyber_cell` ONLY (explicitly denies `citizen` & `banker`).
  - Every query and mutation creates an `AuditEvent`.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_admin, get_current_user, get_db
from core.case_access import record_audit_event_safe
from deception.isolation import DeceptionIsolationViolation
from deception.service import DeceptionService
from domain.models.deception import (
    DeceptionEnvironment,
    DeceptionIncident,
    DeceptionInteraction,
    DeceptionResource,
    ThreatIndicator,
)
from domain.models.registry import PlatformOutboxEvent
from domain.models.user import User

router = APIRouter(tags=["Defensive Deception Intelligence"])

DECEPTION_OBSERVER_ROLES = frozenset({"admin", "police", "cyber_cell"})
ALLOWED_INCIDENT_STATUSES = frozenset({
    "DETECTED",
    "ANALYZED",
    "CONTAINED",
    "ESCALATED",
    "RESOLVED",
    "FALSE_POSITIVE",
})


async def require_deception_observer(user: User = Depends(get_current_user)) -> User:
    """Restricts deception telemetry and CTI indicators to cyber investigators and admins."""
    if str(getattr(user, "role", "") or "").lower() not in DECEPTION_OBSERVER_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access restricted to cyber-cell, police investigators, and administrators.",
        )
    return user


class CreateCanaryResourceRequest(BaseModel):
    env_key: str = Field(default=DeceptionService.DEFAULT_ENV_KEY, min_length=2, max_length=64)
    resource_key: str = Field(..., min_length=3, max_length=100)
    resource_type: str = Field(
        ...,
        pattern="^(DECOY_AUTH_SERVICE|DECOY_API_ENDPOINT|SYNTHETIC_CASE_RECORD|CANARY_DOCUMENT|NON_PROD_CREDENTIAL)$",
    )
    route_or_identifier: str = Field(..., min_length=1, max_length=255)


class CanaryCheckRequest(BaseModel):
    candidate_token: str = Field(..., min_length=4, max_length=256)
    observed_context: str = Field(default="external_submission", min_length=1, max_length=255)
    source_ip: Optional[str] = Field(default=None, max_length=64)


class UpdateIncidentStatusRequest(BaseModel):
    status: str = Field(..., min_length=3, max_length=32)
    notes: Optional[str] = Field(default=None, max_length=500)


@router.get("/environments", response_model=List[Dict[str, Any]])
async def list_deception_environments(
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin),
) -> List[Dict[str, Any]]:
    rows = (
        await db.execute(select(DeceptionEnvironment).order_by(DeceptionEnvironment.created_at))
    ).scalars().all()
    if not rows:
        env = await DeceptionService.ensure_default_environment(db)
        await db.commit()
        rows = [env]

    await record_audit_event_safe(
        db,
        actor=admin_user,
        action="DRDAE_ENVIRONMENTS_VIEWED",
        resource_type="DECEPTION_ENVIRONMENT",
        resource_id=None,
        metadata_json={"count": len(rows)},
        commit=True,
    )

    return [
        {
            "id": str(env.id),
            "env_key": env.env_key,
            "name": env.name,
            "status": env.status,
            "boundary_mode": env.boundary_mode,
            "outbound_network_policy": env.outbound_network_policy,
            "max_requests_per_minute": env.max_requests_per_minute,
            "last_reset_at": env.last_reset_at.isoformat() if env.last_reset_at else None,
            "config_metadata": env.config_metadata or {},
            "created_at": env.created_at.isoformat() if env.created_at else None,
        }
        for env in rows
    ]


@router.post("/environments/{env_key}/reset", response_model=Dict[str, Any])
async def reset_deception_environment(
    env_key: str,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin),
) -> Dict[str, Any]:
    try:
        env = await DeceptionService.reset_environment(db, env_key=env_key, actor=admin_user)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    return {
        "env_key": env.env_key,
        "status": env.status,
        "boundary_mode": env.boundary_mode,
        "outbound_network_policy": env.outbound_network_policy,
        "last_reset_at": env.last_reset_at.isoformat() if env.last_reset_at else None,
        "message": "Environment reset cleanly and canary token hashes rotated.",
    }


@router.get("/resources", response_model=List[Dict[str, Any]])
async def list_deception_resources(
    env_key: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin),
) -> List[Dict[str, Any]]:
    stmt = select(DeceptionResource).order_by(desc(DeceptionResource.created_at))
    if env_key:
        env = (
            await db.execute(select(DeceptionEnvironment).where(DeceptionEnvironment.env_key == env_key))
        ).scalar_one_or_none()
        if env is None:
            return []
        stmt = stmt.where(DeceptionResource.environment_id == env.id)

    rows = (await db.execute(stmt)).scalars().all()
    await record_audit_event_safe(
        db,
        actor=admin_user,
        action="DRDAE_RESOURCES_VIEWED",
        resource_type="DECEPTION_RESOURCE",
        resource_id=None,
        metadata_json={"env_key": env_key, "count": len(rows)},
        commit=True,
    )

    return [
        {
            "id": str(res.id),
            "environment_id": str(res.environment_id),
            "resource_key": res.resource_key,
            "resource_type": res.resource_type,
            "route_or_identifier": res.route_or_identifier,
            "canary_token_prefix": res.canary_token_prefix,
            "is_active": res.is_active,
            "hit_count": res.hit_count,
            "created_at": res.created_at.isoformat() if res.created_at else None,
        }
        for res in rows
    ]


@router.post("/resources", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
async def create_canary_resource(
    payload: CreateCanaryResourceRequest,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin),
) -> Dict[str, Any]:
    try:
        created = await DeceptionService.create_canary_resource(
            db,
            env_key=payload.env_key,
            resource_key=payload.resource_key,
            resource_type=payload.resource_type,
            route_or_identifier=payload.route_or_identifier,
            actor=admin_user,
        )
    except DeceptionIsolationViolation as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    return created


@router.post("/canary/check", response_model=Dict[str, Any])
async def check_canary_token_exposure(
    payload: CanaryCheckRequest,
    db: AsyncSession = Depends(get_db),
    observer: User = Depends(require_deception_observer),
) -> Dict[str, Any]:
    """
    Allows authorized investigators or internal sensors to report a suspected leaked canary token.
    Never reveals raw canary hashes; opens a CRITICAL incident when matched.
    """
    matched = await DeceptionService.detect_canary_match(db, candidate_tokens=[payload.candidate_token])
    if matched is None:
        await record_audit_event_safe(
            db,
            actor=observer,
            action="DRDAE_CANARY_CHECK_NEGATIVE",
            resource_type="DECEPTION_RESOURCE",
            resource_id=None,
            metadata_json={"observed_context": payload.observed_context, "matched": False},
            commit=True,
        )
        return {"matched": False, "incident_id": None, "incident_code": None}

    result = await DeceptionService.process_decoy_interaction(
        db,
        route_path="/v1/deception/canary/check",
        http_method="POST",
        attempted_resource=payload.observed_context,
        raw_payload=b"",
        client_ip=payload.source_ip,
        user_agent="dr-dae-canary-sensor",
        candidate_tokens=[payload.candidate_token],
        request_metadata={"observed_context": payload.observed_context, "reported_by_role": observer.role},
    )
    await record_audit_event_safe(
        db,
        actor=observer,
        action="DRDAE_CANARY_CHECK_MATCHED",
        resource_type="DECEPTION_INCIDENT",
        resource_id=result.get("incident_id"),
        metadata_json={"observed_context": payload.observed_context, "resource_key": matched.resource_key},
        commit=True,
    )
    return {
        "matched": True,
        "resource_key": matched.resource_key,
        "resource_type": matched.resource_type,
        "incident_id": result.get("incident_id"),
        "incident_code": result.get("incident_code"),
        "severity": result.get("severity"),
        "defensive_actions": result.get("defensive_actions"),
    }


@router.get("/interactions", response_model=List[Dict[str, Any]])
async def list_deception_interactions(
    env_key: Optional[str] = Query(default=None),
    canary_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    observer: User = Depends(require_deception_observer),
) -> List[Dict[str, Any]]:
    stmt = select(DeceptionInteraction).order_by(desc(DeceptionInteraction.observed_at)).limit(limit)
    if env_key:
        env = (
            await db.execute(select(DeceptionEnvironment).where(DeceptionEnvironment.env_key == env_key))
        ).scalar_one_or_none()
        if env is None:
            return []
        stmt = stmt.where(DeceptionInteraction.environment_id == env.id)
    if canary_only:
        stmt = stmt.where(DeceptionInteraction.canary_triggered == True)

    rows = (await db.execute(stmt)).scalars().all()
    await record_audit_event_safe(
        db,
        actor=observer,
        action="DRDAE_INTERACTIONS_VIEWED",
        resource_type="DECEPTION_INTERACTION",
        resource_id=None,
        metadata_json={"env_key": env_key, "canary_only": canary_only, "count": len(rows)},
        commit=True,
    )

    return [
        {
            "id": str(row.id),
            "environment_id": str(row.environment_id),
            "resource_id": str(row.resource_id) if row.resource_id else None,
            "session_identifier": row.session_identifier,
            "sequence_number": row.sequence_number,
            "network_indicator": row.network_indicator,
            "user_agent": row.user_agent,
            "http_method": row.http_method,
            "endpoint_path": row.endpoint_path,
            "attempted_resource": row.attempted_resource,
            "payload_sha256": row.payload_sha256,
            "sanitized_payload_excerpt": row.sanitized_payload_excerpt,
            "canary_triggered": row.canary_triggered,
            "previous_hash": row.previous_hash,
            "event_hash": row.event_hash,
            "observed_at": row.observed_at.isoformat() if row.observed_at else None,
        }
        for row in rows
    ]


@router.get("/incidents", response_model=List[Dict[str, Any]])
async def list_deception_incidents(
    severity: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    observer: User = Depends(require_deception_observer),
) -> List[Dict[str, Any]]:
    stmt = select(DeceptionIncident).order_by(desc(DeceptionIncident.detected_at)).limit(limit)
    if severity:
        stmt = stmt.where(DeceptionIncident.severity == severity.upper())
    if status_filter:
        stmt = stmt.where(DeceptionIncident.status == status_filter.upper())

    rows = (await db.execute(stmt)).scalars().all()
    await record_audit_event_safe(
        db,
        actor=observer,
        action="DRDAE_INCIDENTS_VIEWED",
        resource_type="DECEPTION_INCIDENT",
        resource_id=None,
        metadata_json={"severity": severity, "status": status_filter, "count": len(rows)},
        commit=True,
    )

    return [
        {
            "id": str(inc.id),
            "incident_code": inc.incident_code,
            "environment_id": str(inc.environment_id),
            "primary_interaction_id": str(inc.primary_interaction_id) if inc.primary_interaction_id else None,
            "threat_category": inc.threat_category,
            "severity": inc.severity,
            "status": inc.status,
            "attacker_session_id": inc.attacker_session_id,
            "behavior_tags": inc.behavior_tags or [],
            "defensive_actions_taken": inc.defensive_actions_taken or [],
            "analysis_summary": inc.analysis_summary,
            "confidence_score": inc.confidence_score,
            "guardian_notified": inc.guardian_notified,
            "detected_at": inc.detected_at.isoformat() if inc.detected_at else None,
            "updated_at": inc.updated_at.isoformat() if inc.updated_at else None,
        }
        for inc in rows
    ]


@router.patch("/incidents/{incident_id}/status", response_model=Dict[str, Any])
async def update_deception_incident_status(
    incident_id: uuid.UUID,
    payload: UpdateIncidentStatusRequest,
    db: AsyncSession = Depends(get_db),
    observer: User = Depends(require_deception_observer),
) -> Dict[str, Any]:
    target_status = payload.status.strip().upper()
    if target_status not in ALLOWED_INCIDENT_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid incident status '{payload.status}'.",
        )

    incident = (
        await db.execute(select(DeceptionIncident).where(DeceptionIncident.id == incident_id))
    ).scalar_one_or_none()
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deception incident not found.")

    previous_status = incident.status
    incident.status = target_status
    if payload.notes:
        incident.analysis_summary = f"{incident.analysis_summary}\n[Officer Note]: {payload.notes.strip()}"

    if target_status in {"CONTAINED", "ESCALATED"}:
        db.add(PlatformOutboxEvent(
            id=uuid.uuid4(),
            stream_name="dr:deception:events",
            event_type=f"deception.incident.{target_status.lower()}",
            aggregate_type="DECEPTION_INCIDENT",
            aggregate_id=incident.id,
            payload={
                "incident_code": incident.incident_code,
                "previous_status": previous_status,
                "new_status": target_status,
            },
            status="PENDING",
        ))

    await record_audit_event_safe(
        db,
        actor=observer,
        action="DRDAE_INCIDENT_STATUS_UPDATED",
        resource_type="DECEPTION_INCIDENT",
        resource_id=incident.id,
        metadata_json={"previous_status": previous_status, "new_status": target_status},
        commit=False,
    )
    await db.commit()

    return {
        "id": str(incident.id),
        "incident_code": incident.incident_code,
        "previous_status": previous_status,
        "status": incident.status,
    }


@router.get("/indicators", response_model=Dict[str, Any])
async def list_deception_threat_indicators(
    active_only: bool = Query(default=True),
    indicator_type: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    observer: User = Depends(require_deception_observer),
) -> Dict[str, Any]:
    stmt = select(ThreatIndicator).order_by(desc(ThreatIndicator.last_seen_at)).limit(limit)
    if active_only:
        stmt = stmt.where(ThreatIndicator.is_active_block == True)
    if indicator_type:
        stmt = stmt.where(ThreatIndicator.indicator_type == indicator_type.upper())

    rows = (await db.execute(stmt)).scalars().all()
    await record_audit_event_safe(
        db,
        actor=observer,
        action="DRDAE_INDICATORS_VIEWED",
        resource_type="THREAT_INDICATOR",
        resource_id=None,
        metadata_json={"active_only": active_only, "indicator_type": indicator_type, "count": len(rows)},
        commit=True,
    )

    return {
        "intelligence_distinction": "UNVERIFIED_TELEMETRY_UNLESS_CANARY_CONFIRMED",
        "count": len(rows),
        "indicators": [
            {
                "id": str(ind.id),
                "incident_id": str(ind.incident_id) if ind.incident_id else None,
                "indicator_type": ind.indicator_type,
                "indicator_value": ind.indicator_value,
                "classification": ind.classification,
                "confidence_score": ind.confidence_score,
                "hit_count": ind.hit_count,
                "is_active_block": ind.is_active_block,
                "first_seen_at": ind.first_seen_at.isoformat() if ind.first_seen_at else None,
                "last_seen_at": ind.last_seen_at.isoformat() if ind.last_seen_at else None,
            }
            for ind in rows
        ],
    }
