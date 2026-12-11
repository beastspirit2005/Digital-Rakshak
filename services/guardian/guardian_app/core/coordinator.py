"""
Standalone Guardian Supervisory Coordinator
===========================================
Implements the hardened O-U-C-A-V-I resilience loop against Guardian's
dedicated database and HTTP telemetry probes.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from guardian_app.config import guardian_settings
from guardian_app.core.dependency_graph import DependencyGraph
from guardian_app.core.engine_base import GuardianEngineBase
from guardian_app.core.event_bus import GuardianEventBus
from guardian_app.core.incident_correlator import CorrelatedIncidentCandidate, IncidentCorrelator
from guardian_app.core.policy import FORBIDDEN_ACTIONS, PolicyAuthority
from guardian_app.core.tokens import approval_token_authority
from guardian_app.db.models.engine import EngineHealthStatus, EngineStatus, GuardianEngine
from guardian_app.db.models.incident import (
    GENESIS_HASH,
    GuardianIncident,
    GuardianIncidentEvent,
    IncidentEventType,
    IncidentSeverity,
    IncidentStatus,
)
from guardian_app.db.models.metrics import GuardianMetric
from guardian_app.db.models.notification import (
    GuardianNotification,
    NotificationChannel,
    NotificationPriority,
    NotificationStatus,
)
from guardian_app.db.models.recovery import (
    ExecutionStatus,
    GuardianExecutionRecord,
    GuardianRecoveryPlan,
    GuardianVerificationRecord,
    PlanStatus,
    RiskLevel,
)
from guardian_app.schemas.events import (
    GuardianEventEnvelope,
    ManualIncidentRequest,
    PlatformPulseSnapshot,
    SubsystemStatus,
)

logger = logging.getLogger(__name__)


class GuardianCoordinator:
    def __init__(
        self,
        policy_authority: Optional[PolicyAuthority] = None,
        event_bus: Optional[GuardianEventBus] = None,
        dependency_graph: Optional[DependencyGraph] = None,
        correlator: Optional[IncidentCorrelator] = None,
    ) -> None:
        self._policy = policy_authority or PolicyAuthority()
        self._bus = event_bus or GuardianEventBus()
        self._dep_graph = dependency_graph or DependencyGraph()
        self._correlator = correlator or IncidentCorrelator()
        self._engines: Dict[str, GuardianEngineBase] = {}
        self._logger = logging.getLogger("guardian_app.core.coordinator")

    def register_engine(self, engine: GuardianEngineBase) -> None:
        if not isinstance(engine, GuardianEngineBase):
            raise TypeError(f"Engine must inherit GuardianEngineBase, got {type(engine)}")
        self._engines[engine.ENGINE_NAME] = engine

    def get_engine(self, name: str) -> Optional[GuardianEngineBase]:
        return self._engines.get(name)

    def list_engines(self) -> List[GuardianEngineBase]:
        return list(self._engines.values())

    async def run_observation_cycle(self, db: AsyncSession) -> PlatformPulseSnapshot:
        correlation_id = str(uuid.uuid4())
        collected_signals: List[SubsystemStatus] = []

        for name, engine in self._engines.items():
            try:
                await self._sync_engine_heartbeat(db, engine)
                raw_telemetry = await engine.inspect()
                health_report = await engine.report_health()
                status_val = health_report.get("status", "HEALTHY")

                sub_status = SubsystemStatus(
                    subsystem=name,
                    status=status_val,
                    latency_ms=health_report.get("latency_ms"),
                    error_message=raw_telemetry.get("error_message") or health_report.get("error"),
                    metrics=raw_telemetry.get("metrics", {}),
                    checked_at=datetime.now(timezone.utc).isoformat(),
                )
                collected_signals.append(sub_status)

                for m_key, m_val in sub_status.metrics.items():
                    if isinstance(m_val, (int, float)):
                        db.add(GuardianMetric(
                            subsystem=name,
                            metric_name=m_key,
                            metric_value=float(m_val),
                            labels={"correlation_id": correlation_id},
                        ))
            except Exception as exc:
                self._logger.error("Error inspecting engine %s: %s", name, exc, exc_info=True)
                collected_signals.append(
                    SubsystemStatus(
                        subsystem=name,
                        status="DEGRADED",
                        error_message=str(exc),
                        checked_at=datetime.now(timezone.utc).isoformat(),
                    )
                )

        await db.commit()

        stmt = select(GuardianIncident).where(
            GuardianIncident.status.notin_([
                IncidentStatus.RESOLVED.value,
                IncidentStatus.CLOSED.value,
                IncidentStatus.FALSE_POSITIVE.value,
            ])
        )
        active_incidents = list((await db.execute(stmt)).scalars().all())
        candidates = self._correlator.correlate(collected_signals, active_incidents)

        for candidate in candidates:
            if candidate.existing_incident_id:
                await self._append_incident_event(
                    db=db,
                    incident_id=candidate.existing_incident_id,
                    event_type=IncidentEventType.SIGNAL.value,
                    engine_name=candidate.source_engine,
                    actor=candidate.source_engine,
                    payload={"telemetry": candidate.initial_telemetry, "corr_id": correlation_id},
                )
            else:
                new_inc = await self._create_incident_from_candidate(db, candidate)
                active_incidents.append(new_inc)

        for incident in active_incidents:
            if incident.status in {IncidentStatus.DETECTED.value, IncidentStatus.TRIAGING.value}:
                await self._coordinate_incident_response(db, incident)

        plan_stmt = select(GuardianRecoveryPlan).where(
            GuardianRecoveryPlan.status.in_([PlanStatus.APPROVED.value, PlanStatus.PROPOSED.value])
        )
        for plan in (await db.execute(plan_stmt)).scalars().all():
            await self._evaluate_and_execute_plan(db, plan)

        # Phase 6: Synchronize swarm supervision state safely (fail-soft if platform telemetry unavailable)
        try:
            from guardian_app.clients.platform_client import platform_client
            from guardian_app.core.swarm_supervisor import get_swarm_supervisor

            swarm_tel = await platform_client.fetch_swarm_telemetry()
            await get_swarm_supervisor().reconcile_swarm_telemetry(db, swarm_tel)
        except Exception as exc:
            self._logger.debug("Swarm supervision sync deferred: %s", exc)

        return await self.get_platform_pulse(db, collected_signals)

    async def _create_incident_from_candidate(
        self, db: AsyncSession, candidate: CorrelatedIncidentCandidate
    ) -> GuardianIncident:
        inc_num = await self._get_next_incident_number(db)
        incident = GuardianIncident(
            incident_number=inc_num,
            title=candidate.title,
            description=candidate.root_cause_hypothesis,
            severity=candidate.severity,
            status=IncidentStatus.DETECTED.value,
            source_engine=candidate.source_engine,
            affected_subsystems=candidate.affected_subsystems,
            affected_workflows=candidate.affected_workflows,
            root_cause_hypothesis=candidate.root_cause_hypothesis,
            confidence_score=candidate.confidence_score,
            initial_telemetry=candidate.initial_telemetry,
        )
        db.add(incident)
        await db.flush()

        now_utc = datetime.now(timezone.utc)
        payload = {
            "title": candidate.title,
            "severity": candidate.severity,
            "affected_subsystems": candidate.affected_subsystems,
            "root_cause": candidate.root_cause_hypothesis,
        }
        event_hash = GuardianIncidentEvent.compute_hash(
            previous_hash=GENESIS_HASH,
            event_type=IncidentEventType.INCIDENT_OPEN.value,
            engine_name=candidate.source_engine,
            actor="GuardianCore",
            timestamp_iso=now_utc.isoformat(),
            payload=payload,
        )
        db.add(GuardianIncidentEvent(
            incident_id=incident.id,
            event_type=IncidentEventType.INCIDENT_OPEN.value,
            engine_name=candidate.source_engine,
            actor="GuardianCore",
            payload=payload,
            previous_hash=GENESIS_HASH,
            event_hash=event_hash,
            created_at=now_utc,
        ))
        await db.commit()
        await self._bus.publish(GuardianEventEnvelope(
            correlation_id=str(incident.id),
            incident_id=str(incident.id),
            engine_name=candidate.source_engine,
            event_type=IncidentEventType.INCIDENT_OPEN.value,
            severity=candidate.severity,
            payload=payload,
        ))
        return incident

    async def _coordinate_incident_response(self, db: AsyncSession, incident: GuardianIncident) -> None:
        incident.status = IncidentStatus.TRIAGING.value
        await db.flush()

        source_engine = self.get_engine(incident.source_engine or "")
        engines = [source_engine] if source_engine else list(self._engines.values())

        for engine in engines:
            try:
                diagnosis = await engine.diagnose(incident.initial_telemetry)
                if not diagnosis:
                    continue
                await self._append_incident_event(
                    db=db,
                    incident_id=str(incident.id),
                    event_type=IncidentEventType.DIAGNOSIS.value,
                    engine_name=engine.ENGINE_NAME,
                    actor=engine.ENGINE_NAME,
                    payload=diagnosis,
                )
                for prop in await engine.propose_actions(diagnosis):
                    action_type = prop.get("action_type", "UNKNOWN")
                    params = prop.get("parameters", {})
                    risk = prop.get("risk_level", RiskLevel.MEDIUM.value)
                    desc = prop.get("description", "")
                    autonomy = await self._get_engine_autonomy(db, engine.ENGINE_NAME)

                    decision = self._policy.evaluate_proposal(
                        engine_name=engine.ENGINE_NAME,
                        action_type=action_type,
                        risk_level=risk,
                        autonomy_level=autonomy,
                        affected_subsystems=incident.affected_subsystems or [],
                    )

                    if not decision.permitted and not decision.requires_approval:
                        await self._append_incident_event(
                            db=db,
                            incident_id=str(incident.id),
                            event_type=IncidentEventType.PROPOSAL.value,
                            engine_name=engine.ENGINE_NAME,
                            actor=engine.ENGINE_NAME,
                            payload={
                                "action_type": action_type,
                                "blocked_by_policy": True,
                                "policy_reason": decision.reason,
                                "block_reason": decision.block_reason,
                            },
                        )
                        continue

                    requires_human = bool(decision.requires_approval or not decision.permitted)
                    plan = GuardianRecoveryPlan(
                        incident_id=incident.id,
                        proposed_by_engine=engine.ENGINE_NAME,
                        action_type=action_type,
                        action_parameters=params,
                        action_description=desc,
                        risk_level=decision.risk_level,
                        requires_approval=requires_human,
                        status=PlanStatus.PENDING_APPROVAL.value if requires_human else PlanStatus.PROPOSED.value,
                        blast_radius_assessment={
                            "calculated_radius": self._dep_graph.calculate_blast_radius(incident.source_engine or ""),
                            "decision_reason": decision.reason,
                        },
                    )
                    db.add(plan)
                    await db.flush()
                    await self._append_incident_event(
                        db=db,
                        incident_id=str(incident.id),
                        event_type=IncidentEventType.PROPOSAL.value,
                        engine_name=engine.ENGINE_NAME,
                        actor=engine.ENGINE_NAME,
                        payload={
                            "plan_id": str(plan.id),
                            "action_type": action_type,
                            "requires_approval": plan.requires_approval,
                            "policy_reason": decision.reason,
                        },
                    )
            except Exception as exc:
                self._logger.error("Error coordinating response with %s: %s", engine.ENGINE_NAME, exc)
        await db.commit()

    async def _evaluate_and_execute_plan(self, db: AsyncSession, plan: GuardianRecoveryPlan) -> None:
        if not getattr(guardian_settings, "GUARDIAN_CERTIFIED", False):
            return
        if plan.action_type in FORBIDDEN_ACTIONS:
            plan.status = PlanStatus.REJECTED.value
            plan.rejection_reason = f"Categorically forbidden action: {plan.action_type}"
            await db.commit()
            return

        autonomy = await self._get_engine_autonomy(db, plan.proposed_by_engine)
        decision = self._policy.evaluate_proposal(
            engine_name=plan.proposed_by_engine,
            action_type=plan.action_type,
            risk_level=plan.risk_level,
            autonomy_level=autonomy,
        )
        if not decision.permitted and plan.status != PlanStatus.APPROVED.value:
            return
        if (plan.requires_approval or decision.requires_approval) and plan.status != PlanStatus.APPROVED.value:
            return

        engine = self.get_engine(plan.proposed_by_engine)
        if not engine:
            return

        incident = (await db.execute(select(GuardianIncident).where(GuardianIncident.id == plan.incident_id))).scalar_one_or_none()
        if not incident:
            return

        prior_attempts = int((await db.execute(
            select(func.count(GuardianExecutionRecord.id)).where(GuardianExecutionRecord.plan_id == plan.id)
        )).scalar() or 0)
        if prior_attempts >= (plan.max_retries or guardian_settings.GUARDIAN_MAX_AUTO_RETRIES):
            plan.status = PlanStatus.FAILED.value
            await db.commit()
            await self._escalate_incident(db, incident, f"Max retries exceeded for plan {plan.id}")
            return

        target_sub = ((plan.action_parameters or {}).get("target_subsystem") or ((incident.affected_subsystems or ["unknown"])[0]))
        self._policy.record_attempt(plan.proposed_by_engine, plan.action_type, str(target_sub))

        plan.status = PlanStatus.EXECUTING.value
        incident.status = IncidentStatus.RECOVERING.value
        exec_record = GuardianExecutionRecord(
            plan_id=plan.id,
            incident_id=incident.id,
            engine_name=plan.proposed_by_engine,
            action_type=plan.action_type,
            parameters=plan.action_parameters,
            status=ExecutionStatus.EXECUTING.value,
            attempt_number=prior_attempts + 1,
            started_at=datetime.now(timezone.utc),
        )
        db.add(exec_record)
        await db.flush()

        start_time = datetime.now(timezone.utc)
        action_result: Dict[str, Any] = {}
        error_msg: Optional[str] = None
        execution_success = False
        try:
            tok = approval_token_authority.issue(
                plan_id=str(plan.id),
                engine_name=engine.ENGINE_NAME,
                action_type=plan.action_type,
                parameters=plan.action_parameters or {},
            )
            action_result = await engine.execute(
                {"action_type": plan.action_type, "parameters": plan.action_parameters or {}},
                tok,
            )
            if isinstance(action_result, dict):
                action_result.setdefault("action_type", plan.action_type)
                action_result.setdefault("parameters", plan.action_parameters or {})
            execution_success = bool(action_result.get("success", True))
            if not execution_success:
                error_msg = action_result.get("error", "Execution returned success=False")
        except Exception as exc:
            error_msg = str(exc)

        end_time = datetime.now(timezone.utc)
        exec_record.completed_at = end_time
        exec_record.duration_ms = int((end_time - start_time).total_seconds() * 1000)
        exec_record.result = action_result
        exec_record.status = ExecutionStatus.SUCCEEDED.value if execution_success else ExecutionStatus.FAILED.value
        exec_record.error_message = error_msg

        await self._append_incident_event(
            db=db,
            incident_id=str(incident.id),
            event_type=IncidentEventType.ACTION.value,
            engine_name=plan.proposed_by_engine,
            actor=plan.proposed_by_engine,
            payload={"plan_id": str(plan.id), "execution_id": str(exec_record.id), "status": exec_record.status, "error": error_msg},
        )
        if not execution_success:
            plan.status = PlanStatus.FAILED.value
            await db.commit()
            return

        plan.status = PlanStatus.COMPLETED.value
        await db.commit()
        await self._verify_recovery(db, incident, plan, exec_record, action_result)

    async def _verify_recovery(
        self,
        db: AsyncSession,
        incident: GuardianIncident,
        plan: GuardianRecoveryPlan,
        exec_record: GuardianExecutionRecord,
        action_result: Optional[Dict[str, Any]] = None,
    ) -> None:
        incident.status = IncidentStatus.VERIFYING.value
        await db.flush()
        engine = self.get_engine(plan.proposed_by_engine)
        verify_result: Dict[str, Any] = {}
        passed = False
        reason = None
        if engine:
            try:
                v_in = dict(action_result or {})
                v_in.setdefault("action_type", plan.action_type)
                v_in.setdefault("parameters", plan.action_parameters or {})
                verify_result = await engine.verify(v_in)
                passed = bool(verify_result.get("passed", False))
                reason = verify_result.get("reason") or verify_result.get("failure_reason")
            except Exception as exc:
                reason = f"Verification exception: {exc}"
        else:
            reason = "Originating engine not found"

        target_sub = (incident.affected_subsystems or ["unknown"])[0]
        db.add(GuardianVerificationRecord(
            execution_id=exec_record.id,
            incident_id=incident.id,
            verification_type="INDEPENDENT_PROBE",
            engine_name=plan.proposed_by_engine,
            target_subsystem=target_sub,
            expected_state={"status": "HEALTHY"},
            actual_state=verify_result,
            passed=passed,
            confidence_score=0.95 if passed else 0.0,
            failure_reason=reason,
        ))
        await db.flush()

        await self._append_incident_event(
            db=db,
            incident_id=str(incident.id),
            event_type=IncidentEventType.VERIFY_PASS.value if passed else IncidentEventType.VERIFY_FAIL.value,
            engine_name=plan.proposed_by_engine,
            actor=plan.proposed_by_engine,
            payload={"passed": passed, "reason": reason},
        )
        if passed:
            incident.status = IncidentStatus.RESOLVED.value
            incident.resolved_at = datetime.now(timezone.utc)
            await self._append_incident_event(
                db=db,
                incident_id=str(incident.id),
                event_type=IncidentEventType.RESOLVED.value,
                engine_name="GuardianCore",
                actor="GuardianCore",
                payload={"resolution_plan_id": str(plan.id)},
            )
        else:
            await self._escalate_incident(db, incident, f"Recovery verification failed: {reason}")
        await db.commit()

    async def _escalate_incident(self, db: AsyncSession, incident: GuardianIncident, reason: str) -> None:
        incident.status = IncidentStatus.ESCALATED.value
        incident.escalated_at = datetime.now(timezone.utc)
        await self._append_incident_event(
            db=db,
            incident_id=str(incident.id),
            event_type=IncidentEventType.ESCALATION.value,
            engine_name="GuardianCore",
            actor="GuardianCore",
            payload={"escalation_reason": reason},
        )
        db.add(GuardianNotification(
            incident_id=incident.id,
            channel=NotificationChannel.UI.value,
            priority=NotificationPriority.CRITICAL.value if incident.severity in {"P0", "P1"} else NotificationPriority.HIGH.value,
            recipient=guardian_settings.GUARDIAN_ADMIN_ALERT_EMAIL or "admin@digitalrakshak.in",
            subject=f"[{incident.severity}] ESCALATION: {incident.title}",
            message=f"Incident #{incident.incident_number} has been escalated: {reason}",
            status=NotificationStatus.SENT.value,
            sent_at=datetime.now(timezone.utc),
        ))
        await db.commit()

    async def _append_incident_event(
        self,
        db: AsyncSession,
        incident_id: str,
        event_type: str,
        engine_name: str,
        actor: str,
        payload: dict,
    ) -> GuardianIncidentEvent:
        inc_uuid = uuid.UUID(incident_id)
        try:
            await db.execute(select(GuardianIncident.id).where(GuardianIncident.id == inc_uuid).with_for_update())
        except Exception:
            pass
        last_ev = (await db.execute(
            select(GuardianIncidentEvent)
            .where(GuardianIncidentEvent.incident_id == inc_uuid)
            .order_by(GuardianIncidentEvent.created_at.desc())
            .limit(1)
        )).scalar_one_or_none()
        prev_hash = last_ev.event_hash if last_ev else GENESIS_HASH
        now_utc = datetime.now(timezone.utc)
        ev_hash = GuardianIncidentEvent.compute_hash(
            previous_hash=prev_hash,
            event_type=event_type,
            engine_name=engine_name,
            actor=actor,
            timestamp_iso=now_utc.isoformat(),
            payload=payload,
        )
        ev = GuardianIncidentEvent(
            incident_id=inc_uuid,
            event_type=event_type,
            engine_name=engine_name,
            actor=actor,
            payload=payload,
            previous_hash=prev_hash,
            event_hash=ev_hash,
            created_at=now_utc,
        )
        db.add(ev)
        await db.commit()
        await self._bus.publish(GuardianEventEnvelope(
            correlation_id=incident_id,
            incident_id=incident_id,
            engine_name=engine_name,
            event_type=event_type,
            severity="P2",
            payload=payload,
        ))
        return ev

    async def _get_next_incident_number(self, db: AsyncSession) -> int:
        try:
            val = (await db.execute(text("SELECT nextval('guardian_incident_number_seq')"))).scalar()
            if val is not None:
                return int(val)
        except Exception:
            pass
        max_val = (await db.execute(select(func.coalesce(func.max(GuardianIncident.incident_number), 1000)))).scalar() or 1000
        return int(max_val) + 1

    async def _get_engine_autonomy(self, db: AsyncSession, engine_name: str) -> str:
        lvl = (await db.execute(select(GuardianEngine.autonomy_level).where(GuardianEngine.engine_name == engine_name))).scalar_one_or_none()
        return lvl or guardian_settings.GUARDIAN_DEFAULT_AUTONOMY_LEVEL

    async def _sync_engine_heartbeat(self, db: AsyncSession, engine: GuardianEngineBase) -> None:
        record = (await db.execute(select(GuardianEngine).where(GuardianEngine.engine_name == engine.ENGINE_NAME))).scalar_one_or_none()
        now = datetime.now(timezone.utc)
        if not record:
            db.add(GuardianEngine(
                engine_name=engine.ENGINE_NAME,
                version=engine.ENGINE_VERSION,
                description=engine.DESCRIPTION,
                status=EngineStatus.ACTIVE.value,
                autonomy_level=guardian_settings.GUARDIAN_DEFAULT_AUTONOMY_LEVEL,
                health_status=EngineHealthStatus.HEALTHY.value,
                last_heartbeat=now,
            ))
        else:
            record.last_heartbeat = now
            record.status = EngineStatus.ACTIVE.value

    async def ensure_all_engines_registered(self, db: AsyncSession) -> None:
        for engine in self._engines.values():
            await self._sync_engine_heartbeat(db, engine)
        await db.commit()

    async def get_platform_pulse(
        self, db: AsyncSession, subsystems: Optional[List[SubsystemStatus]] = None
    ) -> PlatformPulseSnapshot:
        active = list((await db.execute(
            select(GuardianIncident).where(
                GuardianIncident.status.notin_([
                    IncidentStatus.RESOLVED.value,
                    IncidentStatus.CLOSED.value,
                    IncidentStatus.FALSE_POSITIVE.value,
                ])
            )
        )).scalars().all())
        p0_count = sum(1 for i in active if i.severity == IncidentSeverity.P0.value)
        p1_count = sum(1 for i in active if i.severity == IncidentSeverity.P1.value)
        overall = "CRITICAL" if p0_count > 0 else ("DEGRADED" if (p1_count > 0 or active) else "HEALTHY")
        return PlatformPulseSnapshot(
            overall_status=overall,
            guardian_reachable=True,
            subsystems=subsystems or [],
            active_incident_count=len(active),
            p0_count=p0_count,
            p1_count=p1_count,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    async def create_manual_incident(
        self, db: AsyncSession, req: ManualIncidentRequest, created_by_email: str
    ) -> GuardianIncident:
        return await self._create_incident_from_candidate(db, CorrelatedIncidentCandidate(
            title=req.title,
            severity=req.severity,
            affected_subsystems=req.affected_subsystems,
            affected_workflows=self._correlator._map_workflows_for_subsystems(req.affected_subsystems),
            root_cause_hypothesis=req.description or f"Manual incident created by {created_by_email}",
            confidence_score=1.0,
            initial_telemetry={"created_by": created_by_email, "notes": req.notes},
            source_engine="manual_admin",
        ))

    async def approve_recovery_plan(
        self,
        db: AsyncSession,
        plan_id: str,
        admin_user_id: uuid.UUID,
        admin_email: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> GuardianRecoveryPlan:
        plan = (await db.execute(select(GuardianRecoveryPlan).where(GuardianRecoveryPlan.id == uuid.UUID(plan_id)))).scalar_one_or_none()
        if not plan:
            raise ValueError(f"Recovery plan {plan_id} not found")
        if plan.status not in {PlanStatus.PENDING_APPROVAL.value, PlanStatus.PROPOSED.value}:
            raise RuntimeError(f"Recovery plan {plan_id} is in state '{plan.status}' and cannot be re-approved.")
        if plan.action_type in FORBIDDEN_ACTIONS:
            raise PermissionError(f"Action '{plan.action_type}' is categorically forbidden.")
        if not getattr(guardian_settings, "GUARDIAN_CERTIFIED", False):
            raise PermissionError("Recovery execution blocked until Phase 0.5A certification (GUARDIAN_CERTIFIED=True).")

        plan.status = PlanStatus.APPROVED.value
        plan.approved_by_id = admin_user_id
        plan.approved_by_email = admin_email
        plan.approved_at = datetime.now(timezone.utc)
        await self._append_incident_event(
            db=db,
            incident_id=str(plan.incident_id),
            event_type=IncidentEventType.APPROVAL.value,
            engine_name="GuardianCore",
            actor=admin_email or str(admin_user_id),
            payload={"plan_id": plan_id, "action_type": plan.action_type, "notes": notes},
        )
        await db.commit()
        await self._evaluate_and_execute_plan(db, plan)
        return plan

    async def reject_recovery_plan(
        self,
        db: AsyncSession,
        plan_id: str,
        admin_user_id: uuid.UUID,
        reason: str,
        admin_email: Optional[str] = None,
    ) -> GuardianRecoveryPlan:
        plan = (await db.execute(select(GuardianRecoveryPlan).where(GuardianRecoveryPlan.id == uuid.UUID(plan_id)))).scalar_one_or_none()
        if not plan:
            raise ValueError(f"Recovery plan {plan_id} not found")
        if plan.status not in {PlanStatus.PENDING_APPROVAL.value, PlanStatus.PROPOSED.value}:
            raise RuntimeError(f"Recovery plan {plan_id} is in state '{plan.status}' and cannot be rejected.")

        plan.status = PlanStatus.REJECTED.value
        plan.rejected_by_id = admin_user_id
        plan.rejected_by_email = admin_email
        plan.rejected_at = datetime.now(timezone.utc)
        plan.rejection_reason = reason
        await self._append_incident_event(
            db=db,
            incident_id=str(plan.incident_id),
            event_type=IncidentEventType.REJECTION.value,
            engine_name="GuardianCore",
            actor=admin_email or str(admin_user_id),
            payload={"plan_id": plan_id, "action_type": plan.action_type, "reason": reason},
        )
        await db.commit()
        return plan


_coordinator_instance: Optional[GuardianCoordinator] = None


def get_guardian_coordinator() -> GuardianCoordinator:
    global _coordinator_instance
    if _coordinator_instance is None:
        _coordinator_instance = GuardianCoordinator()
        for engine_cls_name, module_path in [
            ("SentinelEngine", "guardian_app.engines.sentinel"),
            ("InfrastructureGuardianEngine", "guardian_app.engines.infrastructure"),
            ("SecurityGuardianEngine", "guardian_app.engines.security"),
            ("WorkflowGuardianEngine", "guardian_app.engines.workflow"),
            ("AIAssuranceGuardianEngine", "guardian_app.engines.ai_assurance"),
            ("ThreatIntelligenceGuardianEngine", "guardian_app.engines.threat_intel"),
            ("EvidenceIntegrityGuardianEngine", "guardian_app.engines.evidence_integrity"),
            ("DataResilienceGuardianEngine", "guardian_app.engines.data_resilience"),
            ("ContinuityGuardianEngine", "guardian_app.engines.continuity"),
            ("NotificationEscalationEngine", "guardian_app.engines.escalation"),
        ]:
            mod = __import__(module_path, fromlist=[engine_cls_name])
            cls = getattr(mod, engine_cls_name)
            _coordinator_instance.register_engine(cls())
    return _coordinator_instance
