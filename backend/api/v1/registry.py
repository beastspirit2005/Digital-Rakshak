"""
Phase 2 APIs — Agent Registry, Swarm Registry & Authorized Task Contracts
=========================================================================
Spec Part 10 endpoints:
  Agent Registry:
    GET  /v1/agents
    POST /v1/agents
    POST /v1/agents/bootstrap
    GET  /v1/agents/discover
    GET  /v1/agents/{agent_key}/capabilities
    GET  /v1/agents/{agent_key}/health
    POST /v1/agents/{agent_key}/health
    POST /v1/agents/{agent_key}/tasks
  Swarm Registry:
    GET  /v1/swarms
    GET  /v1/swarms/{swarm_key}/health
    GET  /v1/swarms/{swarm_key}/versions
    PATCH /v1/swarms/{swarm_key}/mode
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_admin, get_current_user, oauth2_scheme, require_official_role
from core.guardian_hmac import verify_guardian_hmac_request
from domain.models.user import User
from domain.services.registry_service import RegistryService
from domain.services.task_dispatch_service import (
    TaskAuthorizationError,
    TaskDispatchService,
    TaskNotFoundError,
)
from infrastructure.db.session import get_db
from shared.contracts.registry import (
    AgentHealthReportRequest,
    AgentRegistrationRequest,
    SwarmModeUpdateRequest,
)

agent_registry_router = APIRouter(tags=["Agent Registry"])
swarm_registry_router = APIRouter(tags=["Swarm Registry"])


class TaskDispatchRequest(BaseModel):
    case_id: uuid.UUID
    task_type: str = Field(..., min_length=2, max_length=100)
    idempotency_key: str = Field(..., min_length=4, max_length=128)
    swarm_key: Optional[str] = None
    caller_permissions: List[str] = Field(default_factory=list)
    input_payload: Dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    execute_sync: bool = Field(
        default=False,
        description="If true, runs agent execution immediately and returns AgentFindingContract.",
    )


async def _require_admin_or_guardian_hmac(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
    x_guardian_key_id: Optional[str] = Header(None, alias="X-Guardian-Key-Id"),
    x_guardian_timestamp: Optional[str] = Header(None, alias="X-Guardian-Timestamp"),
    x_guardian_nonce: Optional[str] = Header(None, alias="X-Guardian-Nonce"),
    x_guardian_signature: Optional[str] = Header(None, alias="X-Guardian-Signature"),
) -> str:
    if x_guardian_signature is not None:
        key_id, _ = await verify_guardian_hmac_request(
            request=request,
            x_guardian_key_id=x_guardian_key_id,
            x_guardian_timestamp=x_guardian_timestamp,
            x_guardian_nonce=x_guardian_nonce,
            x_guardian_signature=x_guardian_signature,
        )
        return f"guardian_hmac:{key_id}"

    user = await get_current_user(request=request, token=token, db=db)
    await get_current_admin(current_user=user)
    return user.email


# ── Agent Registry Endpoints ─────────────────────────────────────────────────

@agent_registry_router.get("", response_model=Dict[str, Any])
@agent_registry_router.get("/", response_model=Dict[str, Any])
async def list_registered_agents(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_official_role),
):
    agents = await RegistryService.list_agents(db)
    return {"total": len(agents), "agents": agents}


@agent_registry_router.post("", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
@agent_registry_router.post("/", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
async def register_agent_manifest(
    req: AgentRegistrationRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    return await RegistryService.register_agent(db, req, actor=admin)


@agent_registry_router.post("/bootstrap", response_model=Dict[str, Any])
async def bootstrap_registry_catalog(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    return await RegistryService.bootstrap_canonical_catalog(db, actor=admin)


@agent_registry_router.get("/discover", response_model=Dict[str, Any])
async def discover_agents(
    task_type: str = Query(..., min_length=2),
    evidence_type: Optional[str] = Query(None),
    permissions: List[str] = Query(default=[]),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_official_role),
):
    # Role baseline permissions merged only from explicit institutional scopes (never user-elevated)
    effective_perms = list(set(permissions) & _allowed_permissions_for_role(user.role)) if permissions else list(_allowed_permissions_for_role(user.role))
    matches = await RegistryService.discover_eligible_agents(
        db,
        task_type=task_type,
        caller_permissions=effective_perms,
        evidence_type=evidence_type,
    )
    return {"task_type": task_type, "matches": matches}


@agent_registry_router.get("/{agent_key}/capabilities", response_model=Dict[str, Any])
async def get_agent_capabilities(
    agent_key: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_official_role),
):
    detail = await RegistryService.get_agent_capabilities(db, agent_key)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_key}' not found")
    return detail


@agent_registry_router.get("/{agent_key}/health", response_model=Dict[str, Any])
async def get_agent_health(
    agent_key: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_official_role),
):
    detail = await RegistryService.get_agent_capabilities(db, agent_key)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_key}' not found")
    return {
        "agent_key": detail["agent_key"],
        "health_status": detail["health_status"],
        "availability": detail["availability"],
        "current_version": detail["current_version"],
    }


@agent_registry_router.post("/{agent_key}/health", response_model=Dict[str, Any])
async def update_agent_health(
    agent_key: str,
    report: AgentHealthReportRequest,
    db: AsyncSession = Depends(get_db),
    actor_label: str = Depends(_require_admin_or_guardian_hmac),
):
    updated = await RegistryService.record_agent_health(db, agent_key, report, actor_label=actor_label)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_key}' not found")
    return updated


@agent_registry_router.post("/{agent_key}/tasks", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
async def dispatch_agent_task(
    agent_key: str,
    req: TaskDispatchRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    allowed_perms = list(_allowed_permissions_for_role(admin.role))
    effective_perms = (
        list(set(req.caller_permissions) & set(allowed_perms))
        if req.caller_permissions
        else allowed_perms
    )
    try:
        task = await TaskDispatchService.create_task(
            db,
            case_id=req.case_id,
            agent_key=agent_key,
            task_type=req.task_type,
            idempotency_key=req.idempotency_key,
            caller_permissions=effective_perms,
            input_payload=req.input_payload,
            swarm_key=req.swarm_key,
            timeout_seconds=req.timeout_seconds,
            actor=admin,
        )
    except TaskAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid case_id '{req.case_id}' or constraint violation.",
        )

    outbox_summary = await TaskDispatchService.flush_outbox_to_streams(db, limit=10)
    finding = None
    if req.execute_sync:
        finding = (await TaskDispatchService.execute_task(db, task.id)).model_dump(mode="json")

    return {
        "task_id": str(task.id),
        "agent_key": agent_key,
        "status": task.status,
        "idempotency_key": task.idempotency_key,
        "outbox_dispatch": outbox_summary,
        "finding": finding,
    }


def _allowed_permissions_for_role(role: str) -> set[str]:
    r = (role or "").lower()
    if r == "admin":
        return {
            "case:read",
            "evidence:read",
            "evidence:verify",
            "transaction:read",
            "intelligence:correlate",
            "knowledge:read",
            "spatial:read",
            "graph:read",
        }
    if r in ("police", "cyber_cell"):
        return {"case:read", "evidence:read", "evidence:verify", "intelligence:correlate", "knowledge:read", "spatial:read", "graph:read"}
    if r in ("banker", "bank_employee"):
        return {"case:read", "transaction:read", "evidence:read", "knowledge:read"}
    return set()


# ── Swarm Registry Endpoints ─────────────────────────────────────────────────

@swarm_registry_router.get("", response_model=Dict[str, Any])
@swarm_registry_router.get("/", response_model=Dict[str, Any])
async def list_registered_swarms(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_official_role),
):
    swarms = await RegistryService.list_swarms(db)
    return {"total": len(swarms), "swarms": swarms}


@swarm_registry_router.get("/{swarm_key}/health", response_model=Dict[str, Any])
async def get_swarm_health(
    swarm_key: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_official_role),
):
    health = await RegistryService.get_swarm_health(db, swarm_key)
    if not health:
        raise HTTPException(status_code=404, detail=f"Swarm '{swarm_key}' not found")
    return health


@swarm_registry_router.get("/{swarm_key}/versions", response_model=Dict[str, Any])
async def get_swarm_versions(
    swarm_key: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_official_role),
):
    versions = await RegistryService.get_swarm_versions(db, swarm_key)
    if not versions:
        raise HTTPException(status_code=404, detail=f"Swarm '{swarm_key}' not found")
    return versions


@swarm_registry_router.patch("/{swarm_key}/mode", response_model=Dict[str, Any])
async def update_swarm_execution_mode(
    swarm_key: str,
    req: SwarmModeUpdateRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    updated = await RegistryService.update_swarm_mode(db, swarm_key, req, actor=admin)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Swarm '{swarm_key}' not found")
    return updated
