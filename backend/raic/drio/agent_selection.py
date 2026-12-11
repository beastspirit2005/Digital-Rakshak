"""
Module C — DR-IO Agent Selection Engine & Deterministic Policy Validator
========================================================================
Consults the Phase 2 Agent & Swarm Registries, evaluates agents on
compatibility, availability, reliability, latency, cost, and permissions,
and applies a non-bypassable deterministic PlanPolicyValidator before execution.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from core.case_access import is_financial_case
from domain.models.registry import InvestigationPlan
from domain.services.registry_service import (
    CANONICAL_AGENTS,
    CANONICAL_SWARMS,
    RegistryService,
)
from raic.drio.schemas import (
    InvestigationObjective,
    PlannedTaskSpec,
    PolicyValidationResult,
    StructuredCaseContext,
)

logger = logging.getLogger(__name__)

_COST_ORDER = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}
_HEALTH_BONUS = {"HEALTHY": 1.0, "DEGRADED": 0.45, "UNKNOWN": 0.6}
_DISALLOWED_HEALTH = {"OFFLINE", "UNHEALTHY", "ISOLATED"}
_FORBIDDEN_TASK_PREFIXES = ("admin:", "db:raw", "privilege:", "guardian:override", "retaliate")
MAX_TASKS_PER_PLAN = 18


def resolve_authorized_permissions(
    actor: Optional[Any],
    case: Optional[Any],
    *,
    explicit_permissions: Optional[Sequence[str]] = None,
) -> List[str]:
    """
    Deterministically computes allowed agent data scopes from institutional RBAC.
    Never lets an agent or LLM grant itself permissions.
    """
    if explicit_permissions is not None:
        return list(dict.fromkeys(explicit_permissions))

    role = (getattr(actor, "role", None) or "system").lower() if actor is not None else "system"
    financial = is_financial_case(case) if case is not None else True

    if role in ("admin", "system"):
        perms = [
            "case:read",
            "evidence:read",
            "evidence:verify",
            "intelligence:correlate",
            "knowledge:read",
            "spatial:read",
            "graph:read",
        ]
        if financial:
            perms.append("transaction:read")
        return perms

    if role in ("police", "cyber_cell"):
        perms = [
            "case:read",
            "evidence:read",
            "evidence:verify",
            "intelligence:correlate",
            "knowledge:read",
            "spatial:read",
            "graph:read",
        ]
        if financial:
            perms.append("transaction:read")
        return perms

    if role in ("banker", "bank_employee"):
        return [
            "case:read",
            "transaction:read",
            "evidence:read",
            "knowledge:read",
        ]

    # Citizen or unprivileged fallback: cannot invoke internal investigative tools directly
    return []


def _build_in_memory_snapshot() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Fallback read-only catalog mirror if operating in DB-less unit context."""
    agents: List[Dict[str, Any]] = []
    for item in CANONICAL_AGENTS:
        agents.append(
            {
                "agent_key": item["agent_key"],
                "version": item.get("version", "1.0.0"),
                "is_active": True,
                "required_permissions": list(item.get("required_permissions", [])),
                "capabilities": list(item.get("capabilities", [])),
                "health": {
                    "health_status": "HEALTHY",
                    "availability": True,
                    "success_rate": 1.0,
                    "failure_rate": 0.0,
                    "avg_latency_ms": 120.0,
                    "security_status": "CLEAN",
                },
            }
        )
    swarms: List[Dict[str, Any]] = []
    for s in CANONICAL_SWARMS:
        swarms.append(
            {
                "swarm_key": s["swarm_key"],
                "execution_mode": "ACTIVE",
                "health_status": "HEALTHY",
                "members": [
                    {
                        "agent_key": ak,
                        "role_in_swarm": role,
                        "is_required": req,
                        "execution_order": order,
                    }
                    for ak, role, req, order in s["members"]
                ],
            }
        )
    return agents, swarms


