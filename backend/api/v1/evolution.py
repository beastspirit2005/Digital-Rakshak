"""
Phase 10 Agent Evolution Framework API Routes
=============================================
Endpoints under `/v1/agents`:
  GET  /v1/agents/evolution/datasets
  GET  /v1/agents/{agent_key}/evolution
  POST /v1/agents/{agent_key}/generations
  POST /v1/agents/{agent_key}/generations/{version}/evaluate
  POST /v1/agents/{agent_key}/generations/{version}/shadow
  POST /v1/agents/{agent_key}/generations/{version}/canary
  POST /v1/agents/{agent_key}/generations/{version}/promote
  POST /v1/agents/{agent_key}/rollback
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_admin, require_official_role
from domain.models.user import User
from infrastructure.db.session import get_db
from raic.evolution.datasets import list_canonical_datasets
from raic.evolution.service import (
    EvolutionGovernanceError,
    EvolutionNotFoundError,
    agent_evolution_service,
)

evolution_router = APIRouter(tags=["Agent Evolution Framework"])


class GenerationManifestRequest(BaseModel):
    version: str = Field(..., min_length=1, max_length=32)
    generation_number: int = Field(default=2, ge=1, le=100)
    model_version: str = Field(default="2.0", max_length=64)
    runtime_class: Optional[str] = Field(default=None, max_length=150)
    changelog: str = Field(default="", max_length=1000)
    compatibility_constraints: Dict[str, Any] = Field(default_factory=dict)
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Dict[str, Any] = Field(default_factory=dict)
    resource_budget_mb: float = Field(default=128.0, gt=0.0, le=2048.0)


class EvaluationRunRequest(BaseModel):
    baseline_version: Optional[str] = Field(default=None, max_length=32)
    dataset_key: Optional[str] = Field(default=None, max_length=120)
    custom_cases: Optional[List[Dict[str, Any]]] = None


class ShadowExecutionRequest(BaseModel):
    traffic_percent: int = Field(default=100, ge=1, le=100)
    sample_cases: Optional[List[Dict[str, Any]]] = None


class CanaryConfigRequest(BaseModel):
    traffic_percent: int = Field(default=10, ge=1, le=25)
    tenant_allowlist: List[str] = Field(default_factory=list)


class PromotionRequest(BaseModel):
    guardian_approved: bool = False
    notes: Optional[str] = Field(default=None, max_length=1000)


class EvolutionRollbackRequest(BaseModel):
    target_version: Optional[str] = Field(default=None, max_length=32)
    reason: str = Field(..., min_length=5, max_length=500)


@evolution_router.get("/evolution/datasets", response_model=Dict[str, Any])
async def get_evaluation_datasets(_: User = Depends(require_official_role)):
    datasets = list_canonical_datasets()
    return {"total": len(datasets), "datasets": datasets}


@evolution_router.get("/{agent_key}/evolution", response_model=Dict[str, Any])
async def get_agent_evolution_report(
    agent_key: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_official_role),
):
    try:
        return await agent_evolution_service.get_evolution_report(db, agent_key)
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@evolution_router.post(
    "/{agent_key}/generations",
    response_model=Dict[str, Any],
    status_code=status.HTTP_201_CREATED,
)
async def register_candidate_generation(
    agent_key: str,
    req: GenerationManifestRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        return await agent_evolution_service.register_candidate_generation(
            db,
            agent_key=agent_key,
            manifest=req.model_dump(),
            actor=admin,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@evolution_router.post("/{agent_key}/generations/{version}/evaluate", response_model=Dict[str, Any])
async def evaluate_candidate_generation(
    agent_key: str,
    version: str,
    req: EvaluationRunRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        return await agent_evolution_service.evaluate_generation(
            db,
            agent_key=agent_key,
            candidate_version=version,
            baseline_version=req.baseline_version,
            dataset_key=req.dataset_key,
            custom_cases=req.custom_cases,
            actor=admin,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@evolution_router.post("/{agent_key}/generations/{version}/shadow", response_model=Dict[str, Any])
async def run_candidate_shadow_stage(
    agent_key: str,
    version: str,
    req: ShadowExecutionRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        return await agent_evolution_service.run_shadow_execution(
            db,
            agent_key=agent_key,
            candidate_version=version,
            traffic_percent=req.traffic_percent,
            cases=req.sample_cases,
            actor=admin,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except EvolutionGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))


@evolution_router.post("/{agent_key}/generations/{version}/canary", response_model=Dict[str, Any])
async def configure_candidate_canary(
    agent_key: str,
    version: str,
    req: CanaryConfigRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        return await agent_evolution_service.configure_canary_rollout(
            db,
            agent_key=agent_key,
            candidate_version=version,
            traffic_percent=req.traffic_percent,
            tenant_allowlist=req.tenant_allowlist,
            actor=admin,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except EvolutionGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@evolution_router.post("/{agent_key}/generations/{version}/promote", response_model=Dict[str, Any])
async def promote_candidate_generation(
    agent_key: str,
    version: str,
    req: PromotionRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        return await agent_evolution_service.approve_and_promote_generation(
            db,
            agent_key=agent_key,
            candidate_version=version,
            guardian_approved=req.guardian_approved,
            notes=req.notes,
            actor=admin,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except EvolutionGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))


@evolution_router.post("/{agent_key}/rollback", response_model=Dict[str, Any])
async def rollback_agent_generation(
    agent_key: str,
    req: EvolutionRollbackRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        return await agent_evolution_service.rollback_generation(
            db,
            agent_key=agent_key,
            target_version=req.target_version,
            reason=req.reason,
            actor=admin,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except EvolutionGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
