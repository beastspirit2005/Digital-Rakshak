"""
Phase 10 Agent Evolution Lifecycle Service
========================================
Implements governed multi-generation agent evolution:
  DEVELOPMENT -> OFFLINE_EVAL -> SECURITY_VALIDATION -> REGRESSION_TEST
  -> SHADOW -> CANARY -> PENDING_APPROVAL -> PRODUCTION | ROLLED_BACK | REJECTED

Non-negotiable invariants (Spec Part 4.5 & Part 11 #5):
- Higher version numbers NEVER auto-promote a candidate generation.
- Every promotion requires passing offline evaluation, security validation,
  regression checks against the prior approved version, and explicit approval.
- Shadow execution isolates experimental candidates from live user/case outcomes.
- Rollback preserves rollback target integrity and cancels active canary traffic.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.case_access import record_audit_event_safe
from domain.models.evolution import (
    AgentEvaluationDataset,
    AgentShadowComparisonLog,
    PlatformAgentEvaluationRecord,
    PlatformAgentReleaseRecord,
)
from domain.models.registry import AgentDefinition, AgentVersion, PlatformOutboxEvent
from domain.models.user import User
from raic.evolution.datasets import get_canonical_dataset_for_agent
from raic.evolution.evaluator import (
    EvaluationOutcome,
    EvaluationRunner,
    EvolutionEvaluator,
    EvolutionThresholds,
    default_deterministic_runner,
)


class EvolutionGovernanceError(PermissionError):
    """Raised when promotion, canary, or shadow gates reject an unsafe transition."""


class EvolutionNotFoundError(KeyError):
    """Raised when referenced agent, version, or release record is missing."""


class AgentEvolutionService:
    """Orchestrates agent generation manifests, benchmarks, shadow/canary stages, promotion, and rollback."""

    def __init__(self, thresholds: Optional[EvolutionThresholds] = None) -> None:
        self.evaluator = EvolutionEvaluator(thresholds=thresholds)

    @staticmethod
    def _emit_outbox_event(
        db: AsyncSession,
        *,
        event_type: str,
        aggregate_id: str,
        payload: Dict[str, Any],
    ) -> None:
        db.add(
            PlatformOutboxEvent(
                stream_name="dr:evolution:stream",
                event_type=event_type,
                aggregate_type="agent_release",
                aggregate_id=aggregate_id,
                correlation_id=aggregate_id,
                payload=payload,
                status="PENDING",
            )
        )

    @staticmethod
    async def _get_agent_and_release(
        db: AsyncSession,
        agent_key: str,
        version: str,
    ) -> tuple[AgentDefinition, PlatformAgentReleaseRecord]:
        agent = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.agent_key == agent_key))
        ).scalar_one_or_none()
        if agent is None:
            raise EvolutionNotFoundError(f"Agent '{agent_key}' is not registered.")

        release = (
            await db.execute(
                select(PlatformAgentReleaseRecord).where(
                    PlatformAgentReleaseRecord.agent_key == agent_key,
                    PlatformAgentReleaseRecord.version == version,
                )
            )
        ).scalar_one_or_none()
        if release is None:
            raise EvolutionNotFoundError(f"Candidate generation '{agent_key}@{version}' is not registered.")
        return agent, release

    async def register_candidate_generation(
        self,
        db: AsyncSession,
        *,
        agent_key: str,
        manifest: Dict[str, Any],
        actor: Optional[User] = None,
    ) -> Dict[str, Any]:
        """
        Registers a new candidate generation without mutating active `current_version`.
        `AgentVersion` starts unapproved (`is_approved=False`, `status='CANDIDATE'`).
        """
        agent = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.agent_key == agent_key))
        ).scalar_one_or_none()
        if agent is None:
            raise EvolutionNotFoundError(f"Agent '{agent_key}' is not registered.")

        version = str(manifest.get("version") or "").strip()
        if not version:
            raise ValueError("Candidate manifest must declare a non-empty 'version'.")

        existing_rel = (
            await db.execute(
                select(PlatformAgentReleaseRecord).where(
                    PlatformAgentReleaseRecord.agent_key == agent_key,
                    PlatformAgentReleaseRecord.version == version,
                )
            )
        ).scalar_one_or_none()
        if existing_rel is not None:
            raise ValueError(f"Generation '{agent_key}@{version}' already exists in lifecycle stage '{existing_rel.lifecycle_stage}'.")

        existing_ver = (
            await db.execute(
                select(AgentVersion).where(
                    AgentVersion.agent_id == agent.id,
                    AgentVersion.version == version,
                )
            )
        ).scalar_one_or_none()
        if existing_ver is None:
            db.add(
                AgentVersion(
                    agent_id=agent.id,
                    version=version,
                    model_version=str(manifest.get("model_version") or version),
                    runtime_class=manifest.get("runtime_class"),
                    compatibility_constraints=dict(manifest.get("compatibility_constraints") or {}),
                    input_schema=dict(manifest.get("input_schema") or {}),
                    output_schema=dict(manifest.get("output_schema") or {}),
                    status="CANDIDATE",
                    is_approved=False,
                    approved_by_snapshot=None,
                )
            )

        gen_num = int(manifest.get("generation_number") or 2)
        actor_label = actor.email if actor else "system"
        release = PlatformAgentReleaseRecord(
            agent_id=agent.id,
            agent_key=agent_key,
            version=version,
            generation_number=gen_num,
            previous_approved_version=agent.current_version,
            rollback_target_version=agent.current_version,
            manifest_json=dict(manifest),
            lifecycle_stage="DEVELOPMENT",
            is_approved=False,
            guardian_release_approved=False,
            created_by_snapshot=actor_label,
            notes=str(manifest.get("changelog") or "Registered candidate generation in DEVELOPMENT."),
        )
        db.add(release)
        await db.flush()

        self._emit_outbox_event(
            db,
            event_type="AGENT_GENERATION_REGISTERED",
            aggregate_id=str(release.id),
            payload={
                "agent_key": agent_key,
                "candidate_version": version,
                "active_production_version": agent.current_version,
                "lifecycle_stage": "DEVELOPMENT",
            },
        )
        await record_audit_event_safe(
            db,
            actor=actor,
            action="AGENT_GENERATION_REGISTERED",
            resource_type="agent_release",
            resource_id=f"{agent_key}@{version}",
            metadata_json={
                "generation_number": gen_num,
                "previous_approved_version": agent.current_version,
            },
        )
        await db.commit()

        return {
            "release_id": str(release.id),
            "agent_key": agent_key,
            "candidate_version": version,
            "generation_number": release.generation_number,
            "active_production_version": agent.current_version,
            "lifecycle_stage": release.lifecycle_stage,
            "is_approved": release.is_approved,
        }

    async def evaluate_generation(
        self,
        db: AsyncSession,
        *,
        agent_key: str,
        candidate_version: str,
        baseline_version: Optional[str] = None,
        dataset_key: Optional[str] = None,
        custom_cases: Optional[List[Dict[str, Any]]] = None,
        candidate_runner: Optional[EvaluationRunner] = None,
        baseline_runner: Optional[EvaluationRunner] = None,
        actor: Optional[User] = None,
    ) -> Dict[str, Any]:
        """
        Executes offline evaluation, adversarial security validation, and regression
        comparison against the previous approved generation.
        """
        agent, release = await self._get_agent_and_release(db, agent_key, candidate_version)
        baseline = baseline_version or release.previous_approved_version or agent.current_version

        cases = list(custom_cases or [])
        resolved_dataset_key = dataset_key or "custom_inline_v1"
        if not cases:
            if dataset_key:
                ds_row = (
                    await db.execute(
                        select(AgentEvaluationDataset).where(
                            AgentEvaluationDataset.dataset_key == dataset_key,
                            AgentEvaluationDataset.is_active == True,
                        )
                    )
                ).scalar_one_or_none()
                if ds_row is not None and ds_row.cases_json:
                    cases = list(ds_row.cases_json)
            if not cases:
                canon = get_canonical_dataset_for_agent(agent_key, dataset_key)
                resolved_dataset_key = canon["dataset_key"]
                cases = list(canon["cases"])

        outcome: EvaluationOutcome = await self.evaluator.evaluate_and_compare(
            cases=cases,
            candidate_version=candidate_version,
            baseline_version=baseline,
            candidate_runner=candidate_runner,
            baseline_runner=baseline_runner,
        )

        m = outcome.candidate_metrics
        eval_record = PlatformAgentEvaluationRecord(
            agent_id=agent.id,
            release_record_id=release.id,
            agent_key=agent_key,
            candidate_version=candidate_version,
            baseline_version=baseline,
            dataset_key=resolved_dataset_key,
            evaluation_stage="REGRESSION_TEST",
            accuracy=m.accuracy,
            precision=m.precision,
            recall=m.recall,
            false_positive_rate=m.false_positive_rate,
            false_negative_rate=m.false_negative_rate,
            evidence_grounding_score=m.evidence_grounding_score,
            avg_latency_ms=m.avg_latency_ms,
            resource_consumption_mb=m.resource_consumption_mb,
            security_robustness_score=m.security_robustness_score,
            reliability_rate=m.reliability_rate,
            regression_delta=outcome.regression_delta,
            offline_eval_passed=outcome.offline_eval_passed,
            security_validation_passed=outcome.security_validation_passed,
            regression_passed=outcome.regression_passed,
            overall_passed=outcome.overall_passed,
            failure_reasons=outcome.failure_reasons,
            metrics_summary={
                "baseline": outcome.baseline_metrics.__dict__ if outcome.baseline_metrics else None,
                "case_count": len(cases),
            },
            evaluated_by_snapshot=actor.email if actor else "system",
        )
        db.add(eval_record)

        if outcome.overall_passed:
            release.lifecycle_stage = "REGRESSION_TEST"
            release.notes = f"Passed offline, security, and regression checks against {baseline}."
        else:
            release.lifecycle_stage = "REJECTED"
            release.notes = "; ".join(outcome.failure_reasons) or "Failed evaluation criteria."

        await db.flush()
        self._emit_outbox_event(
            db,
            event_type="AGENT_EVALUATION_COMPLETED",
            aggregate_id=str(eval_record.id),
            payload={
                "agent_key": agent_key,
                "candidate_version": candidate_version,
                "baseline_version": baseline,
                "overall_passed": outcome.overall_passed,
                "accuracy": m.accuracy,
                "security_robustness_score": m.security_robustness_score,
                "regression_delta": outcome.regression_delta,
            },
        )
        await record_audit_event_safe(
            db,
            actor=actor,
            action="AGENT_GENERATION_EVALUATED",
            resource_type="agent_evaluation",
            resource_id=f"{agent_key}@{candidate_version}",
            metadata_json={
                "overall_passed": outcome.overall_passed,
                "failure_reasons": outcome.failure_reasons,
            },
        )
        await db.commit()

        return {
            "evaluation_id": str(eval_record.id),
            "agent_key": agent_key,
            "candidate_version": candidate_version,
            "baseline_version": baseline,
            "dataset_key": resolved_dataset_key,
            "lifecycle_stage": release.lifecycle_stage,
            "accuracy": m.accuracy,
            "precision": m.precision,
            "recall": m.recall,
            "false_positive_rate": m.false_positive_rate,
            "false_negative_rate": m.false_negative_rate,
            "evidence_grounding_score": m.evidence_grounding_score,
            "avg_latency_ms": m.avg_latency_ms,
            "resource_consumption_mb": m.resource_consumption_mb,
            "security_robustness_score": m.security_robustness_score,
            "reliability_rate": m.reliability_rate,
            "regression_delta": outcome.regression_delta,
            "offline_eval_passed": outcome.offline_eval_passed,
            "security_validation_passed": outcome.security_validation_passed,
            "regression_passed": outcome.regression_passed,
            "overall_passed": outcome.overall_passed,
            "failure_reasons": outcome.failure_reasons,
        }

    async def run_shadow_execution(
        self,
        db: AsyncSession,
        *,
        agent_key: str,
        candidate_version: str,
        traffic_percent: int = 100,
        cases: Optional[List[Dict[str, Any]]] = None,
        candidate_runner: Optional[EvaluationRunner] = None,
        baseline_runner: Optional[EvaluationRunner] = None,
        actor: Optional[User] = None,
    ) -> Dict[str, Any]:
        """
        Executes candidate generation passively alongside baseline production version.
        Candidate failures or divergent outputs NEVER alter baseline outputs returned to callers.
        """
        agent, release = await self._get_agent_and_release(db, agent_key, candidate_version)
        latest_eval = (
            await db.execute(
                select(PlatformAgentEvaluationRecord)
                .where(
                    PlatformAgentEvaluationRecord.agent_key == agent_key,
                    PlatformAgentEvaluationRecord.candidate_version == candidate_version,
                )
                .order_by(desc(PlatformAgentEvaluationRecord.evaluated_at))
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest_eval is None or not latest_eval.overall_passed:
            raise EvolutionGovernanceError(
                f"Cannot enter SHADOW stage for '{agent_key}@{candidate_version}' before passing evaluation and regression gates."
            )

        baseline_ver = release.previous_approved_version or agent.current_version
        sample_cases = list(cases or get_canonical_dataset_for_agent(agent_key)["cases"])
        cand_fn = candidate_runner or default_deterministic_runner
        base_fn = baseline_runner or default_deterministic_runner

        baseline_outputs: List[Dict[str, Any]] = []
        agreed_count = 0
        cand_latencies: List[float] = []

        for sample in sample_cases:
            t_b0 = time.perf_counter()
            base_out = await self.evaluator._invoke_runner(base_fn, sample, baseline_ver)
            base_lat = (time.perf_counter() - t_b0) * 1000.0
            baseline_outputs.append(base_out)

            # Passive non-blocking candidate execution
            cand_err = None
            cand_band = None
            cand_conf = 0.0
            cand_grounded = False
            t_c0 = time.perf_counter()
            try:
                cand_out = await self.evaluator._invoke_runner(cand_fn, sample, candidate_version)
                cand_band = str(cand_out.get("risk_band") or ("HIGH" if cand_out.get("predicted_positive") else "LOW"))
                cand_conf = float(cand_out.get("confidence") or 0.0)
                cand_grounded = bool(cand_out.get("evidence_references")) and bool(cand_out.get("reasoning"))
            except Exception as exc:
                cand_err = str(exc)
            cand_lat = (time.perf_counter() - t_c0) * 1000.0
            cand_latencies.append(cand_lat)

            base_band = str(base_out.get("risk_band") or ("HIGH" if base_out.get("predicted_positive") else "LOW"))
            base_conf = float(base_out.get("confidence") or 0.0)
            agreed = (cand_err is None) and (cand_band == base_band)
            if agreed:
                agreed_count += 1

            raw_case_id = sample.get("case_id")
            parsed_case_id = uuid.UUID(str(raw_case_id)) if raw_case_id else None
            db.add(
                AgentShadowComparisonLog(
                    release_record_id=release.id,
                    agent_key=agent_key,
                    candidate_version=candidate_version,
                    baseline_version=baseline_ver,
                    case_id=parsed_case_id,
                    execution_mode="SHADOW",
                    baseline_risk_band=base_band,
                    candidate_risk_band=cand_band,
                    score_delta=round(cand_conf - base_conf, 4),
                    baseline_latency_ms=round(base_lat, 3),
                    candidate_latency_ms=round(cand_lat, 3),
                    agreed=agreed,
                    evidence_grounded=cand_grounded,
                    candidate_error=cand_err,
                )
            )

        runs = len(sample_cases)
        agreement_rate = round(agreed_count / max(1, runs), 4)
        avg_lat = round(sum(cand_latencies) / max(1, len(cand_latencies)), 3)

        release.shadow_enabled = True
        release.shadow_traffic_percent = max(1, min(100, int(traffic_percent)))
        release.shadow_runs_count = (release.shadow_runs_count or 0) + runs
        release.shadow_agreement_rate = agreement_rate
        release.shadow_avg_latency_ms = avg_lat
        release.lifecycle_stage = "SHADOW"

        await record_audit_event_safe(
            db,
            actor=actor,
            action="AGENT_SHADOW_EXECUTION_COMPLETED",
            resource_type="agent_release",
            resource_id=f"{agent_key}@{candidate_version}",
            metadata_json={"runs": runs, "agreement_rate": agreement_rate},
        )
        await db.commit()

        return {
            "agent_key": agent_key,
            "candidate_version": candidate_version,
            "baseline_version": baseline_ver,
            "lifecycle_stage": release.lifecycle_stage,
            "shadow_runs_executed": runs,
            "shadow_agreement_rate": agreement_rate,
            "shadow_avg_latency_ms": avg_lat,
            "baseline_outputs_preserved": len(baseline_outputs),
            "baseline_outputs": baseline_outputs,
        }

    async def configure_canary_rollout(
        self,
        db: AsyncSession,
        *,
        agent_key: str,
        candidate_version: str,
        traffic_percent: int,
        tenant_allowlist: Optional[List[str]] = None,
        actor: Optional[User] = None,
    ) -> Dict[str, Any]:
        """Enables bounded canary rollout only after passing evaluation & shadow execution."""
        if traffic_percent < 1 or traffic_percent > 25:
            raise ValueError("Canary traffic percentage must be bounded between 1% and 25%.")

        _, release = await self._get_agent_and_release(db, agent_key, candidate_version)
        if release.lifecycle_stage not in ("SHADOW", "CANARY", "PENDING_APPROVAL"):
            raise EvolutionGovernanceError(
                f"Candidate '{agent_key}@{candidate_version}' must complete SHADOW stage before CANARY rollout (current: '{release.lifecycle_stage}')."
            )

        release.canary_traffic_percent = int(traffic_percent)
        release.canary_tenant_allowlist = list(tenant_allowlist or [])
        release.lifecycle_stage = "CANARY"

        self._emit_outbox_event(
            db,
            event_type="AGENT_CANARY_CONFIGURED",
            aggregate_id=str(release.id),
            payload={
                "agent_key": agent_key,
                "candidate_version": candidate_version,
                "canary_traffic_percent": release.canary_traffic_percent,
            },
        )
        await record_audit_event_safe(
            db,
            actor=actor,
            action="AGENT_CANARY_CONFIGURED",
            resource_type="agent_release",
            resource_id=f"{agent_key}@{candidate_version}",
            metadata_json={"canary_traffic_percent": release.canary_traffic_percent},
        )
        await db.commit()

        return {
            "agent_key": agent_key,
            "candidate_version": candidate_version,
            "lifecycle_stage": release.lifecycle_stage,
            "canary_traffic_percent": release.canary_traffic_percent,
            "canary_tenant_allowlist": release.canary_tenant_allowlist,
        }

    @staticmethod
    async def resolve_canary_routing(
        db: AsyncSession,
        *,
        agent_key: str,
        routing_key: str,
        tenant_id: Optional[str] = None,
    ) -> str:
        """Deterministically selects active production or canary version for an investigation slice."""
        agent = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.agent_key == agent_key))
        ).scalar_one_or_none()
        if agent is None:
            raise EvolutionNotFoundError(f"Agent '{agent_key}' is not registered.")

        canary = (
            await db.execute(
                select(PlatformAgentReleaseRecord)
                .where(
                    PlatformAgentReleaseRecord.agent_key == agent_key,
                    PlatformAgentReleaseRecord.lifecycle_stage == "CANARY",
                    PlatformAgentReleaseRecord.canary_traffic_percent > 0,
                )
                .order_by(desc(PlatformAgentReleaseRecord.updated_at))
                .limit(1)
            )
        ).scalar_one_or_none()
        if canary is None:
            return agent.current_version

        allowlist = list(canary.canary_tenant_allowlist or [])
        if tenant_id and allowlist and tenant_id in allowlist:
            return canary.version

        bucket = int(hashlib.sha256(routing_key.encode("utf-8")).hexdigest()[:8], 16) % 100
        if bucket < int(canary.canary_traffic_percent or 0):
            return canary.version
        return agent.current_version

    async def approve_and_promote_generation(
        self,
        db: AsyncSession,
        *,
        agent_key: str,
        candidate_version: str,
        guardian_approved: bool = False,
        notes: Optional[str] = None,
        actor: Optional[User] = None,
    ) -> Dict[str, Any]:
        """
        Promotes candidate generation to PRODUCTION ONLY when:
        1. Explicit human administrator approver is present;
        2. Latest evaluation passed offline, security, and regression gates;
        3. Shadow / Canary verification completed (`SHADOW` | `CANARY` | `PENDING_APPROVAL`);
        4. Guardian release governance approval is verified.
        """
        if actor is None or (getattr(actor, "role", "") or "").lower() != "admin":
            raise EvolutionGovernanceError("Explicit human administrator approval is required to promote an agent generation.")

        agent, release = await self._get_agent_and_release(db, agent_key, candidate_version)
        if release.lifecycle_stage == "REJECTED":
            raise EvolutionGovernanceError(f"Generation '{agent_key}@{candidate_version}' was REJECTED and cannot be promoted.")
        if release.lifecycle_stage not in ("SHADOW", "CANARY", "PENDING_APPROVAL"):
            raise EvolutionGovernanceError(
                f"Generation '{agent_key}@{candidate_version}' must complete SHADOW/CANARY verification before promotion (current stage: '{release.lifecycle_stage}')."
            )

        latest_eval = (
            await db.execute(
                select(PlatformAgentEvaluationRecord)
                .where(
                    PlatformAgentEvaluationRecord.agent_key == agent_key,
                    PlatformAgentEvaluationRecord.candidate_version == candidate_version,
                )
                .order_by(desc(PlatformAgentEvaluationRecord.evaluated_at))
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest_eval is None or not (
            latest_eval.overall_passed
            and latest_eval.offline_eval_passed
            and latest_eval.security_validation_passed
            and latest_eval.regression_passed
        ):
            raise EvolutionGovernanceError(
                f"Promotion blocked: '{agent_key}@{candidate_version}' lacks passing offline/security/regression evaluation."
            )

        if guardian_approved:
            release.guardian_release_approved = True
        if not release.guardian_release_approved:
            raise EvolutionGovernanceError(
                f"Promotion blocked: Guardian release governance approval has not been granted for '{agent_key}@{candidate_version}'."
            )

        previous_prod = agent.current_version
        ver_row = (
            await db.execute(
                select(AgentVersion).where(
                    AgentVersion.agent_id == agent.id,
                    AgentVersion.version == candidate_version,
                )
            )
        ).scalar_one_or_none()
        if ver_row is not None:
            ver_row.is_approved = True
            ver_row.status = "APPROVED"
            ver_row.approved_by_snapshot = actor.email

        agent.current_version = candidate_version
        release.previous_approved_version = previous_prod
        release.rollback_target_version = previous_prod
        release.lifecycle_stage = "PRODUCTION"
        release.is_approved = True
        release.canary_traffic_percent = 0
        release.shadow_enabled = False
        release.human_approved_by_snapshot = actor.email
        release.human_approved_at = datetime.now(timezone.utc)
        if notes:
            release.notes = notes

        self._emit_outbox_event(
            db,
            event_type="AGENT_GENERATION_PROMOTED",
            aggregate_id=str(release.id),
            payload={
                "agent_key": agent_key,
                "previous_version": previous_prod,
                "new_production_version": candidate_version,
                "approved_by": actor.email,
            },
        )
        await record_audit_event_safe(
            db,
            actor=actor,
            action="AGENT_GENERATION_PROMOTED",
            resource_type="agent_release",
            resource_id=f"{agent_key}@{candidate_version}",
            metadata_json={"previous_version": previous_prod, "rollback_target": previous_prod},
        )
        await db.commit()

        return {
            "agent_key": agent_key,
            "previous_version": previous_prod,
            "current_version": agent.current_version,
            "rollback_target_version": release.rollback_target_version,
            "lifecycle_stage": release.lifecycle_stage,
            "approved_by": actor.email,
        }

    async def rollback_generation(
        self,
        db: AsyncSession,
        *,
        agent_key: str,
        target_version: Optional[str] = None,
        reason: str = "Controlled rollback due to release anomaly.",
        actor: Optional[User] = None,
        actor_label: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Controlled rollback restoring the previous approved version cleanly without dropping active work."""
        agent = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.agent_key == agent_key))
        ).scalar_one_or_none()
        if agent is None:
            raise EvolutionNotFoundError(f"Agent '{agent_key}' is not registered.")

        current_ver = agent.current_version
        current_release = (
            await db.execute(
                select(PlatformAgentReleaseRecord).where(
                    PlatformAgentReleaseRecord.agent_key == agent_key,
                    PlatformAgentReleaseRecord.version == current_ver,
                )
            )
        ).scalar_one_or_none()

        resolved_target = target_version
        if not resolved_target and current_release and current_release.rollback_target_version:
            resolved_target = current_release.rollback_target_version

        ver_query = select(AgentVersion).where(
            AgentVersion.agent_id == agent.id,
            AgentVersion.is_approved == True,
        )
        if resolved_target:
            ver_query = ver_query.where(AgentVersion.version == resolved_target)
        else:
            ver_query = ver_query.where(AgentVersion.version != current_ver).order_by(desc(AgentVersion.created_at))

        approved_target = (await db.execute(ver_query.limit(1))).scalar_one_or_none()
        if approved_target is None:
            raise EvolutionGovernanceError(
                f"No approved rollback target version available for agent '{agent_key}'."
            )

        if current_release is not None:
            current_release.lifecycle_stage = "ROLLED_BACK"
            current_release.canary_traffic_percent = 0
            current_release.shadow_enabled = False
            current_release.notes = f"Rolled back to {approved_target.version}: {reason}"

        agent.current_version = approved_target.version

        self._emit_outbox_event(
            db,
            event_type="AGENT_GENERATION_ROLLED_BACK",
            aggregate_id=str(agent.id),
            payload={
                "agent_key": agent_key,
                "rolled_back_from": current_ver,
                "restored_version": approved_target.version,
                "reason": reason,
            },
        )
        await record_audit_event_safe(
            db,
            actor=actor,
            action="AGENT_GENERATION_ROLLED_BACK",
            resource_type="agent_release",
            resource_id=agent_key,
            metadata_json={
                "from_version": current_ver,
                "to_version": approved_target.version,
                "reason": reason,
                "triggered_by": actor.email if actor else (actor_label or "guardian_service"),
            },
        )
        await db.commit()

        return {
            "agent_key": agent_key,
            "previous_version": current_ver,
            "current_version": agent.current_version,
            "lifecycle_stage": "ROLLED_BACK",
            "reason": reason,
        }

    async def get_evolution_report(self, db: AsyncSession, agent_key: str) -> Dict[str, Any]:
        agent = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.agent_key == agent_key))
        ).scalar_one_or_none()
        if agent is None:
            raise EvolutionNotFoundError(f"Agent '{agent_key}' is not registered.")

        releases = (
            await db.execute(
                select(PlatformAgentReleaseRecord)
                .where(PlatformAgentReleaseRecord.agent_key == agent_key)
                .order_by(desc(PlatformAgentReleaseRecord.created_at))
                .limit(20)
            )
        ).scalars().all()
        evaluations = (
            await db.execute(
                select(PlatformAgentEvaluationRecord)
                .where(PlatformAgentEvaluationRecord.agent_key == agent_key)
                .order_by(desc(PlatformAgentEvaluationRecord.evaluated_at))
                .limit(20)
            )
        ).scalars().all()

        return {
            "agent_key": agent.agent_key,
            "active_production_version": agent.current_version,
            "status": agent.status,
            "health_status": agent.health_status,
            "releases": [
                {
                    "release_id": str(r.id),
                    "version": r.version,
                    "generation_number": r.generation_number,
                    "previous_approved_version": r.previous_approved_version,
                    "rollback_target_version": r.rollback_target_version,
                    "lifecycle_stage": r.lifecycle_stage,
                    "shadow_enabled": r.shadow_enabled,
                    "shadow_runs_count": r.shadow_runs_count,
                    "shadow_agreement_rate": r.shadow_agreement_rate,
                    "canary_traffic_percent": r.canary_traffic_percent,
                    "is_approved": r.is_approved,
                    "guardian_release_approved": r.guardian_release_approved,
                    "human_approved_by": r.human_approved_by_snapshot,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in releases
            ],
            "evaluations": [
                {
                    "evaluation_id": str(e.id),
                    "candidate_version": e.candidate_version,
                    "baseline_version": e.baseline_version,
                    "dataset_key": e.dataset_key,
                    "accuracy": e.accuracy,
                    "precision": e.precision,
                    "recall": e.recall,
                    "false_positive_rate": e.false_positive_rate,
                    "false_negative_rate": e.false_negative_rate,
                    "evidence_grounding_score": e.evidence_grounding_score,
                    "avg_latency_ms": e.avg_latency_ms,
                    "resource_consumption_mb": e.resource_consumption_mb,
                    "security_robustness_score": e.security_robustness_score,
                    "reliability_rate": e.reliability_rate,
                    "regression_delta": e.regression_delta,
                    "overall_passed": e.overall_passed,
                    "failure_reasons": e.failure_reasons or [],
                    "evaluated_at": e.evaluated_at.isoformat() if e.evaluated_at else None,
                }
                for e in evaluations
            ],
        }


agent_evolution_service = AgentEvolutionService()