def _build_input_payload(
    context: StructuredCaseContext,
    objective: InvestigationObjective,
    selected_agent_key: str,
) -> Dict[str, Any]:
    """Shapes payload to match each canonical agent adapter's `IAgent` contract."""
    first_image = next(
        (ev for ev in context.available_evidence if ev.evidence_type == "IMAGE" and ev.file_path),
        None,
    )
    first_audio = next(
        (ev for ev in context.available_evidence if ev.evidence_type == "AUDIO" and ev.file_path),
        None,
    )
    first_verified_ev = next((ev for ev in context.available_evidence if ev.sha256), None)
    primary_ev = first_verified_ev or (context.available_evidence[0] if context.available_evidence else None)
    fallback_ev_ref = f"case:{context.case_id}"

    base_meta: Dict[str, Any] = {
        "case_id": context.case_id,
        "case_number": context.case_number,
        "fraud_category": context.fraud_category,
        "objective_id": objective.objective_id,
        "task_type": objective.task_type,
        "user_role": context.raw_metadata.get("user_role", "citizen"),
        "user_id": context.raw_metadata.get("user_id", "unknown"),
        "is_burst_attack": context.raw_metadata.get("is_burst_attack", False),
        "latitude": context.location_metadata.get("latitude"),
        "longitude": context.location_metadata.get("longitude"),
        "report_type": context.raw_metadata.get("scam_type_code") or context.fraud_category,
        "extracted_entities": context.extracted_entities,
        "narrative": context.narrative,
    }

    if selected_agent_key == "transaction_agent":
        txn_data = context.synthesized_transaction or {
            "transaction_id": f"CASE-{context.case_number}",
            "amount": float(context.estimated_loss_inr or 0.0),
            "account_id": f"victim:{context.case_id}",
            "beneficiary_id": "unknown-beneficiary",
            "channel": "UPI",
            "synthesized_from_complaint": True,
        }
        return {
            "case_id": context.case_id,
            "evidence_id": primary_ev.evidence_id if primary_ev else fallback_ev_ref,
            "content_type": "application/json",
            "raw_data": json.dumps(txn_data),
            "metadata": {
                **base_meta,
                "transaction": txn_data,
                "synthesized": bool(txn_data.get("synthesized_from_complaint")),
            },
        }

    if selected_agent_key == "vision_agent" and first_image and first_image.file_path:
        return {
            "case_id": context.case_id,
            "evidence_id": first_image.evidence_id,
            "content_type": first_image.mime_type or "image/png",
            "raw_data": first_image.file_path,
            "metadata": {**base_meta, "sha256": first_image.sha256, "analyze_type": "scam"},
        }

    if selected_agent_key == "voice_agent" and first_audio and first_audio.file_path:
        return {
            "case_id": context.case_id,
            "evidence_id": first_audio.evidence_id,
            "content_type": first_audio.mime_type or "audio/wav",
            "raw_data": first_audio.file_path,
            "metadata": {**base_meta, "sha256": first_audio.sha256},
        }

    if selected_agent_key == "evidence_agent":
        ev_id = primary_ev.evidence_id if primary_ev else fallback_ev_ref
        ev_text = (
            (primary_ev.content_text if primary_ev else None)
            or (primary_ev.file_path if primary_ev else None)
            or context.narrative
        )
        ev_meta = {**base_meta, "file_path": primary_ev.file_path if primary_ev else None}
        if primary_ev and primary_ev.sha256:
            ev_meta["sha256"] = primary_ev.sha256
            ev_meta["sha256_verified"] = True
        return {
            "case_id": context.case_id,
            "evidence_id": ev_id,
            "content_type": (primary_ev.mime_type if primary_ev else None) or "text/plain",
            "raw_data": ev_text,
            "metadata": ev_meta,
        }

    if selected_agent_key == "cluster_agent":
        base_meta["connected_cases"] = [
            {
                "case_id": context.case_id,
                "case_number": context.case_number,
                "narrative": context.narrative,
                "entities": context.extracted_entities,
            }
        ]

    return {
        "case_id": context.case_id,
        "evidence_id": primary_ev.evidence_id if primary_ev else fallback_ev_ref,
        "content_type": "text/plain",
        "raw_data": context.narrative or f"Case {context.case_number} ({context.fraud_category})",
        "metadata": base_meta,
    }


