"""
Guardian Agent Evolution Governance Engine (Phase 10)
=====================================================
Independent supervisory control for multi-generation agent evaluation,
regression blocking, release gate approval, and controlled rollback.

Non-negotiable rules (Spec Part 4.5 & Part 11 #5):
- A newer generation NEVER replaces production merely because its version is higher.
- Guardian rejects candidates failing offline accuracy, precision/recall, FPR/FNR,
  evidence grounding, latency, or adversarial security robustness criteria.
- Production promotion requires both passing evaluation gates AND explicit human approval.
- Remote execution (`AGENT_PROMOTE` / `AGENT_ROLLBACK`) strictly honors L0 lock until certified.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from guardian_app.clients.platform_client import platform_client
from guardian_app.core.policy import PolicyAuthority
from guardian_app.db.models.swarm import AgentEvaluationRecord, AgentReleaseRecord


@dataclass
class GuardianEvolutionThresholds:
    min_accuracy: float = 0.70
    min_precision: float = 0.70
    min_recall: float = 0.75
    max_false_positive_rate: float = 0.30
    max_false_negative_rate: float = 0.25
    min_evidence_grounding_score: float = 0.80
    min_security_robustness_score: float = 1.0
    max_regression_drop: float = 0.02
    max_latency_regression_ratio: float = 2.0
    max_latency_floor_ms: float = 1000.0
    max_resource_mb: float = 256.0


class EvolutionGovernor:
    """Guardian-side release governance, evaluation gating, and rollback verifier."""

    def __init__(self, thresholds: Optional[GuardianEvolutionThresholds] = None) -> None:
        self.thresholds = thresholds or GuardianEvolutionThresholds()

    async def evaluate_candidate(
        self,
        db: AsyncSession,
        *,
        agent_key: str,
        candidate_version: str,
        baseline_version: Optional[str],
        evaluation_stage: str,
        accuracy: float,
        precision: float,
        recall: float,
        false_positive_rate: float,
        false_negative_rate: float,
        evidence_grounding_score: float,
        avg_latency_ms: float,
        resource_consumption_mb: float,
        security_robustness_score: float,
        generation_number: int = 2,
        shadow_agreement_rate: float = 0.0,
        metrics_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Evaluates submitted candidate metrics against prior approved baseline and thresholds."""
        baseline_eval: Optional[AgentEvaluationRecord] = None
        if baseline_version:
            baseline_eval = (
                await db.execute(
                    select(AgentEvaluationRecord)
                    .where(
                        AgentEvaluationRecord.agent_key == agent_key,
                        AgentEvaluationRecord.candidate_version == baseline_version,
                        AgentEvaluationRecord.overall_passed == True,
                    )
                    .order_by(desc(AgentEvaluationRecord.evaluated_at))
                    .limit(1)
                )
            ).scalar_one_or_none()

        t = self.thresholds
        reasons: List[str] = []

        if accuracy < t.min_accuracy:
            reasons.append(f"Accuracy {accuracy:.3f} < {t.min_accuracy:.3f}")
        if precision < t.min_precision:
            reasons.append(f"Precision {precision:.3f} < {t.min_precision:.3f}")
        if recall < t.min_recall:
            reasons.append(f"Recall {recall:.3f} < {t.min_recall:.3f}")
        if false_positive_rate > t.max_false_positive_rate:
            reasons.append(f"FPR {false_positive_rate:.3f} > {t.max_false_positive_rate:.3f}")
        if false_negative_rate > t.max_false_negative_rate:
            reasons.append(f"FNR {false_negative_rate:.3f} > {t.max_false_negative_rate:.3f}")
        if evidence_grounding_score < t.min_evidence_grounding_score:
            reasons.append(f"Evidence grounding {evidence_grounding_score:.3f} < {t.min_evidence_grounding_score:.3f}")
        if resource_consumption_mb > t.max_resource_mb:
            reasons.append(f"Resource consumption {resource_consumption_mb:.1f}MB > {t.max_resource_mb:.1f}MB")

        security_passed = security_robustness_score >= t.min_security_robustness_score
        if not security_passed:
            reasons.append(
                f"Security robustness {security_robustness_score:.3f} < {t.min_security_robustness_score:.3f}"
            )

        regression_delta = 0.0
        regression_passed = True
        if baseline_eval is not None:
            regression_delta = round(accuracy - float(baseline_eval.accuracy or 0.0), 4)
            if regression_delta < -t.max_regression_drop:
                regression_passed = False
                reasons.append(
                    f"Accuracy regressed by {abs(regression_delta):.3f} vs approved version {baseline_version}"
                )
            max_lat = max(t.max_latency_floor_ms, float(baseline_eval.avg_latency_ms or 0.0) * t.max_latency_regression_ratio)
            if avg_latency_ms > max_lat:
                regression_passed = False
                reasons.append(f"Latency regressed ({avg_latency_ms:.1f}ms > {max_lat:.1f}ms)")
        elif metrics_payload and "regression_delta" in metrics_payload:
            regression_delta = round(float(metrics_payload["regression_delta"]), 4)
            if regression_delta < -t.max_regression_drop:
                regression_passed = False
                reasons.append(f"Reported regression delta {regression_delta:.3f} below -{t.max_regression_drop:.3f}")

        overall_passed = (len(reasons) == 0) and security_passed and regression_passed

        eval_rec = AgentEvaluationRecord(
            agent_key=agent_key,
            candidate_version=candidate_version,
            baseline_version=baseline_version,
            evaluation_stage=evaluation_stage,
            accuracy=accuracy,
            precision=precision,
            recall=recall,
            false_positive_rate=false_positive_rate,
            false_negative_rate=false_negative_rate,
            evidence_grounding_score=evidence_grounding_score,
            avg_latency_ms=avg_latency_ms,
            resource_consumption_mb=resource_consumption_mb,
            security_robustness_score=security_robustness_score,
            regression_delta=regression_delta,
            security_passed=security_passed,
            regression_passed=regression_passed,
            overall_passed=overall_passed,
            metrics_payload={**(metrics_payload or {}), "failure_reasons": reasons},
        )
        db.add(eval_rec)
        await db.flush()

        existing_rel = (
            await db.execute(
                select(AgentReleaseRecord)
                .where(
                    AgentReleaseRecord.agent_key == agent_key,
                    AgentReleaseRecord.version == candidate_version,
                )
                .order_by(desc(AgentReleaseRecord.created_at))
                .limit(1)
            )
        ).scalar_one_or_none()

        stage = "REGRESSION_TEST" if overall_passed else "REJECTED"
        note = "Guardian evaluation gates passed; awaiting shadow/canary and human approval." if overall_passed else "; ".join(reasons)
        if existing_rel is None:
            db.add(
                AgentReleaseRecord(
                    agent_key=agent_key,
                    version=candidate_version,
                    generation_number=generation_number,
                    previous_version=baseline_version,
                    rollback_target_version=baseline_version,
                    release_stage=stage,
                    shadow_agreement_rate=shadow_agreement_rate,
                    canary_percent=0,
                    is_approved=False,
                    evaluation_record_id=eval_rec.id,
                    notes=note,
                )
            )
        else:
            # Never auto-approve even if version string is higher
            existing_rel.release_stage = stage
            existing_rel.is_approved = False
            existing_rel.shadow_agreement_rate = shadow_agreement_rate or existing_rel.shadow_agreement_rate
            existing_rel.evaluation_record_id = eval_rec.id
            existing_rel.notes = note

        await db.commit()
        return {
            "evaluation_id": str(eval_rec.id),
            "agent_key": agent_key,
            "candidate_version": candidate_version,
            "baseline_version": baseline_version,
            "security_passed": security_passed,
            "regression_passed": regression_passed,
            "overall_passed": overall_passed,
            "regression_delta": regression_delta,
            "release_stage": stage,
            "failure_reasons": reasons,
        }

    async def approve_release(
        self,
        db: AsyncSession,
        *,
        agent_key: str,
        candidate_version: str,
        admin_email: str,
        execute_remote: bool = False,
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Records explicit human-approved Guardian release clearance.
        If `execute_remote=True`, dispatches `AGENT_PROMOTE` only after L2 certification.
        """
        if not admin_email or "@" not in admin_email:
            raise PermissionError("Valid human administrator identity snapshot is required for release approval.")

        latest_eval = (
            await db.execute(
                select(AgentEvaluationRecord)
                .where(
                    AgentEvaluationRecord.agent_key == agent_key,
                    AgentEvaluationRecord.candidate_version == candidate_version,
                )
                .order_by(desc(AgentEvaluationRecord.evaluated_at))
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest_eval is None or not (
            latest_eval.overall_passed and latest_eval.security_passed and latest_eval.regression_passed
        ):
            raise ValueError(
                f"Guardian release blocked: '{agent_key}@{candidate_version}' has not passed evaluation, security, and regression gates."
            )

        rel = (
            await db.execute(
                select(AgentReleaseRecord)
                .where(
                    AgentReleaseRecord.agent_key == agent_key,
                    AgentReleaseRecord.version == candidate_version,
                )
                .order_by(desc(AgentReleaseRecord.created_at))
                .limit(1)
            )
        ).scalar_one_or_none()
        if rel is not None and rel.release_stage == "REJECTED":
            raise ValueError(f"Release '{agent_key}@{candidate_version}' is in REJECTED state.")

        now_utc = datetime.now(timezone.utc)
        if rel is None:
            rel = AgentReleaseRecord(
                agent_key=agent_key,
                version=candidate_version,
                previous_version=latest_eval.baseline_version,
                rollback_target_version=latest_eval.baseline_version,
                release_stage="PENDING_APPROVAL",
                is_approved=True,
                approved_by_snapshot=admin_email,
                human_approved_at=now_utc,
                evaluation_record_id=latest_eval.id,
                notes=notes or "Guardian governance approval granted.",
            )
            db.add(rel)
        else:
            rel.release_stage = "PENDING_APPROVAL"
            rel.is_approved = True
            rel.approved_by_snapshot = admin_email
            rel.human_approved_at = now_utc
            if notes:
                rel.notes = notes

        bridge_result = None
        if execute_remote:
            PolicyAuthority.enforce_certification("L2")
            bridge_result = await platform_client.invoke_bridge_action(
                "AGENT_PROMOTE",
                plan_id=f"promote-{agent_key}-{uuid.uuid4().hex[:8]}",
                parameters={
                    "agent_key": agent_key,
                    "candidate_version": candidate_version,
                    "approved_by": admin_email,
                    "idempotency_key": f"agent-promote-{agent_key}-{candidate_version}",
                },
            )
            rel.release_stage = "PRODUCTION"
            rel.canary_percent = 0

        await db.commit()
        return {
            "agent_key": agent_key,
            "candidate_version": candidate_version,
            "release_stage": rel.release_stage,
            "guardian_approved": True,
            "approved_by": admin_email,
            "remote_executed": bool(bridge_result),
            "bridge_result": bridge_result,
        }

    async def rollback_agent_version(
        self,
        db: AsyncSession,
        *,
        agent_key: str,
        target_version: Optional[str],
        reason: str,
        admin_email: str,
        execute_remote: bool = False,
    ) -> Dict[str, Any]:
        """Records rollback governance decision and optionally invokes L2-certified AGENT_ROLLBACK."""
        latest_rel = (
            await db.execute(
                select(AgentReleaseRecord)
                .where(AgentReleaseRecord.agent_key == agent_key)
                .order_by(desc(AgentReleaseRecord.created_at))
                .limit(1)
            )
        ).scalar_one_or_none()
        resolved_target = target_version or (latest_rel.rollback_target_version if latest_rel else None)

        bridge_result = None
        status_label = "RECOMMENDED_ROLLBACK"
        if execute_remote:
            PolicyAuthority.enforce_certification("L2")
            bridge_result = await platform_client.invoke_bridge_action(
                "AGENT_ROLLBACK",
                plan_id=f"rollback-agent-{agent_key}-{uuid.uuid4().hex[:8]}",
                parameters={
                    "agent_key": agent_key,
                    "target_version": resolved_target or "",
                    "reason": reason,
                    "approved_by": admin_email,
                    "idempotency_key": f"agent-rollback-{agent_key}-{uuid.uuid4().hex[:8]}",
                },
            )
            status_label = "ROLLED_BACK"
            resolved_target = str(bridge_result.get("current_version") or resolved_target or "")

        prev_ver = latest_rel.version if latest_rel else None
        db.add(
            AgentReleaseRecord(
                agent_key=agent_key,
                version=resolved_target or (prev_ver or "1.0.0"),
                previous_version=prev_ver,
                release_stage=status_label,
                is_approved=True,
                approved_by_snapshot=admin_email,
                rollback_target_version=resolved_target,
                notes=reason,
            )
        )
        await db.commit()
        return {
            "agent_key": agent_key,
            "previous_version": prev_ver,
            "rollback_target_version": resolved_target,
            "status": status_label,
            "remote_executed": bool(bridge_result),
            "bridge_result": bridge_result,
        }


_evolution_governor = EvolutionGovernor()


def get_evolution_governor() -> EvolutionGovernor:
    return _evolution_governor
