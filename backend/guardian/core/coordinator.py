"""
Guardian Core Supervisory Coordinator
=======================================
The central supervisory brain of Digital Rakshak. Implements the six-stage
continuous resilience lifecycle:

    OBSERVE → UNDERSTAND → COORDINATE → ACT → VERIFY → IMPROVE

The coordinator enforces:
  1. The four-level autonomy model (L0–L3) via PolicyAuthority.
  2. The mandatory VERIFY gate — no incident can be marked RESOLVED without
     an independent, recorded verification pass.
  3. Tamper-evident hash chaining for all incident events.
  4. Non-bypass invariants (no evidence tampering, no financial modifications,
     no silent privilege escalation).
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from guardian.config import guardian_settings
from guardian.core.dependency_graph import DependencyGraph
from guardian.core.engine_base import GuardianEngineBase
from guardian.core.event_bus import GuardianEventBus
from guardian.core.incident_correlator import IncidentCorrelator, CorrelatedIncidentCandidate
from guardian.core.policy import PolicyAuthority, PolicyDecision, FORBIDDEN_ACTIONS
from guardian.core.tokens import approval_token_authority
from guardian.models.engine import GuardianEngine, EngineStatus, EngineHealthStatus, AutonomyLevel
from guardian.models.incident import (
    GuardianIncident,
    GuardianIncidentEvent,
    IncidentSeverity,
    IncidentStatus,
    IncidentEventType,
    GENESIS_HASH,
)
from guardian.models.recovery import (
    GuardianRecoveryPlan,
    GuardianExecutionRecord,
    GuardianVerificationRecord,
    PlanStatus,
    ExecutionStatus,
    RiskLevel,
)
from guardian.models.notification import (
    GuardianNotification,
    NotificationChannel,
    NotificationPriority,
    NotificationStatus,
)
from guardian.models.metrics import GuardianMetric
from guardian.schemas.events import (
    GuardianEventEnvelope,
    PlatformPulseSnapshot,
    SubsystemStatus,
    ManualIncidentRequest,
)

logger = logging.getLogger(__name__)


class GuardianCoordinator:
    """
    Central Coordinator for Rakshak Guardian.
    Orchestrates engines, policy authority, incident correlation, and resilience operations.
    """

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
        self._logger = logging.getLogger("guardian.core.coordinator")

    # ── Engine Registration ───────────────────────────────────────────────────

    def register_engine(self, engine: GuardianEngineBase) -> None:
        """Register an engine instance with the coordinator."""
        if not isinstance(engine, GuardianEngineBase):
            raise TypeError(f"Engine must inherit GuardianEngineBase, got {type(engine)}")
        self._engines[engine.ENGINE_NAME] = engine
        self._logger.info(f"Registered Guardian engine: {engine.ENGINE_NAME} v{engine.ENGINE_VERSION}")

    def deregister_engine(self, name: str) -> None:
        """Remove an engine from the coordinator registry."""
        if name in self._engines:
            del self._engines[name]
            self._logger.info(f"Deregistered Guardian engine: {name}")

    def get_engine(self, name: str) -> Optional[GuardianEngineBase]:
        return self._engines.get(name)

    def list_engines(self) -> List[GuardianEngineBase]:
        return list(self._engines.values())

    # ── Core Resiliency Cycle: O-U-C-A-V-I ─────────────────────────────────────

    async def run_observation_cycle(self, db: AsyncSession) -> PlatformPulseSnapshot:
        """
        Executes a complete single observation and resilience cycle:
        1. OBSERVE: Gather health and telemetry signals from all engines.
        2. UNDERSTAND: Correlate signals into incident candidates & calculate impact.
        3. COORDINATE: Generate proposals for diagnosed issues.
        4. ACT: Execute approved/permitted recovery plans.
        5. VERIFY: Confirm recovery through independent validation before resolution.
        6. IMPROVE/ESCALATE: Record audit trails and dispatch notifications.
        """
        correlation_id = str(uuid.uuid4())
        self._logger.info(f"Starting Guardian observation cycle [corr_id={correlation_id}]")

        # ── 1. OBSERVE ────────────────────────────────────────────────────────
        collected_signals: List[SubsystemStatus] = []
        
        for name, engine in self._engines.items():
            try:
                # Update engine heartbeat and registration in database
                await self._sync_engine_heartbeat(db, engine)

                # Inspect telemetry
                raw_telemetry = await engine.inspect()
                
                # Check engine's own health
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

                # Persist metrics to time-series store if present
                for m_key, m_val in sub_status.metrics.items():
                    if isinstance(m_val, (int, float)):
                        metric_row = GuardianMetric(
                            subsystem=name,
                            metric_name=m_key,
                            metric_value=float(m_val),
                            labels={"correlation_id": correlation_id},
                        )
                        db.add(metric_row)

            except Exception as exc:
                self._logger.error(f"Error inspecting engine {name}: {exc}", exc_info=True)
                collected_signals.append(
                    SubsystemStatus(
                        subsystem=name,
                        status="DEGRADED",
                        error_message=str(exc),
                        checked_at=datetime.now(timezone.utc).isoformat(),
                    )
                )

        await db.commit()

        # ── 2. UNDERSTAND ─────────────────────────────────────────────────────
        # Query active incidents from DB
        stmt = select(GuardianIncident).where(
            GuardianIncident.status.notin_([
                IncidentStatus.RESOLVED.value,
                IncidentStatus.CLOSED.value,
                IncidentStatus.FALSE_POSITIVE.value,
            ])
        )
        result = await db.execute(stmt)
        active_incidents = list(result.scalars().all())

        # Correlate signals into incident candidates
        candidates = self._correlator.correlate(collected_signals, active_incidents)

        for candidate in candidates:
            if candidate.existing_incident_id:
                # Append telemetry/event to existing incident
                await self._append_incident_event(
                    db=db,
                    incident_id=candidate.existing_incident_id,
                    event_type=IncidentEventType.SIGNAL.value,
                    engine_name=candidate.source_engine,
                    actor=candidate.source_engine,
                    payload={"telemetry": candidate.initial_telemetry, "corr_id": correlation_id},
                )
            else:
                # Create a brand new incident
                new_incident = await self._create_incident_from_candidate(db, candidate)
                active_incidents.append(new_incident)

        # ── 3. COORDINATE ─────────────────────────────────────────────────────
        for incident in active_incidents:
            if incident.status in {IncidentStatus.DETECTED.value, IncidentStatus.TRIAGING.value}:
                await self._coordinate_incident_response(db, incident)

        # ── 4. ACT ────────────────────────────────────────────────────────────
        # Find approved or auto-executable plans
        plan_stmt = select(GuardianRecoveryPlan).where(
            GuardianRecoveryPlan.status.in_([
                PlanStatus.APPROVED.value,
                PlanStatus.PROPOSED.value,
            ])
        )
        plan_res = await db.execute(plan_stmt)
        pending_plans = list(plan_res.scalars().all())

        for plan in pending_plans:
            await self._evaluate_and_execute_plan(db, plan)

        # Build snapshot
        pulse = await self.get_platform_pulse(db, collected_signals)
        return pulse

    # ── Sub-cycle Implementation Steps ────────────────────────────────────────

    async def _create_incident_from_candidate(
        self,
        db: AsyncSession,
        candidate: CorrelatedIncidentCandidate
    ) -> GuardianIncident:
        """Creates a new incident record, assigns next incident number, and logs genesis event."""
        incident_num = await self._get_next_incident_number(db)
        
        incident = GuardianIncident(
            incident_number=incident_num,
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
        await db.flush()  # assign incident.id

        # Add initial hash-chained event using unified timestamp
        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()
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
            timestamp_iso=now_iso,
            payload=payload,
        )

        event = GuardianIncidentEvent(
            incident_id=incident.id,
            event_type=IncidentEventType.INCIDENT_OPEN.value,
            engine_name=candidate.source_engine,
            actor="GuardianCore",
            payload=payload,
            previous_hash=GENESIS_HASH,
            event_hash=event_hash,
            created_at=now_utc,
        )
        db.add(event)
        await db.commit()

        # Emit to event bus
        await self._bus.publish(
            GuardianEventEnvelope(
                correlation_id=str(incident.id),
                incident_id=str(incident.id),
                engine_name=candidate.source_engine,
                event_type=IncidentEventType.INCIDENT_OPEN.value,
                severity=candidate.severity,
                payload=payload,
            )
        )

        self._logger.warning(
            f"Guardian Incident #{incident.incident_number} opened: [{incident.severity}] {incident.title}"
        )
        return incident

    async def _coordinate_incident_response(self, db: AsyncSession, incident: GuardianIncident) -> None:
        """Requests proposals from relevant engines for an open incident."""
        incident.status = IncidentStatus.TRIAGING.value
        await db.flush()

        source_engine = self.get_engine(incident.source_engine or "")
        if not source_engine:
            # If specific engine not found, ask all registered engines
            engines_to_query = list(self._engines.values())
        else:
            engines_to_query = [source_engine]

        for engine in engines_to_query:
            try:
                diagnosis = await engine.diagnose(incident.initial_telemetry)
                if not diagnosis:
                    continue

                # Add diagnosis event
                await self._append_incident_event(
                    db=db,
                    incident_id=str(incident.id),
                    event_type=IncidentEventType.DIAGNOSIS.value,
                    engine_name=engine.ENGINE_NAME,
                    actor=engine.ENGINE_NAME,
                    payload=diagnosis,
                )

                # Collect proposals
                proposals = await engine.propose_actions(diagnosis)
                for prop in proposals:
                    action_type = prop.get("action_type", "UNKNOWN")
                    params = prop.get("parameters", {})
                    risk = prop.get("risk_level", RiskLevel.MEDIUM.value)
                    desc = prop.get("description", "")

                    # Query engine's configured autonomy level from DB
                    autonomy = await self._get_engine_autonomy(db, engine.ENGINE_NAME)

                    # Evaluate policy
                    policy_decision = self._policy.evaluate_proposal(
                        engine_name=engine.ENGINE_NAME,
                        action_type=action_type,
                        risk_level=risk,
                        autonomy_level=autonomy,
                        affected_subsystems=incident.affected_subsystems or [],
                    )

                    # GRD-SEC-01: Never persist an executable plan when policy denies both execution and approval.
                    if not policy_decision.permitted and not policy_decision.requires_approval:
                        await self._append_incident_event(
                            db=db,
                            incident_id=str(incident.id),
                            event_type=IncidentEventType.PROPOSAL.value,
                            engine_name=engine.ENGINE_NAME,
                            actor=engine.ENGINE_NAME,
                            payload={
                                "action_type": action_type,
                                "blocked_by_policy": True,
                                "policy_reason": policy_decision.reason,
                                "block_reason": policy_decision.block_reason,
                            },
                        )
                        continue

                    requires_human = bool(policy_decision.requires_approval or not policy_decision.permitted)
                    plan = GuardianRecoveryPlan(
                        incident_id=incident.id,
                        proposed_by_engine=engine.ENGINE_NAME,
                        action_type=action_type,
                        action_parameters=params,
                        action_description=desc,
                        risk_level=policy_decision.risk_level,
                        requires_approval=requires_human,
                        status=PlanStatus.PENDING_APPROVAL.value if requires_human else PlanStatus.PROPOSED.value,
                        blast_radius_assessment={
                            "calculated_radius": self._dep_graph.calculate_blast_radius(incident.source_engine or ""),
                            "decision_reason": policy_decision.reason,
                        },
                    )
                    db.add(plan)
                    await db.flush()

                    # Append proposal event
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
                            "policy_reason": policy_decision.reason,
                        },
                    )

            except Exception as exc:
                self._logger.error(f"Error coordinating response with engine {engine.ENGINE_NAME}: {exc}")

        await db.commit()

    async def _evaluate_and_execute_plan(self, db: AsyncSession, plan: GuardianRecoveryPlan) -> None:
        """Evaluates whether a recovery plan can be executed, runs it, and triggers verification."""
        # Non-bypass gate 1: Guardian remains L0 Observe Only until Phase 0.5A certification
        if not getattr(guardian_settings, "GUARDIAN_CERTIFIED", False):
            self._logger.warning(
                f"Blocked execution of plan {plan.id} ({plan.action_type}): Guardian is uncertified (L0)."
            )
            return

        # Non-bypass gate 2: Categorically forbidden actions never execute
        if plan.action_type in FORBIDDEN_ACTIONS:
            plan.status = PlanStatus.REJECTED.value
            plan.rejection_reason = f"Categorically forbidden action: {plan.action_type}"
            await db.commit()
            return

        # Non-bypass gate 3: Enforce policy & approval gate
        autonomy = await self._get_engine_autonomy(db, plan.proposed_by_engine)
        policy_decision = self._policy.evaluate_proposal(
            engine_name=plan.proposed_by_engine,
            action_type=plan.action_type,
            risk_level=plan.risk_level,
            autonomy_level=autonomy,
            affected_subsystems=[plan.action_parameters.get("target_subsystem")] if isinstance(plan.action_parameters, dict) and plan.action_parameters.get("target_subsystem") else [],
        )
        if not policy_decision.permitted and plan.status != PlanStatus.APPROVED.value:
            self._logger.warning(
                f"Blocked execution of plan {plan.id}: policy denied ({policy_decision.reason})."
            )
            return
        if (plan.requires_approval or policy_decision.requires_approval) and plan.status != PlanStatus.APPROVED.value:
            self._logger.debug(f"Plan {plan.id} requires human approval. Waiting in {plan.status}.")
            return

        engine = self.get_engine(plan.proposed_by_engine)
        if not engine:
            self._logger.warning(f"Engine {plan.proposed_by_engine} not registered to execute plan {plan.id}")
            return

        # Fetch incident
        inc_stmt = select(GuardianIncident).where(GuardianIncident.id == plan.incident_id)
        inc_res = await db.execute(inc_stmt)
        incident = inc_res.scalar_one_or_none()
        if not incident:
            return

        # Non-bypass gate 4: Enforce persisted retry budget
        attempt_stmt = select(func.count(GuardianExecutionRecord.id)).where(
            GuardianExecutionRecord.plan_id == plan.id
        )
        attempt_res = await db.execute(attempt_stmt)
        prior_attempts = int(attempt_res.scalar() or 0)
        if prior_attempts >= (plan.max_retries or guardian_settings.GUARDIAN_MAX_AUTO_RETRIES):
            plan.status = PlanStatus.FAILED.value
            await db.commit()
            await self._escalate_incident(db, incident, f"Max retries ({plan.max_retries}) exceeded for plan {plan.id}")
            return

        # Record cooldown/retry attempt
        target_sub = (
            (plan.action_parameters or {}).get("target_subsystem")
            or ((incident.affected_subsystems or ["unknown"])[0])
        )
        self._policy.record_attempt(plan.proposed_by_engine, plan.action_type, str(target_sub))

        # Update states
        plan.status = PlanStatus.EXECUTING.value
        incident.status = IncidentStatus.RECOVERING.value

        # Create execution record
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
        execution_success = False
        action_result: Dict[str, Any] = {}
        error_msg: Optional[str] = None

        try:
            # ── 4. ACT (Single-use HMAC approval_token bound to plan/action/params) ──
            approval_token = approval_token_authority.issue(
                plan_id=str(plan.id),
                engine_name=engine.ENGINE_NAME,
                action_type=plan.action_type,
                parameters=plan.action_parameters or {},
            )
            action_payload = {
                "action_type": plan.action_type,
                "parameters": plan.action_parameters or {},
            }
            action_result = await engine.execute(action_payload, approval_token)
            if isinstance(action_result, dict):
                action_result.setdefault("action_type", plan.action_type)
                action_result.setdefault("parameters", plan.action_parameters or {})
            execution_success = bool(action_result.get("success", True))
            if not execution_success:
                error_msg = action_result.get("error", "Execution returned success=False")
        except Exception as exc:
            execution_success = False
            error_msg = str(exc)
            self._logger.error(f"Execution error for plan {plan.id}: {exc}", exc_info=True)

        end_time = datetime.now(timezone.utc)
        duration_ms = int((end_time - start_time).total_seconds() * 1000)

        exec_record.completed_at = end_time
        exec_record.duration_ms = duration_ms
        exec_record.result = action_result
        exec_record.status = ExecutionStatus.SUCCEEDED.value if execution_success else ExecutionStatus.FAILED.value
        exec_record.error_message = error_msg

        # Record action execution event in hash chain
        await self._append_incident_event(
            db=db,
            incident_id=str(incident.id),
            event_type=IncidentEventType.ACTION.value,
            engine_name=plan.proposed_by_engine,
            actor=plan.proposed_by_engine,
            payload={
                "plan_id": str(plan.id),
                "execution_id": str(exec_record.id),
                "status": exec_record.status,
                "duration_ms": duration_ms,
                "error": error_msg,
            },
        )

        if not execution_success:
            plan.status = PlanStatus.FAILED.value
            await db.commit()
            return

        plan.status = PlanStatus.COMPLETED.value
        await db.commit()

        # ── 5. VERIFY (Mandatory gate) ────────────────────────────────────────
        await self._verify_recovery(db, incident, plan, exec_record, action_result)

    async def _verify_recovery(
        self,
        db: AsyncSession,
        incident: GuardianIncident,
        plan: GuardianRecoveryPlan,
        exec_record: GuardianExecutionRecord,
        action_result: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Executes independent verification of recovery.
        No incident transitions to RESOLVED unless verification passes!
        """
        incident.status = IncidentStatus.VERIFYING.value
        await db.flush()

        engine = self.get_engine(plan.proposed_by_engine)
        verify_result: Dict[str, Any] = {}
        passed = False
        reason = None

        if engine:
            try:
                verify_input = dict(action_result or {})
                verify_input.setdefault("action_type", plan.action_type)
                verify_input.setdefault("parameters", plan.action_parameters or {})
                verify_result = await engine.verify(verify_input)
                passed = bool(verify_result.get("passed", False))
                reason = verify_result.get("reason") or verify_result.get("failure_reason")
            except Exception as v_err:
                passed = False
                reason = f"Verification check threw exception: {v_err}"
        else:
            passed = False
            reason = "Originating engine not found for verification"

        # Record verification
        target_sub = (incident.affected_subsystems or ["unknown"])[0]
        v_record = GuardianVerificationRecord(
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
        )
        db.add(v_record)
        await db.flush()

        # Log hash-chained verification event
        event_type = IncidentEventType.VERIFY_PASS.value if passed else IncidentEventType.VERIFY_FAIL.value
        await self._append_incident_event(
            db=db,
            incident_id=str(incident.id),
            event_type=event_type,
            engine_name=plan.proposed_by_engine,
            actor=plan.proposed_by_engine,
            payload={
                "verification_id": str(v_record.id),
                "passed": passed,
                "reason": reason,
            },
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
                payload={"resolution_plan_id": str(plan.id), "resolved_at": incident.resolved_at.isoformat()},
            )
            self._logger.info(f"Incident #{incident.incident_number} successfully RESOLVED after verification passed.")
        else:
            self._logger.warning(
                f"Verification FAILED for incident #{incident.incident_number}: {reason}. Escalating."
            )
            await self._escalate_incident(db, incident, f"Recovery verification failed: {reason}")

        await db.commit()

    async def _escalate_incident(self, db: AsyncSession, incident: GuardianIncident, reason: str) -> None:
        """Escalates an incident to human operators."""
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

        # Create multi-channel notification record
        priority = NotificationPriority.CRITICAL.value if incident.severity in {"P0", "P1"} else NotificationPriority.HIGH.value
        notif = GuardianNotification(
            incident_id=incident.id,
            channel=NotificationChannel.UI.value,
            priority=priority,
            recipient="admin@digitalrakshak.in",
            subject=f"[{incident.severity}] ESCALATION: {incident.title}",
            body=f"Incident #{incident.incident_number} has been escalated: {reason}",
            status=NotificationStatus.SENT.value,
            sent_at=datetime.now(timezone.utc),
        )
        db.add(notif)
        await db.commit()

    # ── Hash-Chaining & Audit Helpers ─────────────────────────────────────────

    async def _append_incident_event(
        self,
        db: AsyncSession,
        incident_id: str,
        event_type: str,
        engine_name: str,
        actor: str,
        payload: dict,
    ) -> GuardianIncidentEvent:
        """Appends a new cryptographically hash-chained event to the incident log."""
        inc_uuid = uuid.UUID(incident_id)
        # Lock parent incident row to serialize concurrent hash-chain appends
        try:
            await db.execute(
                select(GuardianIncident.id).where(GuardianIncident.id == inc_uuid).with_for_update()
            )
        except Exception:
            pass

        # Fetch the last event for this incident to obtain previous_hash
        stmt = (
            select(GuardianIncidentEvent)
            .where(GuardianIncidentEvent.incident_id == inc_uuid)
            .order_by(GuardianIncidentEvent.created_at.desc())
            .limit(1)
        )
        res = await db.execute(stmt)
        last_event = res.scalar_one_or_none()

        prev_hash = last_event.event_hash if last_event else GENESIS_HASH
        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()

        event_hash = GuardianIncidentEvent.compute_hash(
            previous_hash=prev_hash,
            event_type=event_type,
            engine_name=engine_name,
            actor=actor,
            timestamp_iso=now_iso,
            payload=payload,
        )

        event = GuardianIncidentEvent(
            incident_id=inc_uuid,
            event_type=event_type,
            engine_name=engine_name,
            actor=actor,
            payload=payload,
            previous_hash=prev_hash,
            event_hash=event_hash,
            created_at=now_utc,
        )
        db.add(event)
        await db.commit()

        # Publish event envelope to the bus
        await self._bus.publish(
            GuardianEventEnvelope(
                correlation_id=incident_id,
                incident_id=incident_id,
                engine_name=engine_name,
                event_type=event_type,
                severity="P2",
                payload=payload,
            )
        )
        return event

    async def _get_next_incident_number(self, db: AsyncSession) -> int:
        """Fetches the next incident number from the sequence, with fallback for SQLite in tests."""
        try:
            res = await db.execute(text("SELECT nextval('guardian_incident_number_seq')"))
            val = res.scalar()
            if val is not None:
                return int(val)
        except Exception:
            pass

        # Fallback to max + 1
        res = await db.execute(select(func.coalesce(func.max(GuardianIncident.incident_number), 1000)))
        max_val = res.scalar() or 1000
        return int(max_val) + 1

    async def _get_engine_autonomy(self, db: AsyncSession, engine_name: str) -> str:
        """Queries the engine's configured autonomy level from DB; defaults to settings."""
        stmt = select(GuardianEngine.autonomy_level).where(GuardianEngine.engine_name == engine_name)
        res = await db.execute(stmt)
        lvl = res.scalar_one_or_none()
        return lvl or guardian_settings.GUARDIAN_DEFAULT_AUTONOMY_LEVEL

    async def _sync_engine_heartbeat(self, db: AsyncSession, engine: GuardianEngineBase) -> None:
        """Ensures an engine record exists in guardian_engines and updates heartbeat."""
        stmt = select(GuardianEngine).where(GuardianEngine.engine_name == engine.ENGINE_NAME)
        res = await db.execute(stmt)
        record = res.scalar_one_or_none()

        now = datetime.now(timezone.utc)
        if not record:
            record = GuardianEngine(
                engine_name=engine.ENGINE_NAME,
                version=engine.ENGINE_VERSION,
                description=engine.DESCRIPTION,
                status=EngineStatus.ACTIVE.value,
                autonomy_level=guardian_settings.GUARDIAN_DEFAULT_AUTONOMY_LEVEL,
                health_status=EngineHealthStatus.HEALTHY.value,
                last_heartbeat=now,
            )
            db.add(record)
        else:
            record.last_heartbeat = now
            record.status = EngineStatus.ACTIVE.value

    async def ensure_all_engines_registered(self, db: AsyncSession) -> None:
        """Ensures all in-memory registered engines have an active database registry row."""
        for engine in self._engines.values():
            await self._sync_engine_heartbeat(db, engine)
        await db.commit()

    # ── Platform Pulse Snapshot ───────────────────────────────────────────────

    async def get_platform_pulse(
        self,
        db: AsyncSession,
        subsystems: Optional[List[SubsystemStatus]] = None
    ) -> PlatformPulseSnapshot:
        """Builds a real-time snapshot of the overall platform health."""
        # Count active incidents
        stmt = select(GuardianIncident).where(
            GuardianIncident.status.notin_([
                IncidentStatus.RESOLVED.value,
                IncidentStatus.CLOSED.value,
                IncidentStatus.FALSE_POSITIVE.value,
            ])
        )
        res = await db.execute(stmt)
        active = list(res.scalars().all())

        p0_count = sum(1 for i in active if i.severity == IncidentSeverity.P0.value)
        p1_count = sum(1 for i in active if i.severity == IncidentSeverity.P1.value)

        overall = "HEALTHY"
        if p0_count > 0:
            overall = "CRITICAL"
        elif p1_count > 0 or len(active) > 0:
            overall = "DEGRADED"

        return PlatformPulseSnapshot(
            overall_status=overall,
            subsystems=subsystems or [],
            active_incident_count=len(active),
            p0_count=p0_count,
            p1_count=p1_count,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    # ── Administrative Actions ────────────────────────────────────────────────

    async def create_manual_incident(
        self,
        db: AsyncSession,
        req: ManualIncidentRequest,
        created_by_email: str
    ) -> GuardianIncident:
        """Creates a manual incident initiated by an administrator."""
        candidate = CorrelatedIncidentCandidate(
            title=req.title,
            severity=req.severity,
            affected_subsystems=req.affected_subsystems,
            affected_workflows=self._correlator._map_workflows_for_subsystems(req.affected_subsystems),
            root_cause_hypothesis=req.description or f"Manual incident created by {created_by_email}",
            confidence_score=1.0,
            initial_telemetry={"created_by": created_by_email, "notes": req.notes},
            source_engine="manual_admin",
        )
        return await self._create_incident_from_candidate(db, candidate)

    async def approve_recovery_plan(
        self,
        db: AsyncSession,
        plan_id: str,
        admin_user_id: uuid.UUID,
        notes: Optional[str] = None
    ) -> GuardianRecoveryPlan:
        """Human approval for a pending recovery plan."""
        stmt = select(GuardianRecoveryPlan).where(GuardianRecoveryPlan.id == uuid.UUID(plan_id))
        res = await db.execute(stmt)
        plan = res.scalar_one_or_none()
        if not plan:
            raise ValueError(f"Recovery plan {plan_id} not found")

        if plan.status not in {PlanStatus.PENDING_APPROVAL.value, PlanStatus.PROPOSED.value}:
            raise RuntimeError(
                f"Recovery plan {plan_id} is in immutable terminal/active state '{plan.status}' and cannot be re-approved."
            )

        if plan.action_type in FORBIDDEN_ACTIONS:
            raise PermissionError(f"Action '{plan.action_type}' is categorically forbidden and cannot be approved.")

        if not getattr(guardian_settings, "GUARDIAN_CERTIFIED", False):
            raise PermissionError(
                "Recovery execution is blocked until Phase 0.5A certification (GUARDIAN_CERTIFIED=True) is completed."
            )

        plan.status = PlanStatus.APPROVED.value
        plan.approved_by = admin_user_id
        plan.approved_at = datetime.now(timezone.utc)

        await self._append_incident_event(
            db=db,
            incident_id=str(plan.incident_id),
            event_type=IncidentEventType.APPROVAL.value,
            engine_name="GuardianCore",
            actor=str(admin_user_id),
            payload={"plan_id": plan_id, "action_type": plan.action_type, "notes": notes},
        )
        await db.commit()

        # Immediately evaluate and execute
        await self._evaluate_and_execute_plan(db, plan)
        return plan

    async def reject_recovery_plan(
        self,
        db: AsyncSession,
        plan_id: str,
        admin_user_id: uuid.UUID,
        reason: str
    ) -> GuardianRecoveryPlan:
        """Human rejection of a recovery plan."""
        stmt = select(GuardianRecoveryPlan).where(GuardianRecoveryPlan.id == uuid.UUID(plan_id))
        res = await db.execute(stmt)
        plan = res.scalar_one_or_none()
        if not plan:
            raise ValueError(f"Recovery plan {plan_id} not found")

        if plan.status not in {PlanStatus.PENDING_APPROVAL.value, PlanStatus.PROPOSED.value}:
            raise RuntimeError(
                f"Recovery plan {plan_id} is in state '{plan.status}' and cannot be rejected."
            )

        plan.status = PlanStatus.REJECTED.value
        plan.rejected_by = admin_user_id
        plan.rejected_at = datetime.now(timezone.utc)
        plan.rejection_reason = reason

        await self._append_incident_event(
            db=db,
            incident_id=str(plan.incident_id),
            event_type=IncidentEventType.REJECTION.value,
            engine_name="GuardianCore",
            actor=str(admin_user_id),
            payload={"plan_id": plan_id, "action_type": plan.action_type, "reason": reason},
        )
        await db.commit()
        return plan


# ── Global Singleton Accessor ─────────────────────────────────────────────────

_coordinator_instance: Optional[GuardianCoordinator] = None


def get_guardian_coordinator() -> GuardianCoordinator:
    """Returns the shared GuardianCoordinator singleton instance."""
    global _coordinator_instance
    if _coordinator_instance is None:
        _coordinator_instance = GuardianCoordinator()
        # Automatically register all 10 Guardian engines
        for engine_cls_name, module_path in [
            ("SentinelEngine", "guardian.engines.sentinel"),
            ("InfrastructureGuardianEngine", "guardian.engines.infrastructure"),
            ("SecurityGuardianEngine", "guardian.engines.security"),
            ("WorkflowGuardianEngine", "guardian.engines.workflow"),
            ("AIAssuranceGuardianEngine", "guardian.engines.ai_assurance"),
            ("ThreatIntelligenceGuardianEngine", "guardian.engines.threat_intel"),
            ("EvidenceIntegrityGuardianEngine", "guardian.engines.evidence_integrity"),
            ("DataResilienceGuardianEngine", "guardian.engines.data_resilience"),
            ("ContinuityGuardianEngine", "guardian.engines.continuity"),
            ("NotificationEscalationEngine", "guardian.engines.escalation"),
        ]:
            try:
                mod = __import__(module_path, fromlist=[engine_cls_name])
                cls = getattr(mod, engine_cls_name)
                _coordinator_instance.register_engine(cls())
            except Exception as exc:
                logger.warning(f"Failed to auto-register {engine_cls_name}: {exc}")
    return _coordinator_instance

