"""
DR-IO Master Investigative Orchestrator
=====================================
Coordinates Modules A through G cleanly:
  Case Intake -> Case Understanding -> Investigation Planning -> Registry Lookup
  -> Agent Selection -> Deterministic Policy Validation -> Task Distribution
  -> Parallel Execution -> Finding Collection -> Evidence Correlation
  -> Contradiction Detection -> Report Persistence -> Human Investigator Review
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from core.case_access import record_audit_event_safe
from domain.models.registry import InvestigationPlan, InvestigationTask
from domain.services.citizen_triage_projector import extract_swarm_keys_from_plan
from domain.services.registry_service import RegistryService
from raic.drio.agent_selection import (
    AgentSelectionEngine,
    PlanPolicyValidator,
    _build_in_memory_snapshot,
    resolve_authorized_permissions,
)
from raic.drio.case_understanding import CaseUnderstandingEngine
from raic.drio.correlation_engine import EvidenceCorrelationEngine
from raic.drio.planning_engine import InvestigationPlanningEngine
from raic.drio.schemas import (
    InvestigationObjective,
    InvestigationReportEnvelope,
    PolicyValidationResult,
    StructuredCaseContext,
)
from raic.drio.task_distributor import AgentEventCallback, TaskDistributionEngine
from shared.contracts.registry import AgentFindingContract

logger = logging.getLogger(__name__)


@dataclass
class DRIOExecutionResult:
    context: StructuredCaseContext
    objectives: List[InvestigationObjective]
    validation: PolicyValidationResult
    plan: InvestigationPlan
    tasks: List[InvestigationTask]
    contracts: List[AgentFindingContract]
    report: InvestigationReportEnvelope
    swarms_activated: List[str] = field(default_factory=list)


class DRIOOrchestrator:
    """Central Investigative Orchestrator coordinating specialist swarms and registries."""

    def __init__(
        self,
        *,
        understanding_engine: Optional[CaseUnderstandingEngine] = None,
        planning_engine: Optional[InvestigationPlanningEngine] = None,
        selection_engine: Optional[AgentSelectionEngine] = None,
        policy_validator: Optional[PlanPolicyValidator] = None,
        task_distributor: Optional[TaskDistributionEngine] = None,
        correlation_engine: Optional[EvidenceCorrelationEngine] = None,
    ) -> None:
        self.understanding = understanding_engine or CaseUnderstandingEngine()
        self.planner = planning_engine or InvestigationPlanningEngine()
        self.selector = selection_engine or AgentSelectionEngine()
        self.validator = policy_validator or PlanPolicyValidator()
        self.distributor = task_distributor or TaskDistributionEngine()
        self.correlator = correlation_engine or EvidenceCorrelationEngine()

    async def run_investigation(
        self,
        db: Optional[AsyncSession],
        *,
        case: Any,
        evidence_records: Sequence[Any] = (),
        file_path: Optional[str] = None,
        extra_metadata: Optional[Dict[str, Any]] = None,
        narrative_override: Optional[str] = None,
        actor: Optional[Any] = None,
        caller_permissions: Optional[Sequence[str]] = None,
        proposed_objectives: Optional[List[InvestigationObjective]] = None,
        max_cost_tier: str = "HIGH",
        execute_tasks: bool = True,
        registry_override: Any = None,
        on_agent_event: AgentEventCallback = None,
    ) -> DRIOExecutionResult:
        correlation_id = f"DRIO-{uuid.uuid4().hex[:12].upper()}"
        raw_case_id = getattr(case, "id", None) or uuid.uuid4()
        case_uuid = raw_case_id if isinstance(raw_case_id, uuid.UUID) else uuid.UUID(str(raw_case_id))

        # Module A: Case Understanding
        context = self.understanding.build_context(
            case=case,
            evidence_records=evidence_records,
            file_path=file_path,
            extra_metadata=extra_metadata,
            narrative_override=narrative_override,
        )

        # Module B: Investigation Planning
        objectives = self.planner.plan(context, proposed_objectives=proposed_objectives)

        # Resolve strictly enforced institutional permissions
        authorized_perms = resolve_authorized_permissions(
            actor,
            case,
            explicit_permissions=caller_permissions,
        )

        # Module C: Registry Lookup & Agent Selection
        proposed_tasks, unfulfilled = await self.selector.select_agents(
            db,
            context=context,
            objectives=objectives,
            caller_permissions=authorized_perms,
            max_cost_tier=max_cost_tier,
            actor=actor,
        )

        if db is not None:
            registered_agents = await RegistryService.list_agents(db)
            swarms = await RegistryService.list_swarms(db)
        else:
            registered_agents, swarms = _build_in_memory_snapshot()

        # Deterministic Policy Validation Gate
        validation = self.validator.validate_and_persist(
            case_id=str(case_uuid),
            fraud_category=context.fraud_category,
            context=context,
            objectives=objectives,
            proposed_tasks=proposed_tasks,
            authorized_permissions=authorized_perms,
            registered_agents=registered_agents,
            swarms=swarms,
        )
        if unfulfilled:
            validation.violations.extend(
                f"Objective '{u['objective_id']}' ({u['task_type']}): {u['reason']}"
                for u in unfulfilled
            )

        plan = await self.validator.persist_plan(
            db,
            case_uuid=case_uuid,
            correlation_id=correlation_id,
            context=context,
            objectives=objectives,
            validation=validation,
            actor=actor,
        )

        await record_audit_event_safe(
            db,
            actor=actor,
            action="DRIO_PLAN_VALIDATED",
            resource_type="INVESTIGATION_PLAN",
            resource_id=plan.id,
            metadata_json={
                "case_id": str(case_uuid),
                "fraud_category": context.fraud_category,
                "policy_status": validation.status,
                "approved_count": len(validation.approved_tasks),
                "rejected_count": len(validation.rejected_tasks),
            },
            commit=False,
        )

        # Module D & E: Task Distribution & Parallel Collection
        contracts: List[AgentFindingContract] = []
        tasks: List[InvestigationTask] = []
        orchestrator_failure: Optional[str] = None

        if execute_tasks and validation.approved and validation.approved_tasks:
            plan.status = "RUNNING"
            if db is not None:
                await db.commit()

            known_ev_ids: Set[uuid.UUID] = set()
            for ev_item in context.available_evidence:
                try:
                    known_ev_ids.add(uuid.UUID(str(ev_item.evidence_id)))
                except ValueError:
                    pass

            try:
                contracts, tasks = await self.distributor.execute_plan(
                    db,
                    case_uuid=case_uuid,
                    plan_uuid=plan.id,
                    correlation_id=correlation_id,
                    approved_tasks=validation.approved_tasks,
                    caller_permissions=authorized_perms,
                    actor=actor,
                    registry_override=registry_override,
                    valid_evidence_ids=known_ev_ids,
                    on_agent_event=on_agent_event,
                )
                plan.status = "COMPLETED"
            except Exception as exec_exc:
                logger.error("DR-IO orchestrator execution degraded/failed for plan %s: %s", plan.id, exec_exc)
                orchestrator_failure = str(exec_exc)
                if db is not None and isinstance(exec_exc, SQLAlchemyError):
                    try:
                        await db.rollback()
                        reloaded_plan = await db.get(InvestigationPlan, plan.id)
                        if reloaded_plan is not None:
                            plan = reloaded_plan
                    except Exception:
                        pass
                plan.status = "FAILED"
                await record_audit_event_safe(
                    db,
                    actor=actor,
                    action="DRIO_ORCHESTRATOR_EXECUTION_FAILED",
                    resource_type="INVESTIGATION_PLAN",
                    resource_id=plan.id,
                    metadata_json={"case_id": str(case_uuid), "error": orchestrator_failure[:300]},
                    commit=False,
                )

        # Module F & G: Correlation, Contradiction Detection & Report Generation
        report = await self.correlator.build_and_persist_report(
            db,
            plan_uuid=plan.id,
            case_uuid=case_uuid,
            correlation_id=correlation_id,
            context=context,
            objectives=objectives,
            contracts=contracts,
        )
        if orchestrator_failure:
            report.overall_decision = "DEGRADED_OR_INCOMPLETE"
            report.verification_recommended = True
            report.missing_information.append(f"Orchestrator task execution interrupted: {orchestrator_failure}")
            report.next_steps.insert(0, "Re-run investigation or assign manual investigator triage.")

        swarms_activated = extract_swarm_keys_from_plan(objectives, validation.approved_tasks)
        audit_meta: Dict[str, Any] = {
            "case_id": str(case_uuid),
            "plan_id": str(plan.id),
            "decision": report.overall_decision,
            "confidence": report.overall_confidence,
            "contradictions": len(report.contradictions),
            "swarms_activated": swarms_activated,
        }
        if extra_metadata:
            if extra_metadata.get("intake_channel"):
                audit_meta["intake_channel"] = str(extra_metadata["intake_channel"])[:64]
            if extra_metadata.get("submitted_by_user_id"):
                audit_meta["submitted_by_user_id"] = str(extra_metadata["submitted_by_user_id"])[:64]

        await record_audit_event_safe(
            db,
            actor=actor,
            action="DRIO_REPORT_GENERATED",
            resource_type="INVESTIGATION_REPORT",
            resource_id=report.report_id,
            metadata_json=audit_meta,
            commit=False,
        )

        if db is not None:
            await db.commit()

        return DRIOExecutionResult(
            context=context,
            objectives=objectives,
            validation=validation,
            plan=plan,
            tasks=tasks,
            contracts=contracts,
            report=report,
            swarms_activated=swarms_activated,
        )
