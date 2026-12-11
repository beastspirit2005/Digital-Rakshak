"""
Module D & E — DR-IO Concurrent Task Distribution & Intelligence Collection
=========================================================================
Creates durable InvestigationTask + PlatformOutboxEvent rows via Phase 2
TaskDispatchService, dispatches DAG dependency layers concurrently using
asyncio.gather + Semaphore + asyncio.wait_for, retries only eligible
idempotent transient failures, and persists structured AgentFindingContract
records cleanly on the database session without AsyncSession concurrency races.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from domain.models.registry import InvestigationTask
from domain.services.task_dispatch_service import TaskDispatchService
from raic.drio.schemas import PlannedTaskSpec
from raic.factory import RAICFactory
from shared.contexts.investigation import AgentContext, EvidenceContext, RuntimeContext
from shared.contracts.registry import AgentFindingContract
from shared.results.agent_result import AgentResult

logger = logging.getLogger(__name__)

AgentEventCallback = Optional[Callable[[str, str, str, Optional[str], Optional[float]], Awaitable[None]]]


def _topological_layers(tasks: Sequence[PlannedTaskSpec]) -> List[List[PlannedTaskSpec]]:
    """Groups tasks into concurrent dependency levels."""
    remaining: Dict[str, PlannedTaskSpec] = {t.objective_id: t for t in tasks}
    completed: set[str] = set()
    layers: List[List[PlannedTaskSpec]] = []

    while remaining:
        ready = [
            t
            for t in remaining.values()
            if all(dep in completed or dep not in remaining for dep in t.depends_on_objectives)
        ]
        if not ready:
            # Defensive fallback (cycles are rejected earlier by PlanPolicyValidator)
            ready = list(remaining.values())

        layers.append(ready)
        for item in ready:
            completed.add(item.objective_id)
            remaining.pop(item.objective_id, None)

    return layers


class TaskDistributionEngine:
    """DAG-aware concurrent task distributor and collector for DR-IO."""

    def __init__(self, max_concurrency: int = 5, max_idempotent_retries: int = 1) -> None:
        self.max_concurrency = max(1, max_concurrency)
        self.max_idempotent_retries = max(0, max_idempotent_retries)

    @staticmethod
    def _build_agent_context(
        *,
        case_id: str,
        correlation_id: str,
        spec: PlannedTaskSpec,
    ) -> AgentContext:
        payload = dict(spec.input_payload or {})
        ev_ctx = EvidenceContext(
            evidence_id=str(payload.get("evidence_id") or f"case:{case_id}"),
            content_type=str(payload.get("content_type") or "text/plain"),
            raw_data=payload.get("raw_data") if "raw_data" in payload else payload.get("text"),
            metadata=dict(payload.get("metadata") or {}),
        )
        return AgentContext(
            investigation_id=str(case_id),
            correlation_id=str(correlation_id),
            evidence_target=ev_ctx,
            runtime=RuntimeContext(timeout_seconds=spec.timeout_seconds),
        )

    async def _run_agent_with_retry(
        self,
        *,
        ia_agent: Any,
        spec: PlannedTaskSpec,
        case_id: str,
        correlation_id: str,
        on_agent_event: AgentEventCallback = None,
    ) -> Tuple[PlannedTaskSpec, AgentResult, datetime, datetime]:
        started_at = datetime.now(timezone.utc)
        attempts_allowed = 1 + (self.max_idempotent_retries if spec.is_idempotent else 0)
        last_error = "Unknown execution failure"

        if on_agent_event is not None:
            try:
                await on_agent_event(case_id, spec.agent_key, "RUNNING", f"Executing {spec.task_type}", None)
            except Exception:
                pass

        for attempt in range(1, attempts_allowed + 1):
            ctx = self._build_agent_context(
                case_id=case_id,
                correlation_id=correlation_id,
                spec=spec,
            )
            try:
                result = await asyncio.wait_for(
                    ia_agent.execute(ctx),
                    timeout=float(spec.timeout_seconds),
                )
                if not isinstance(result, AgentResult):
                    result = AgentResult(
                        status="SUCCESS",
                        confidence=float(getattr(result, "confidence", 0.5) or 0.5),
                        execution_time_ms=int(getattr(result, "execution_time_ms", 0) or 0),
                        findings=list(getattr(result, "findings", None) or []),
                        evidence_links=list(getattr(result, "evidence_links", None) or []),
                        errors=list(getattr(result, "errors", None) or []),
                        metadata=dict(getattr(result, "metadata", None) or {}),
                    )
                if result.status == "FAILED" and attempt < attempts_allowed and spec.is_idempotent:
                    last_error = "; ".join(result.errors or ["Transient failure"])
                    continue

                completed_at = datetime.now(timezone.utc)
                if on_agent_event is not None:
                    try:
                        await on_agent_event(
                            case_id,
                            spec.agent_key,
                            result.status,
                            "; ".join(result.findings[:2]) if result.findings else None,
                            result.confidence,
                        )
                    except Exception:
                        pass
                return spec, result, started_at, completed_at
            except asyncio.TimeoutError:
                last_error = f"Agent '{spec.agent_key}' timed out after {spec.timeout_seconds}s (attempt {attempt}/{attempts_allowed})."
                logger.warning(last_error)
            except Exception as exc:
                last_error = f"Agent '{spec.agent_key}' execution error: {exc}"
                logger.warning("%s (attempt %d/%d)", last_error, attempt, attempts_allowed)
                if not spec.is_idempotent:
                    break

        completed_at = datetime.now(timezone.utc)
        failed_result = AgentResult(
            status="FAILED",
            confidence=0.0,
            execution_time_ms=int((completed_at - started_at).total_seconds() * 1000),
            errors=[last_error],
            metadata={"agent_key": spec.agent_key, "task_type": spec.task_type},
        )
        if on_agent_event is not None:
            try:
                await on_agent_event(case_id, spec.agent_key, "FAILED", last_error, 0.0)
            except Exception:
                pass
        return spec, failed_result, started_at, completed_at

    async def execute_plan(
        self,
        db: Optional[AsyncSession],
        *,
        case_uuid: uuid.UUID,
        plan_uuid: uuid.UUID,
        correlation_id: str,
        approved_tasks: Sequence[PlannedTaskSpec],
        caller_permissions: Sequence[str],
        actor: Optional[Any] = None,
        registry_override: Any = None,
        valid_evidence_ids: Optional[Set[uuid.UUID]] = None,
        on_agent_event: AgentEventCallback = None,
    ) -> Tuple[List[AgentFindingContract], List[InvestigationTask]]:
        """
        Creates InvestigationTasks via Outbox, flushes stream events, runs DAG layers
        concurrently, and persists all AgentExecution/AgentFinding contracts.
        """
        if not approved_tasks:
            return [], []

        raic_registry = registry_override
        if raic_registry is None:
            raic_registry, _, _ = RAICFactory.build()

        task_by_obj: Dict[str, InvestigationTask] = {}
        ordered_tasks: List[InvestigationTask] = []
        layers = _topological_layers(approved_tasks)
        sem = asyncio.Semaphore(self.max_concurrency)

        # Phase A: Create durable InvestigationTask + Outbox events sequentially
        if db is not None:
            for layer in layers:
                for spec in layer:
                    dep_task_ids = [
                        str(task_by_obj[dep].id)
                        for dep in spec.depends_on_objectives
                        if dep in task_by_obj
                    ]
                    idem_key = f"{plan_uuid}:{spec.objective_id}:{spec.agent_key}"[:128]
                    task_row = await TaskDispatchService.create_task(
                        db,
                        case_id=case_uuid,
                        agent_key=spec.agent_key,
                        task_type=spec.task_type,
                        idempotency_key=idem_key,
                        caller_permissions=list(caller_permissions),
                        input_payload=spec.input_payload,
                        swarm_key=spec.swarm_key,
                        plan_id=plan_uuid,
                        depends_on_task_ids=dep_task_ids,
                        timeout_seconds=spec.timeout_seconds,
                        actor=actor,
                    )
                    task_by_obj[spec.objective_id] = task_row
                    ordered_tasks.append(task_row)

            await TaskDispatchService.flush_outbox_to_streams(db, limit=max(20, len(ordered_tasks)))

        # Phase B: Execute independent tasks in each DAG layer concurrently
        contracts: List[AgentFindingContract] = []
        worker_id = f"DRIO-EXEC-{uuid.uuid4().hex[:6].upper()}"

        async def _guarded_exec(spec_item: PlannedTaskSpec) -> Tuple[PlannedTaskSpec, AgentResult, datetime, datetime]:
            async with sem:
                ia_agent = raic_registry.get(spec_item.agent_key)
                if ia_agent is None:
                    now = datetime.now(timezone.utc)
                    return (
                        spec_item,
                        AgentResult(
                            status="FAILED",
                            confidence=0.0,
                            execution_time_ms=0,
                            errors=[f"No runtime IAgent implementation registered for '{spec_item.agent_key}'."],
                        ),
                        now,
                        now,
                    )
                return await self._run_agent_with_retry(
                    ia_agent=ia_agent,
                    spec=spec_item,
                    case_id=str(case_uuid),
                    correlation_id=correlation_id,
                    on_agent_event=on_agent_event,
                )

        for layer in layers:
            # Skip downstream task only if an explicit dependency FAILED outright? We still run
            # independent/analytical branches, and record dependency outcomes cleanly.
            layer_results = await asyncio.gather(*(_guarded_exec(s) for s in layer))

            for spec_item, agent_res, started_at, completed_at in layer_results:
                if db is not None and spec_item.objective_id in task_by_obj:
                    task_row = task_by_obj[spec_item.objective_id]
                    task_row.dispatched_at = started_at
                    task_row.attempt_count = (task_row.attempt_count or 0) + 1
                    contract = await TaskDispatchService.persist_task_result(
                        db,
                        task=task_row,
                        agent_key=spec_item.agent_key,
                        agent_id=task_row.agent_id,
                        result=agent_res,
                        worker_id=worker_id,
                        started_at=started_at,
                        completed_at=completed_at,
                        valid_evidence_ids=valid_evidence_ids,
                        commit=False,
                    )
                    contracts.append(contract)
                else:
                    finding_class = (
                        "VERIFIED_EVIDENCE"
                        if spec_item.agent_key == "evidence_agent" and agent_res.status == "SUCCESS"
                        else "ANALYTICAL_INFERENCE"
                    )
                    contracts.append(
                        AgentFindingContract(
                            task_id=str(uuid.uuid4()),
                            agent_id=spec_item.agent_key,
                            agent_version=spec_item.agent_version,
                            finding_classification=finding_class,
                            findings=list(agent_res.findings or []),
                            evidence_references=[str(e) for e in (agent_res.evidence_links or [])]
                            if isinstance(agent_res.evidence_links, list)
                            else [],
                            confidence_score=max(0.0, min(1.0, float(agent_res.confidence or 0.0))),
                            data_provenance={
                                "source_task_type": spec_item.task_type,
                                "case_id": str(case_uuid),
                                "worker_id": worker_id,
                                "agent_metadata": dict(agent_res.metadata or {}),
                            },
                            limitations=(
                                ["Confidence score is analytical guidance, not standalone proof."]
                                if finding_class != "VERIFIED_EVIDENCE"
                                else []
                            ),
                            execution_timestamp=completed_at,
                            errors=list(agent_res.errors or []),
                            metadata=dict(agent_res.metadata or {}),
                        )
                    )

        if db is not None:
            await db.flush()

        return contracts, ordered_tasks