class AgentSelectionEngine:
    """
    Consults RegistryService (DB-backed Agent & Swarm registries) to match each
    InvestigationObjective with the best available, authorized specialist agent.
    """

    async def select_agents(
        self,
        db: Optional[AsyncSession],
        *,
        context: StructuredCaseContext,
        objectives: Sequence[InvestigationObjective],
        caller_permissions: Sequence[str],
        max_cost_tier: str = "HIGH",
        actor: Optional[Any] = None,
    ) -> Tuple[List[PlannedTaskSpec], List[Dict[str, Any]]]:
        """
        Returns (selected_tasks, unfulfilled_objectives).
        Evaluates task relevance, compatibility, availability, health,
        reliability, latency, cost, and permissions.
        """
        if db is not None:
            agents = await RegistryService.list_agents(db)
            if not agents:
                await RegistryService.bootstrap_canonical_catalog(db, actor=actor)
                agents = await RegistryService.list_agents(db)
            swarms = await RegistryService.list_swarms(db)
        else:
            agents, swarms = _build_in_memory_snapshot()

        swarm_by_key: Dict[str, Dict[str, Any]] = {s["swarm_key"]: s for s in swarms}
        isolated_agents: Set[str] = set()
        for sw in swarms:
            if sw.get("execution_mode") == "ISOLATED":
                # Track agents whose only swarm is isolated, or penalize preferred isolated swarms
                pass

        # Identify which active/standby swarms contain each agent
        eligible_swarms_for_agent: Dict[str, List[str]] = {}
        for sw in swarms:
            if sw.get("execution_mode") in ("ACTIVE", "STANDBY") and sw.get("health_status") not in _DISALLOWED_HEALTH:
                for mem in sw.get("members", []):
                    eligible_swarms_for_agent.setdefault(mem["agent_key"], []).append(sw["swarm_key"])

        caller_perm_set = set(caller_permissions)
        max_cost_rank = _COST_ORDER.get(max_cost_tier.upper(), 3)

        selected: List[PlannedTaskSpec] = []
        skipped: List[Dict[str, Any]] = []
        seen_agent_task_pairs: Set[Tuple[str, str]] = set()

        for obj in sorted(objectives, key=lambda o: o.priority):
            candidates: List[Tuple[float, PlannedTaskSpec]] = []

            for agent in agents:
                if not agent.get("is_active", True):
                    continue

                health = agent.get("health") or {}
                health_status = str(health.get("health_status") or "UNKNOWN").upper()
                if health_status in _DISALLOWED_HEALTH or not health.get("availability", True):
                    continue

                if str(health.get("security_status") or "CLEAN").upper() in ("COMPROMISED", "BLOCKED"):
                    continue

                req_perms = set(agent.get("required_permissions") or [])
                if not req_perms.issubset(caller_perm_set):
                    continue

                for cap in agent.get("capabilities") or []:
                    if obj.task_type not in (cap.get("supported_tasks") or []):
                        continue

                    cost_tier = str(cap.get("cost_tier") or "LOW").upper()
                    if _COST_ORDER.get(cost_tier, 2) > max_cost_rank:
                        continue

                    if obj.required_evidence_type:
                        ev_types = cap.get("supported_evidence_types") or []
                        req_prefix = obj.required_evidence_type.split("/")[0]
                        if ev_types and not any(
                            t == obj.required_evidence_type or t.startswith(req_prefix)
                            for t in ev_types
                        ):
                            continue

                    # Resolve eligible non-isolated swarm
                    chosen_swarm = obj.preferred_swarm_key
                    if chosen_swarm:
                        sw_info = swarm_by_key.get(chosen_swarm)
                        if sw_info and sw_info.get("execution_mode") == "ISOLATED":
                            alt_swarms = eligible_swarms_for_agent.get(agent["agent_key"], [])
                            chosen_swarm = alt_swarms[0] if alt_swarms else chosen_swarm
                    else:
                        alt_swarms = eligible_swarms_for_agent.get(agent["agent_key"], [])
                        chosen_swarm = alt_swarms[0] if alt_swarms else None

                    # Weighted selection score
                    success_rate = float(health.get("success_rate") or 1.0)
                    failure_rate = float(health.get("failure_rate") or 0.0)
                    latency_ms = int(cap.get("expected_latency_ms") or health.get("avg_latency_ms") or 500)
                    latency_score = max(0.0, 1.0 - min(latency_ms, 5000) / 5000.0)
                    cost_score = {1: 1.0, 2: 0.7, 3: 0.4}.get(_COST_ORDER.get(cost_tier, 2), 0.7)
                    swarm_bonus = (
                        1.0
                        if chosen_swarm
                        and any(
                            m["agent_key"] == agent["agent_key"]
                            for m in swarm_by_key.get(chosen_swarm, {}).get("members", [])
                        )
                        else 0.6
                    )
                    score = round(
                        0.35 * success_rate * (1.0 - failure_rate)
                        + 0.25 * _HEALTH_BONUS.get(health_status, 0.5)
                        + 0.20 * latency_score
                        + 0.10 * cost_score
                        + 0.10 * swarm_bonus,
                        4,
                    )

                    spec = PlannedTaskSpec(
                        objective_id=obj.objective_id,
                        task_type=obj.task_type,
                        agent_key=agent["agent_key"],
                        agent_version=str(agent.get("version") or "1.0.0"),
                        swarm_key=chosen_swarm,
                        required_permissions=sorted(req_perms),
                        selection_score=min(1.0, max(0.0, score)),
                        expected_latency_ms=latency_ms,
                        cost_tier=cost_tier,
                        depends_on_objectives=list(obj.depends_on_objectives),
                        is_idempotent=obj.is_idempotent,
                        input_payload=_build_input_payload(context, obj, agent["agent_key"]),
                        selection_rationale=(
                            f"Selected '{agent['agent_key']}' for '{obj.task_type}' "
                            f"(health={health_status}, score={score:.2f}, swarm={chosen_swarm})."
                        ),
                    )
                    candidates.append((score, spec))

            if not candidates:
                skipped.append(
                    {
                        "objective_id": obj.objective_id,
                        "task_type": obj.task_type,
                        "reason": "No healthy, permission-compatible agent matched capability requirements.",
                    }
                )
                continue

            candidates.sort(key=lambda item: item[0], reverse=True)
            chosen_spec = candidates[0][1]
            pair = (chosen_spec.agent_key, chosen_spec.task_type)
            if pair not in seen_agent_task_pairs:
                seen_agent_task_pairs.add(pair)
                selected.append(chosen_spec)

        return selected, skipped


