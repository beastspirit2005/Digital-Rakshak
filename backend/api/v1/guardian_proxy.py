"""
Guardian Admin BFF Proxy Router
===============================
Preserves `/api/v1/guardian/*` endpoints for the `/admin/guardian` Next.js UI
when `GUARDIAN_BRIDGE_MODE=proxy`, forwarding authenticated admin requests to
the standalone `digital-rakshak-guardian` service over signed HMAC-SHA256.

Independent Failure Handling:
  - Bounded 3.0s HTTP timeout + short failure circuit breaker.
  - If the external Guardian service is offline, Digital Rakshak continues
    operating normally and `/pulse` returns a degraded `UNAVAILABLE` snapshot
    instead of throwing unhandled 500s.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_admin, get_db
from core.config import settings
from core.guardian_hmac import parse_service_secrets, sign_guardian_request
from domain.models.audit_event import AuditEvent
from domain.models.user import User

logger = logging.getLogger(__name__)

guardian_proxy_router = APIRouter(prefix="", tags=["Guardian Supervisory System (BFF Proxy)"])

_PROXY_TIMEOUT_SECONDS = 3.0
_CIRCUIT_OPEN_UNTIL: float = 0.0
_CONSECUTIVE_FAILURES: int = 0
_CIRCUIT_THRESHOLD = 3
_CIRCUIT_COOLDOWN_SECONDS = 15.0


def _reset_proxy_circuit() -> None:
    global _CIRCUIT_OPEN_UNTIL, _CONSECUTIVE_FAILURES
    _CIRCUIT_OPEN_UNTIL = 0.0
    _CONSECUTIVE_FAILURES = 0


def _trip_proxy_circuit() -> None:
    global _CIRCUIT_OPEN_UNTIL, _CONSECUTIVE_FAILURES
    _CONSECUTIVE_FAILURES += 1
    if _CONSECUTIVE_FAILURES >= _CIRCUIT_THRESHOLD:
        _CIRCUIT_OPEN_UNTIL = time.monotonic() + _CIRCUIT_COOLDOWN_SECONDS


async def _forward_to_guardian(
    method: str,
    guardian_path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Dict[str, Any]] = None,
    admin: User,
) -> Any:
    base_url = (getattr(settings, "GUARDIAN_SERVICE_URL", None) or "").strip().rstrip("/")
    secrets_map = parse_service_secrets(getattr(settings, "GUARDIAN_SERVICE_SECRETS", None))
    key_id = getattr(settings, "GUARDIAN_SERVICE_KEY_ID", "v1")
    secret = secrets_map.get(key_id, "")

    if not base_url or not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GUARDIAN_UNAVAILABLE: Standalone Guardian service is not configured.",
        )

    if time.monotonic() < _CIRCUIT_OPEN_UNTIL:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GUARDIAN_UNAVAILABLE: Guardian circuit breaker open.",
        )

    import json as _json
    body_bytes = _json.dumps(json_body, separators=(",", ":")).encode("utf-8") if json_body is not None else b""
    headers = sign_guardian_request(
        method=method,
        path=guardian_path,
        body_bytes=body_bytes,
        key_id=key_id,
        secret=secret,
    )
    headers["X-Admin-Actor-Id"] = str(admin.id)
    headers["X-Admin-Actor-Email"] = admin.email
    if json_body is not None:
        headers["Content-Type"] = "application/json"

    clean_params = {k: v for k, v in (params or {}).items() if v is not None}

    try:
        async with httpx.AsyncClient(timeout=_PROXY_TIMEOUT_SECONDS) as client:
            resp = await client.request(
                method=method,
                url=f"{base_url}{guardian_path}",
                params=clean_params,
                content=body_bytes if body_bytes else None,
                headers=headers,
            )
    except (httpx.RequestError, httpx.TimeoutException) as exc:
        _trip_proxy_circuit()
        logger.warning("Guardian service unreachable at %s%s: %s", base_url, guardian_path, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GUARDIAN_UNAVAILABLE: Supervisory control plane is currently unreachable.",
        )

    if resp.status_code >= 500:
        _trip_proxy_circuit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GUARDIAN_UNAVAILABLE: Supervisory control plane returned an upstream error.",
        )

    _reset_proxy_circuit()
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except Exception:
            detail = resp.text
        raise HTTPException(status_code=resp.status_code, detail=detail)

    return resp.json()


@guardian_proxy_router.get("/pulse")
async def proxy_pulse(admin: User = Depends(get_current_admin)):
    try:
        data = await _forward_to_guardian("GET", "/v1/guardian/pulse", admin=admin)
        if isinstance(data, dict):
            data.setdefault("guardian_reachable", True)
        return data
    except HTTPException as exc:
        if exc.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
            return {
                "snapshot_id": "unavailable",
                "overall_status": "UNAVAILABLE",
                "guardian_reachable": False,
                "subsystems": [],
                "active_incident_count": 0,
                "p0_count": 0,
                "p1_count": 0,
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
        raise


@guardian_proxy_router.get("/engines")
async def proxy_list_engines(admin: User = Depends(get_current_admin)):
    return await _forward_to_guardian("GET", "/v1/guardian/engines", admin=admin)


@guardian_proxy_router.get("/engines/{name}")
async def proxy_engine_detail(name: str, admin: User = Depends(get_current_admin)):
    return await _forward_to_guardian("GET", f"/v1/guardian/engines/{name}", admin=admin)


@guardian_proxy_router.get("/incidents")
async def proxy_list_incidents(
    severity: Optional[str] = Query(None),
    incident_status: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    admin: User = Depends(get_current_admin),
):
    return await _forward_to_guardian(
        "GET",
        "/v1/guardian/incidents",
        params={"severity": severity, "status": incident_status, "limit": limit, "offset": offset},
        admin=admin,
    )


@guardian_proxy_router.get("/incidents/{incident_id}")
async def proxy_incident_detail(incident_id: str, admin: User = Depends(get_current_admin)):
    return await _forward_to_guardian("GET", f"/v1/guardian/incidents/{incident_id}", admin=admin)


@guardian_proxy_router.post("/incidents", status_code=status.HTTP_201_CREATED)
async def proxy_create_incident(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian("POST", "/v1/guardian/incidents", json_body=body, admin=admin)
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_MANUAL_INCIDENT_CREATED",
        resource_type="guardian_incident",
        resource_id=str(res.get("id", "unknown")),
        metadata_json={"title": body.get("title"), "severity": body.get("severity")},
    ))
    await db.commit()
    return res


@guardian_proxy_router.patch("/incidents/{incident_id}/status")
async def proxy_update_incident_status(
    incident_id: str,
    target_status: str = Query(...),
    notes: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    res = await _forward_to_guardian(
        "PATCH",
        f"/v1/guardian/incidents/{incident_id}/status",
        params={"target_status": target_status, "notes": notes},
        admin=admin,
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_INCIDENT_STATUS_OVERRIDE",
        resource_type="guardian_incident",
        resource_id=incident_id,
        metadata_json={"target_status": target_status, "notes": notes},
    ))
    await db.commit()
    return res


@guardian_proxy_router.get("/recovery")
async def proxy_list_recovery(
    plan_status: Optional[str] = Query(None, alias="status"),
    incident_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(get_current_admin),
):
    return await _forward_to_guardian(
        "GET",
        "/v1/guardian/recovery",
        params={"status": plan_status, "incident_id": incident_id, "limit": limit},
        admin=admin,
    )


@guardian_proxy_router.get("/recovery/{plan_id}")
async def proxy_recovery_detail(plan_id: str, admin: User = Depends(get_current_admin)):
    return await _forward_to_guardian("GET", f"/v1/guardian/recovery/{plan_id}", admin=admin)


@guardian_proxy_router.post("/recovery/{plan_id}/approve")
async def proxy_approve_recovery(
    plan_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian(
        "POST", f"/v1/guardian/recovery/{plan_id}/approve", json_body=body, admin=admin
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_RECOVERY_PLAN_APPROVED",
        resource_type="guardian_recovery_plan",
        resource_id=plan_id,
        metadata_json={"notes": body.get("notes")},
    ))
    await db.commit()
    return res


@guardian_proxy_router.post("/recovery/{plan_id}/reject")
async def proxy_reject_recovery(
    plan_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian(
        "POST", f"/v1/guardian/recovery/{plan_id}/reject", json_body=body, admin=admin
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_RECOVERY_PLAN_REJECTED",
        resource_type="guardian_recovery_plan",
        resource_id=plan_id,
        metadata_json={"reason": body.get("reason")},
    ))
    await db.commit()
    return res


@guardian_proxy_router.get("/metrics")
async def proxy_metrics(
    subsystem: Optional[str] = Query(None),
    metric_name: Optional[str] = Query(None),
    hours: int = Query(24, ge=1, le=720),
    admin: User = Depends(get_current_admin),
):
    return await _forward_to_guardian(
        "GET",
        "/v1/guardian/metrics",
        params={"subsystem": subsystem, "metric_name": metric_name, "hours": hours},
        admin=admin,
    )


@guardian_proxy_router.get("/notifications")
async def proxy_notifications(
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(get_current_admin),
):
    return await _forward_to_guardian(
        "GET", "/v1/guardian/notifications", params={"limit": limit}, admin=admin
    )


@guardian_proxy_router.get("/settings")
async def proxy_get_settings(admin: User = Depends(get_current_admin)):
    return await _forward_to_guardian("GET", "/v1/guardian/settings", admin=admin)


@guardian_proxy_router.patch("/settings/engine-autonomy")
async def proxy_update_autonomy(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian(
        "PATCH", "/v1/guardian/settings/engine-autonomy", json_body=body, admin=admin
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_AUTONOMY_UPDATED",
        resource_type="guardian_engine",
        resource_id=str(body.get("engine_name", "unknown")),
        metadata_json={"requested_level": body.get("autonomy_level"), "reason": body.get("reason")},
    ))
    await db.commit()
    return res


@guardian_proxy_router.get("/swarms")
async def proxy_list_swarms(admin: User = Depends(get_current_admin)):
    try:
        data = await _forward_to_guardian("GET", "/v1/guardian/swarms", admin=admin)
        return data
    except HTTPException as exc:
        if exc.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
            return {"guardian_reachable": False, "swarms": []}
        raise


@guardian_proxy_router.get("/swarms/{swarm_key}/health")
async def proxy_swarm_health(swarm_key: str, admin: User = Depends(get_current_admin)):
    return await _forward_to_guardian(
        "GET", f"/v1/guardian/swarms/{swarm_key}/health", admin=admin
    )


@guardian_proxy_router.post("/swarms/{swarm_key}/failover")
async def proxy_swarm_failover(
    swarm_key: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian(
        "POST", f"/v1/guardian/swarms/{swarm_key}/failover", json_body=body, admin=admin
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_SWARM_FAILOVER_REQUESTED",
        resource_type="guardian_swarm",
        resource_id=swarm_key,
        metadata_json=body if isinstance(body, dict) else {},
    ))
    await db.commit()
    return res


@guardian_proxy_router.post("/swarms/{swarm_key}/isolate")
async def proxy_swarm_isolate(
    swarm_key: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian(
        "POST", f"/v1/guardian/swarms/{swarm_key}/isolate", json_body=body, admin=admin
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_SWARM_ISOLATE_REQUESTED",
        resource_type="guardian_swarm",
        resource_id=swarm_key,
        metadata_json=body if isinstance(body, dict) else {},
    ))
    await db.commit()
    return res


@guardian_proxy_router.post("/swarms/{swarm_key}/rollback")
async def proxy_swarm_rollback(
    swarm_key: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian(
        "POST", f"/v1/guardian/swarms/{swarm_key}/rollback", json_body=body, admin=admin
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_SWARM_ROLLBACK_REQUESTED",
        resource_type="guardian_swarm",
        resource_id=swarm_key,
        metadata_json=body if isinstance(body, dict) else {},
    ))
    await db.commit()
    return res


@guardian_proxy_router.get("/agents/{agent_key}/lifecycle")
async def proxy_agent_lifecycle(agent_key: str, admin: User = Depends(get_current_admin)):
    return await _forward_to_guardian(
        "GET", f"/v1/guardian/agents/{agent_key}/lifecycle", admin=admin
    )


@guardian_proxy_router.post("/agents/{agent_key}/evaluations")
async def proxy_submit_agent_evaluation(
    agent_key: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian(
        "POST", f"/v1/guardian/agents/{agent_key}/evaluations", json_body=body, admin=admin
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_AGENT_EVALUATION_SUBMITTED",
        resource_type="guardian_agent_evolution",
        resource_id=agent_key,
        metadata_json={"candidate_version": body.get("candidate_version") if isinstance(body, dict) else None},
    ))
    await db.commit()
    return res


@guardian_proxy_router.post("/agents/{agent_key}/lifecycle/approve")
async def proxy_approve_agent_lifecycle(
    agent_key: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian(
        "POST", f"/v1/guardian/agents/{agent_key}/lifecycle/approve", json_body=body, admin=admin
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_AGENT_RELEASE_APPROVED",
        resource_type="guardian_agent_evolution",
        resource_id=agent_key,
        metadata_json=body if isinstance(body, dict) else {},
    ))
    await db.commit()
    return res


@guardian_proxy_router.post("/agents/{agent_key}/lifecycle/rollback")
async def proxy_rollback_agent_lifecycle(
    agent_key: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    body = await request.json()
    res = await _forward_to_guardian(
        "POST", f"/v1/guardian/agents/{agent_key}/lifecycle/rollback", json_body=body, admin=admin
    )
    db.add(AuditEvent(
        actor_id=admin.id,
        actor_role=admin.role,
        action="GUARDIAN_AGENT_ROLLBACK_REQUESTED",
        resource_type="guardian_agent_evolution",
        resource_id=agent_key,
        metadata_json=body if isinstance(body, dict) else {},
    ))
    await db.commit()
    return res
