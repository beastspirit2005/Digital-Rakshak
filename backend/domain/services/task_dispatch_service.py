"""
Phase 2 Task Contract & Transactional Outbox + Redis Streams Dispatcher
=========================================================================
Guarantees:
1. No agent can self-grant permissions or inspect another case without auth.
2. Idempotent task creation (`idempotency_key` deduplication).
3. Every task DB insert atomically writes a `PlatformOutboxEvent` in the same transaction.
4. Worker/flusher relays outbox records to Redis Streams (`dr:tasks:stream`) with lease recovery.
5. Agent execution returns a schema-validated `AgentFindingContract` persisted as `AgentFinding`.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.case_access import record_audit_event_safe
from domain.models.evidence import Evidence
from domain.models.registry import (
    AgentDefinition,
    AgentExecution,
    AgentFinding,
    EvidenceReference,
    InvestigationTask,
    PlatformOutboxEvent,
    SwarmDefinition,
)
from domain.models.user import User
from raic.factory import RAICFactory
from shared.contexts.investigation import AgentContext, EvidenceContext, RuntimeContext
from shared.contracts.registry import AgentFindingContract, TaskAssignmentContract

logger = logging.getLogger(__name__)

STREAM_TASKS = "dr:tasks:stream"
MAX_OUTBOX_ATTEMPTS = 5


class TaskAuthorizationError(PermissionError):
    """Raised when caller permissions or swarm isolation block task execution."""


class TaskNotFoundError(ValueError):
    """Raised when target agent/swarm/task does not exist."""


class TaskDispatchService:
    """Transactional task creation, outbox-to-Redis relay, and validated agent execution."""

    @classmethod
    async def create_task(
        cls,
        db: AsyncSession,
        *,
        case_id: uuid.UUID,
        agent_key: str,
        task_type: str,
        idempotency_key: str,
        caller_permissions: List[str],
        input_payload: Dict[str, Any],
        swarm_key: Optional[str] = None,
        plan_id: Optional[uuid.UUID] = None,
        depends_on_task_ids: Optional[List[str]] = None,
        timeout_seconds: int = 30,
        actor: Optional[User] = None,
    ) -> InvestigationTask:
        """
        Validates agent health, swarm isolation, and required permissions, then
        persists `InvestigationTask` + `PlatformOutboxEvent` atomically.
        """
        existing_task = (
            await db.execute(
                select(InvestigationTask).where(InvestigationTask.idempotency_key == idempotency_key)
            )
        ).scalar_one_or_none()
        if existing_task is not None:
            return existing_task

        agent = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.agent_key == agent_key))
        ).scalar_one_or_none()
        if agent is None:
            raise TaskNotFoundError(f"Agent '{agent_key}' is not registered.")

        if agent.status == "ISOLATED" or not agent.availability:
            raise TaskAuthorizationError(
                f"Agent '{agent_key}' is currently unavailable or isolated ({agent.status})."
            )

        required_perms = set(agent.required_permissions or [])
        granted_perms = set(caller_permissions or [])
        missing = sorted(required_perms - granted_perms)
        if missing:
            raise TaskAuthorizationError(
                f"Caller lacks required permissions for '{agent_key}': {missing}"
            )

        swarm_id: Optional[uuid.UUID] = None
        if swarm_key:
            swarm = (
                await db.execute(select(SwarmDefinition).where(SwarmDefinition.swarm_key == swarm_key))
            ).scalar_one_or_none()
            if swarm is None:
                raise TaskNotFoundError(f"Swarm '{swarm_key}' is not registered.")
            if swarm.execution_mode == "ISOLATED":
                raise TaskAuthorizationError(f"Swarm '{swarm_key}' is ISOLATED and cannot accept tasks.")
            swarm_id = swarm.id

        task = InvestigationTask(
            id=uuid.uuid4(),
            plan_id=plan_id,
            case_id=case_id,
            swarm_id=swarm_id,
            agent_id=agent.id,
            agent_version=agent.current_version,
            task_type=task_type,
            idempotency_key=idempotency_key,
            depends_on_task_ids=depends_on_task_ids or [],
            required_permissions=list(required_perms),
            input_payload=input_payload,
            status="PENDING",
            attempt_count=0,
            timeout_seconds=timeout_seconds,
            is_idempotent=True,
        )
        db.add(task)
        await db.flush()

        contract = TaskAssignmentContract(
            task_id=str(task.id),
            plan_id=str(plan_id) if plan_id else None,
            case_id=str(case_id),
            swarm_key=swarm_key,
            agent_key=agent_key,
            agent_version=agent.current_version,
            task_type=task_type,
            idempotency_key=idempotency_key,
            required_permissions=list(required_perms),
            granted_permissions=list(granted_perms),
            input_payload=input_payload,
            timeout_seconds=timeout_seconds,
            is_idempotent=True,
        )

        outbox_ev = PlatformOutboxEvent(
            id=uuid.uuid4(),
            event_type="INVESTIGATION_TASK_QUEUED",
            aggregate_type="investigation_task",
            aggregate_id=task.id,
            correlation_id=str(plan_id or task.id),
            stream_name=STREAM_TASKS,
            payload=contract.model_dump(mode="json"),
            status="PENDING",
            attempt_count=0,
        )
        db.add(outbox_ev)

        await record_audit_event_safe(
            db,
            actor=actor,
            action="INVESTIGATION_TASK_CREATED",
            resource_type="investigation_task",
            resource_id=task.id,
            metadata_json={
                "agent_key": agent_key,
                "swarm_key": swarm_key,
                "case_id": str(case_id),
                "idempotency_key": idempotency_key,
            },
        )
        await db.commit()
        return task

    @classmethod
    async def flush_outbox_to_streams(
        cls,
        db: AsyncSession,
        *,
        limit: int = 20,
        worker_id: Optional[str] = None,
    ) -> Dict[str, int]:
        """Relays pending PlatformOutboxEvent rows to Redis Streams (`dr:tasks:stream`)."""
        from infrastructure.event_bus.redis_streams import event_bus

        wid = worker_id or f"TASK-OUTBOX-{uuid.uuid4().hex[:6].upper()}"
        now = datetime.now(timezone.utc)

        stmt = (
            select(PlatformOutboxEvent)
            .where(
                and_(
                    PlatformOutboxEvent.status.in_(["PENDING", "RETRY_SCHEDULED"]),
                    PlatformOutboxEvent.available_at <= now,
                )
            )
            .order_by(PlatformOutboxEvent.available_at.asc())
            .limit(limit)
        )
        try:
            events = (await db.execute(stmt.with_for_update(skip_locked=True))).scalars().all()
        except Exception:
            events = (await db.execute(stmt)).scalars().all()

        if not events:
            return {"claimed": 0, "published": 0, "retry_scheduled": 0, "dead_lettered": 0}

        for ev in events:
            ev.status = "PROCESSING"
            ev.locked_by = wid
            ev.lease_expires_at = now + timedelta(seconds=30)
        await db.commit()

        published = 0
        retry_scheduled = 0
        dead_lettered = 0

        try:
            redis_client = await event_bus._get_redis()
        except Exception as exc:
            logger.warning("Redis lookup failed during outbox flush: %s", exc)
            redis_client = None
        for ev in events:
            if redis_client is None:
                ev.attempt_count = (ev.attempt_count or 0) + 1
                ev.last_error = "Redis Streams unavailable"
                if ev.attempt_count >= MAX_OUTBOX_ATTEMPTS:
                    ev.status = "DEAD_LETTER"
                    dead_lettered += 1
                else:
                    ev.status = "RETRY_SCHEDULED"
                    ev.available_at = datetime.now(timezone.utc) + timedelta(seconds=10)
                    retry_scheduled += 1
                ev.locked_by = None
                ev.lease_expires_at = None
                continue

            try:
                await event_bus.publish(ev.stream_name, ev.payload)
                ev.status = "PUBLISHED"
                ev.processed_at = datetime.now(timezone.utc)
                ev.last_error = None
                ev.locked_by = None
                ev.lease_expires_at = None
                published += 1
            except Exception as exc:
                ev.attempt_count = (ev.attempt_count or 0) + 1
                ev.last_error = str(exc)
                if ev.attempt_count >= MAX_OUTBOX_ATTEMPTS:
                    ev.status = "DEAD_LETTER"
                    dead_lettered += 1
                else:
                    ev.status = "RETRY_SCHEDULED"
                    ev.available_at = datetime.now(timezone.utc) + timedelta(seconds=15)
                    retry_scheduled += 1
                ev.locked_by = None
                ev.lease_expires_at = None

        await db.commit()
        return {
            "claimed": len(events),
            "published": published,
            "retry_scheduled": retry_scheduled,
            "dead_lettered": dead_lettered,
        }

    @classmethod
    async def execute_task(
        cls,
        db: AsyncSession,
        task_id: uuid.UUID,
        *,
        worker_id: Optional[str] = None,
        registry_override: Any = None,
    ) -> AgentFindingContract:
        """
        Executes a registered `InvestigationTask` via consolidated `IAgent`,
        enforces schema-validated `AgentFindingContract`, and persists execution + finding.
        """
        task = (
            await db.execute(select(InvestigationTask).where(InvestigationTask.id == task_id))
        ).scalar_one_or_none()
        if task is None:
            raise TaskNotFoundError(f"Task '{task_id}' not found.")

        agent_def = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.id == task.agent_id))
        ).scalar_one_or_none()
        if agent_def is None:
            raise TaskNotFoundError(f"Agent ID '{task.agent_id}' not registered.")

        wid = worker_id or f"RAIC-WORKER-{uuid.uuid4().hex[:6].upper()}"
        started_at = datetime.now(timezone.utc)
        task.status = "RUNNING"
        task.dispatched_at = started_at
        task.attempt_count = (task.attempt_count or 0) + 1
        await db.flush()

        raic_registry = registry_override
        if raic_registry is None:
            raic_registry, _, _ = RAICFactory.build()

        ia_agent = raic_registry.get(agent_def.agent_key)

        payload = dict(task.input_payload or {})
        ev_ctx = EvidenceContext(
            evidence_id=str(payload.get("evidence_id") or f"case:{task.case_id}"),
            content_type=str(payload.get("content_type") or "text/plain"),
            raw_data=payload.get("raw_data") or payload.get("text"),
            metadata=dict(payload.get("metadata") or {}),
        )
        agent_ctx = AgentContext(
            investigation_id=str(task.case_id),
            correlation_id=str(task.plan_id or task.id),
            evidence_target=ev_ctx,
            runtime=RuntimeContext(timeout_seconds=task.timeout_seconds),
        )

        result = await ia_agent.execute(agent_ctx)
        return await TaskDispatchService.persist_task_result(
            db,
            task=task,
            agent_key=agent_def.agent_key,
            agent_id=agent_def.id,
            result=result,
            worker_id=wid,
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            commit=True,
        )

    @staticmethod
    async def persist_task_result(
        db: AsyncSession,
        *,
        task: InvestigationTask,
        agent_key: str,
        agent_id: uuid.UUID,
        result: Any,
        worker_id: Optional[str] = None,
        started_at: Optional[datetime] = None,
        completed_at: Optional[datetime] = None,
        valid_evidence_ids: Optional[Set[uuid.UUID]] = None,
        commit: bool = True,
    ) -> AgentFindingContract:
        """
        Shared durable outcome persistence for InvestigationTask executions.
        Used by both single-task TaskDispatchService workers and concurrent DR-IO stages.
        """
        wid = worker_id or f"RAIC-WORKER-{uuid.uuid4().hex[:6].upper()}"
        t_start = started_at or datetime.now(timezone.utc)
        t_end = completed_at or datetime.now(timezone.utc)
        failed = (getattr(result, "status", "FAILED") == "FAILED")

        exec_row = AgentExecution(
            id=uuid.uuid4(),
            task_id=task.id,
            agent_id=agent_id,
            agent_version=task.agent_version,
            worker_id=wid,
            status=getattr(result, "status", "FAILED"),
            execution_time_ms=int(getattr(result, "execution_time_ms", 0) or 0),
            error_message="; ".join(result.errors) if getattr(result, "errors", None) else None,
            started_at=t_start,
            completed_at=t_end,
        )
        db.add(exec_row)
        await db.flush()

        finding_class = (
            "VERIFIED_EVIDENCE"
            if agent_key == "evidence_agent" and getattr(result, "status", None) == "SUCCESS"
            else "ANALYTICAL_INFERENCE"
        )
        raw_links = getattr(result, "evidence_links", None)
        ev_refs = [str(e) for e in raw_links] if isinstance(raw_links, list) else []
        raw_meta = dict(getattr(result, "metadata", None) or {})
        raw_errors = list(getattr(result, "errors", None) or [])
        raw_findings = list(getattr(result, "findings", None) or [])

        contract = AgentFindingContract(
            task_id=str(task.id),
            agent_id=agent_key,
            agent_version=task.agent_version,
            finding_classification=finding_class,
            findings=raw_findings,
            evidence_references=ev_refs,
            confidence_score=max(0.0, min(1.0, float(getattr(result, "confidence", 0.0) or 0.0))),
            data_provenance={
                "source_task_type": task.task_type,
                "case_id": str(task.case_id),
                "worker_id": wid,
                "agent_metadata": raw_meta,
            },
            limitations=(
                ["Confidence score is analytical guidance, not standalone statutory proof."]
                if finding_class != "VERIFIED_EVIDENCE"
                else []
            ),
            execution_timestamp=t_end,
            errors=raw_errors,
            metadata=raw_meta,
        )

        finding_row = AgentFinding(
            id=uuid.uuid4(),
            task_id=task.id,
            execution_id=exec_row.id,
            case_id=task.case_id,
            agent_key=contract.agent_id,
            agent_version=contract.agent_version,
            finding_type=contract.finding_classification,
            findings=contract.findings,
            evidence_references=contract.evidence_references,
            confidence_score=contract.confidence_score,
            data_provenance=contract.data_provenance,
            limitations=contract.limitations,
            errors=contract.errors,
            executed_at=t_end,
        )
        db.add(finding_row)
        await db.flush()

        candidate_uuids: Set[uuid.UUID] = set()
        for ref_str in contract.evidence_references:
            try:
                parsed = uuid.UUID(str(ref_str))
            except ValueError:
                continue
            if parsed != task.case_id:
                candidate_uuids.add(parsed)

        verified_evidence_uuids: Set[uuid.UUID] = set()
        if candidate_uuids:
            if valid_evidence_ids is not None:
                verified_evidence_uuids = candidate_uuids & valid_evidence_ids
            elif isinstance(db, AsyncSession):
                ev_rows = (
                    await db.execute(select(Evidence.id).where(Evidence.id.in_(list(candidate_uuids))))
                ).scalars().all()
                verified_evidence_uuids = set(ev_rows)
            else:
                verified_evidence_uuids = set(candidate_uuids)

        for ref_str in contract.evidence_references:
            parsed_uuid: Optional[uuid.UUID] = None
            try:
                parsed_uuid = uuid.UUID(str(ref_str))
            except ValueError:
                pass
            ev_uuid = (
                parsed_uuid
                if (parsed_uuid is not None and parsed_uuid in verified_evidence_uuids)
                else None
            )
            ref_type = (
                "CASE_EVIDENCE"
                if ev_uuid is not None
                else (
                    "CASE_NARRATIVE"
                    if (parsed_uuid == task.case_id or str(ref_str) == f"case:{task.case_id}")
                    else "ANALYTICAL_REF"
                )
            )
            db.add(EvidenceReference(
                finding_id=finding_row.id,
                case_id=task.case_id,
                evidence_id=ev_uuid,
                reference_type=ref_type,
                external_ref=str(ref_str)[:255],
                verified_status="VERIFIED" if finding_class == "VERIFIED_EVIDENCE" else "UNVERIFIED",
            ))

        task.status = "FAILED" if failed else "SUCCEEDED"
        task.completed_at = t_end
        if commit:
            await db.commit()
        else:
            await db.flush()
        return contract