class PlanPolicyValidator:
    """
    Deterministic Policy Gate enforcing Part 2.2 C, Part 2.4 & Part 11:
    - Validates caller permissions (zero self-granted privileges)
    - Blocks ISOLATED swarms or UNHEALTHY/OFFLINE agents
    - Enforces cross-case scope lock (`case_id` cannot mismatch)
    - Detects cyclic objective dependencies
    - Bounds total task count
    """

    def validate_and_persist(
        self,
        *,
        case_id: str,
        fraud_category: str,
        context: StructuredCaseContext,
        objectives: Sequence[InvestigationObjective],
        proposed_tasks: Sequence[PlannedTaskSpec],
        authorized_permissions: Sequence[str],
        registered_agents: Sequence[Dict[str, Any]],
        swarms: Sequence[Dict[str, Any]],
    ) -> PolicyValidationResult:
        perm_set = set(authorized_permissions)
        agent_map = {a["agent_key"]: a for a in registered_agents}
        swarm_map = {s["swarm_key"]: s for s in swarms}

        approved: List[PlannedTaskSpec] = []
        rejected: List[Dict[str, Any]] = []
        violations: List[str] = []

        if len(proposed_tasks) > MAX_TASKS_PER_PLAN:
            violations.append(
                f"Plan task count ({len(proposed_tasks)}) exceeds MAX_TASKS_PER_PLAN={MAX_TASKS_PER_PLAN}."
            )

        for spec in proposed_tasks[:MAX_TASKS_PER_PLAN]:
            task_reasons: List[str] = []

            # 1. Forbidden task guard
            lowered_task = spec.task_type.lower()
            if any(lowered_task.startswith(p) for p in _FORBIDDEN_TASK_PREFIXES):
                task_reasons.append(f"Forbidden task type '{spec.task_type}'.")

            # 2. Agent existence, activity, health
            agent_rec = agent_map.get(spec.agent_key)
            if not agent_rec:
                task_reasons.append(f"Agent '{spec.agent_key}' is not registered.")
            else:
                if not agent_rec.get("is_active", True):
                    task_reasons.append(f"Agent '{spec.agent_key}' is inactive.")
                health = agent_rec.get("health") or {}
                h_stat = str(health.get("health_status") or "HEALTHY").upper()
                if h_stat in _DISALLOWED_HEALTH or not health.get("availability", True):
                    task_reasons.append(f"Agent '{spec.agent_key}' unavailable (health={h_stat}).")

                # Verify task cannot ask for FEWER permissions than agent requires
                actual_req_perms = set(agent_rec.get("required_permissions") or [])
                if not actual_req_perms.issubset(perm_set):
                    missing = sorted(actual_req_perms - perm_set)
                    task_reasons.append(
                        f"Caller lacks required permissions {missing} for agent '{spec.agent_key}'."
                    )

            # 3. Caller vs requested task permissions
            if not set(spec.required_permissions).issubset(perm_set):
                missing = sorted(set(spec.required_permissions) - perm_set)
                task_reasons.append(f"Unauthorized permission claim {missing} in task '{spec.objective_id}'.")

            # 4. Swarm mode isolation check
            if spec.swarm_key:
                sw = swarm_map.get(spec.swarm_key)
                if sw and sw.get("execution_mode") == "ISOLATED":
                    task_reasons.append(f"Target swarm '{spec.swarm_key}' is ISOLATED by Guardian.")

            # 5. Cross-case scope lock
            payload_case_id = str((spec.input_payload or {}).get("case_id") or case_id)
            if payload_case_id != str(case_id):
                task_reasons.append(
                    f"Cross-case scope violation: payload case_id={payload_case_id} != {case_id}."
                )

            if task_reasons:
                violations.extend(task_reasons)
                rejected.append(
                    {
                        "objective_id": spec.objective_id,
                        "agent_key": spec.agent_key,
                        "task_type": spec.task_type,
                        "reasons": task_reasons,
                    }
                )
            else:
                approved.append(spec)

        # 6. DAG cycle detection across approved tasks
        approved_ids = {t.objective_id for t in approved}
        deps_map: Dict[str, List[str]] = {
            t.objective_id: [d for d in t.depends_on_objectives if d in approved_ids]
            for t in approved
        }
        if self._has_cycle(deps_map):
            violations.append("Cyclic dependency detected in investigation objective graph.")
            return PolicyValidationResult(
                approved=False,
                status="REJECTED",
                approved_tasks=[],
                rejected_tasks=[{"reason": "Cycle in task DAG"}],
                violations=violations,
            )

        if not approved:
            status = "REJECTED"
            ok = False
        elif rejected or violations:
            status = "PARTIAL_REJECTED"
            ok = True
        else:
            status = "APPROVED"
            ok = True

        return PolicyValidationResult(
            approved=ok,
            status=status,
            approved_tasks=approved,
            rejected_tasks=rejected,
            violations=violations,
        )

    @staticmethod
    def _has_cycle(graph: Dict[str, List[str]]) -> bool:
        visiting: Set[str] = set()
        visited: Set[str] = set()

        def dfs(node: str) -> bool:
            if node in visiting:
                return True
            if node in visited:
                return False
            visiting.add(node)
            for dep in graph.get(node, []):
                if dfs(dep):
                    return True
            visiting.remove(node)
            visited.add(node)
            return False

        return any(dfs(n) for n in graph)

    @staticmethod
    async def persist_plan(
        db: Optional[AsyncSession],
        *,
        case_uuid: uuid.UUID,
        correlation_id: str,
        context: StructuredCaseContext,
        objectives: Sequence[InvestigationObjective],
        validation: PolicyValidationResult,
        actor: Optional[Any] = None,
    ) -> InvestigationPlan:
        """Creates durable InvestigationPlan record in PostgreSQL."""
        plan = InvestigationPlan(
            id=uuid.uuid4(),
            case_id=case_uuid,
            correlation_id=correlation_id,
            fraud_category=context.fraud_category,
            objectives=[o.model_dump() for o in objectives],
            structured_context=context.model_dump(exclude={"synthesized_transaction"}),
            selected_agents=[
                {
                    "objective_id": t.objective_id,
                    "agent_key": t.agent_key,
                    "agent_version": t.agent_version,
                    "task_type": t.task_type,
                    "swarm_key": t.swarm_key,
                    "selection_score": t.selection_score,
                }
                for t in validation.approved_tasks
            ],
            policy_validation_status=validation.status,
            policy_violations=validation.violations + [r for r in validation.rejected_tasks],
            status="APPROVED" if validation.approved else "REJECTED",
            created_by=getattr(actor, "id", None) if actor is not None else None,
        )
        if db is not None:
            db.add(plan)
            await db.flush()
        return plan
