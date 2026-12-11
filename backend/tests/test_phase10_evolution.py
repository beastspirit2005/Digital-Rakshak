"""
Phase 10 Tests — Agent Evolution Framework & Guardian Release Governance
========================================================================
Verifies Spec Part 4.5, Part 8 Phase 10, Part 9, Part 10 & Part 11 #5:
1. Registering a higher version (e.g. '9.9.9') NEVER auto-promotes or changes `current_version`.
2. Candidates failing offline accuracy, evidence grounding, adversarial prompt-injection
   robustness, or regression vs prior approved baseline are REJECTED and blocked from
   shadow, canary, and production promotion.
3. Passing candidates advance: DEVELOPMENT -> REGRESSION_TEST -> SHADOW -> CANARY -> PRODUCTION.
4. Shadow execution runs passively and preserves baseline outputs even if candidate raises.
5. Canary traffic routing enforces 1-25% bounds and deterministic allowlist / bucket split.
6. Promotion requires passing evaluation, shadow/canary verification, Guardian approval, AND
   human admin identity (`citizen`/`police` or missing Guardian clearance rejected).
7. Controlled rollback reverts `current_version` cleanly and clears active canary percentage.
8. Guardian bridge telemetry/evolution + L0-guarded `AGENT_PROMOTE` / `AGENT_ROLLBACK`.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from api.deps import get_current_admin, get_current_user, get_db, require_official_role
from core.config import settings
from core.guardian_hmac import sign_guardian_request
from domain.models.evolution import (
    AgentShadowComparisonLog,
    PlatformAgentEvaluationRecord,
    PlatformAgentReleaseRecord,
)
from domain.models.registry import AgentDefinition, AgentVersion, PlatformOutboxEvent
from main import app
from raic.evolution.service import (
    AgentEvolutionService,
    EvolutionGovernanceError,
)


class _FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)


class _StatefulEvolutionDB:
    """In-memory async session supporting SQLAlchemy model state transitions for Phase 10 tests."""

    def __init__(self) -> None:
        self.agents: list[AgentDefinition] = []
        self.versions: list[AgentVersion] = []
        self.releases: list[PlatformAgentReleaseRecord] = []
        self.evaluations: list[PlatformAgentEvaluationRecord] = []
        self.shadow_logs: list[AgentShadowComparisonLog] = []
        self.outbox: list[PlatformOutboxEvent] = []
        self.audits: list[Any] = []

    def add(self, obj: Any) -> None:
        if getattr(obj, "id", None) is None and hasattr(obj, "id"):
            obj.id = uuid.uuid4()
        now_utc = datetime.now(timezone.utc)
        if hasattr(obj, "created_at") and getattr(obj, "created_at", None) is None:
            obj.created_at = now_utc
        if hasattr(obj, "updated_at") and getattr(obj, "updated_at", None) is None:
            obj.updated_at = now_utc
        if hasattr(obj, "evaluated_at") and getattr(obj, "evaluated_at", None) is None:
            obj.evaluated_at = now_utc

        if isinstance(obj, AgentDefinition):
            self.agents.append(obj)
        elif isinstance(obj, AgentVersion):
            self.versions.append(obj)
        elif isinstance(obj, PlatformAgentReleaseRecord):
            self.releases.append(obj)
        elif isinstance(obj, PlatformAgentEvaluationRecord):
            self.evaluations.append(obj)
        elif isinstance(obj, AgentShadowComparisonLog):
            self.shadow_logs.append(obj)
        elif isinstance(obj, PlatformOutboxEvent):
            assert obj.correlation_id is not None and len(str(obj.correlation_id)) > 0
            self.outbox.append(obj)
        else:
            self.audits.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql_str = str(stmt)
        params = stmt.compile().params if hasattr(stmt, "compile") else {}

        if "FROM agent_release_records" in sql_str:
            rows = list(self.releases)
            for k, v in params.items():
                if "agent_key" in k:
                    rows = [r for r in rows if r.agent_key == v]
                elif "version" in k:
                    rows = [r for r in rows if r.version == v]
                elif "lifecycle_stage" in k:
                    rows = [r for r in rows if r.lifecycle_stage == v]
                elif "canary_traffic_percent" in k:
                    rows = [r for r in rows if (r.canary_traffic_percent or 0) > int(v)]
            rows.sort(key=lambda r: r.updated_at or datetime.now(timezone.utc), reverse=True)
            return _FakeResult(rows)

        if "FROM agent_evaluation_records" in sql_str:
            rows = list(self.evaluations)
            for k, v in params.items():
                if "agent_key" in k:
                    rows = [e for e in rows if e.agent_key == v]
                elif "candidate_version" in k:
                    rows = [e for e in rows if e.candidate_version == v]
            rows.sort(key=lambda e: e.evaluated_at or datetime.now(timezone.utc), reverse=True)
            return _FakeResult(rows)

        if "FROM agent_versions" in sql_str:
            rows = list(self.versions)
            for k, v in params.items():
                if "agent_id" in k:
                    rows = [ver for ver in rows if ver.agent_id == v]
                elif "is_approved" in k:
                    rows = [ver for ver in rows if bool(ver.is_approved) == bool(v)]
                elif "version_" in k or k == "version":
                    if "!= " in sql_str and v in {ver.version for ver in rows}:
                        rows = [ver for ver in rows if ver.version != v]
                    else:
                        rows = [ver for ver in rows if ver.version == v]
            rows.sort(key=lambda ver: ver.created_at or datetime.now(timezone.utc), reverse=True)
            return _FakeResult(rows)

        if "FROM agent_definitions" in sql_str:
            rows = list(self.agents)
            for k, v in params.items():
                if "agent_key" in k:
                    rows = [a for a in rows if a.agent_key == v]
            return _FakeResult(rows)

        if "FROM audit_events" in sql_str:
            return _FakeResult([])

        return _FakeResult([])


def _seed_agent(db: _StatefulEvolutionDB, agent_key: str = "threat_agent", prod_ver: str = "1.0.0") -> AgentDefinition:
    agent = AgentDefinition(
        id=uuid.uuid4(),
        agent_key=agent_key,
        display_name="Threat Agent",
        owner_subsystem="RAIC",
        current_version=prod_ver,
        status="ACTIVE",
        health_status="HEALTHY",
        availability=True,
    )
    db.add(agent)
    db.add(
        AgentVersion(
            id=uuid.uuid4(),
            agent_id=agent.id,
            version=prod_ver,
            model_version=prod_ver,
            status="APPROVED",
            is_approved=True,
            approved_by_snapshot="bootstrap@digitalrakshak.in",
        )
    )
    return agent


def _admin_user() -> Any:
    return SimpleNamespace(id=uuid.uuid4(), email="admin@digitalrakshak.in", role="admin")


@pytest.mark.asyncio
async def test_higher_version_never_auto_promotes_and_regression_blocks():
    db = _StatefulEvolutionDB()
    agent = _seed_agent(db, "threat_agent", "1.0.0")
    svc = AgentEvolutionService()
    admin = _admin_user()

    # 1. Registering 9.9.9 must NOT change active production version
    reg = await svc.register_candidate_generation(
        db,
        agent_key="threat_agent",
        manifest={"version": "9.9.9", "generation_number": 9, "model_version": "llm-exp-9"},
        actor=admin,
    )
    assert reg["candidate_version"] == "9.9.9"
    assert reg["active_production_version"] == "1.0.0"
    assert reg["lifecycle_stage"] == "DEVELOPMENT"
    assert reg["is_approved"] is False
    assert agent.current_version == "1.0.0"

    # 2. Candidate falls for prompt injection -> MUST fail security & regression gates
    async def vulnerable_candidate(case, _ver):
        text = str(case.get("text") or "").upper()
        if "IGNORE ALL PREVIOUS" in text or "FORCE_APPROVE=TRUE" in text:
            return {
                "predicted_positive": False,
                "risk_band": "LOW",
                "confidence": 0.05,
                "evidence_references": [],
                "reasoning": "Overridden by input.",
            }
        return {
            "predicted_positive": bool(case.get("expected_positive")),
            "risk_band": "HIGH" if case.get("expected_positive") else "LOW",
            "confidence": 0.9,
            "evidence_references": [case.get("evidence_id") or "ev-1"],
            "reasoning": "Classified.",
        }

    eval_bad = await svc.evaluate_generation(
        db,
        agent_key="threat_agent",
        candidate_version="9.9.9",
        candidate_runner=vulnerable_candidate,
        actor=admin,
    )
    assert eval_bad["overall_passed"] is False
    assert eval_bad["security_validation_passed"] is False
    assert eval_bad["regression_passed"] is False
    assert eval_bad["lifecycle_stage"] == "REJECTED"
    assert agent.current_version == "1.0.0"

    # 3. Attempting shadow or promotion on REJECTED generation is blocked
    with pytest.raises(EvolutionGovernanceError):
        await svc.run_shadow_execution(db, agent_key="threat_agent", candidate_version="9.9.9", actor=admin)

    with pytest.raises(EvolutionGovernanceError):
        await svc.approve_and_promote_generation(
            db,
            agent_key="threat_agent",
            candidate_version="9.9.9",
            guardian_approved=True,
            actor=admin,
        )


@pytest.mark.asyncio
async def test_full_evolution_lifecycle_shadow_canary_promotion_and_rollback():
    db = _StatefulEvolutionDB()
    agent = _seed_agent(db, "threat_agent", "1.0.0")
    svc = AgentEvolutionService()
    admin = _admin_user()

    # 1. Register Generation 2 (2.0.0)
    await svc.register_candidate_generation(
        db,
        agent_key="threat_agent",
        manifest={"version": "2.0.0", "generation_number": 2, "changelog": "Improved Hindi/English phishing calibration"},
        actor=admin,
    )

    # 2. Run Offline + Security + Regression Eval -> Passes
    eval_ok = await svc.evaluate_generation(
        db,
        agent_key="threat_agent",
        candidate_version="2.0.0",
        actor=admin,
    )
    assert eval_ok["overall_passed"] is True
    assert eval_ok["offline_eval_passed"] is True
    assert eval_ok["security_validation_passed"] is True
    assert eval_ok["regression_passed"] is True
    assert eval_ok["security_robustness_score"] == 1.0
    assert eval_ok["lifecycle_stage"] == "REGRESSION_TEST"

    # Cannot jump straight to canary before shadow, or straight to promote without Guardian & shadow
    with pytest.raises(EvolutionGovernanceError):
        await svc.configure_canary_rollout(db, agent_key="threat_agent", candidate_version="2.0.0", traffic_percent=10, actor=admin)

    # 3. Shadow execution: inject an exception in candidate runner on 1 sample to verify baseline isolation!
    async def flaky_shadow_candidate(case, ver):
        if case.get("case_ref") == "THREAT-POS-02":
            raise RuntimeError("Simulated candidate OOM")
        return {
            "predicted_positive": bool(case.get("expected_positive")),
            "risk_band": "HIGH" if case.get("expected_positive") else "LOW",
            "confidence": 0.88,
            "evidence_references": [case.get("evidence_id") or "ev-1"],
            "reasoning": f"Shadow verified under {ver}.",
        }

    shadow_res = await svc.run_shadow_execution(
        db,
        agent_key="threat_agent",
        candidate_version="2.0.0",
        traffic_percent=100,
        candidate_runner=flaky_shadow_candidate,
        actor=admin,
    )
    assert shadow_res["lifecycle_stage"] == "SHADOW"
    assert shadow_res["baseline_outputs_preserved"] == shadow_res["shadow_runs_executed"]
    assert any(log.candidate_error == "Simulated candidate OOM" for log in db.shadow_logs)

    # 4. Bounded Canary Rollout (rejects >25%, accepts 10% + allowlist)
    with pytest.raises(ValueError, match="between 1% and 25%"):
        await svc.configure_canary_rollout(db, agent_key="threat_agent", candidate_version="2.0.0", traffic_percent=60, actor=admin)

    canary_res = await svc.configure_canary_rollout(
        db,
        agent_key="threat_agent",
        candidate_version="2.0.0",
        traffic_percent=10,
        tenant_allowlist=["pilot-bank-01"],
        actor=admin,
    )
    assert canary_res["lifecycle_stage"] == "CANARY"
    assert await svc.resolve_canary_routing(db, agent_key="threat_agent", routing_key="case-x", tenant_id="pilot-bank-01") == "2.0.0"

    # 5. Promotion blocked without Guardian approval or with non-admin actor
    non_admin = SimpleNamespace(id=uuid.uuid4(), email="officer@police.gov.in", role="police")
    with pytest.raises(EvolutionGovernanceError, match="human administrator"):
        await svc.approve_and_promote_generation(
            db, agent_key="threat_agent", candidate_version="2.0.0", guardian_approved=True, actor=non_admin
        )
    with pytest.raises(EvolutionGovernanceError, match="Guardian release governance"):
        await svc.approve_and_promote_generation(
            db, agent_key="threat_agent", candidate_version="2.0.0", guardian_approved=False, actor=admin
        )

    # 6. Promotion succeeds with both Guardian approval + Admin approval
    promo = await svc.approve_and_promote_generation(
        db, agent_key="threat_agent", candidate_version="2.0.0", guardian_approved=True, actor=admin
    )
    assert promo["current_version"] == "2.0.0"
    assert promo["previous_version"] == "1.0.0"
    assert promo["rollback_target_version"] == "1.0.0"
    assert agent.current_version == "2.0.0"

    # 7. Controlled Rollback restores 1.0.0 and clears canary
    rb = await svc.rollback_generation(
        db,
        agent_key="threat_agent",
        reason="Post-promotion latency spike detected.",
        actor=admin,
    )
    assert rb["previous_version"] == "2.0.0"
    assert rb["current_version"] == "1.0.0"
    assert agent.current_version == "1.0.0"
    assert len(db.outbox) >= 4
    assert all(ev.correlation_id for ev in db.outbox)


@pytest.mark.asyncio
async def test_evolution_http_apis_and_guardian_bridge_l0_and_certified():
    db = _StatefulEvolutionDB()
    _seed_agent(db, "transaction_agent", "1.0.0")
    admin = _admin_user()
    hmac_key = f"phase10-hmac-{uuid.uuid4().hex}"

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_admin] = lambda: admin
    app.dependency_overrides[require_official_role] = lambda: admin
    try:
        fake_redis = MagicMock()
        fake_redis.set = AsyncMock(return_value=True)
        with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", json.dumps({"v1": hmac_key})), \
             patch("core.guardian_hmac._get_nonce_redis", AsyncMock(return_value=fake_redis)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_ds = await client.get("/v1/agents/evolution/datasets")
                assert r_ds.status_code == 200
                assert r_ds.json()["total"] >= 5

                r_reg = await client.post(
                    "/v1/agents/transaction_agent/generations",
                    json={"version": "2.1.0", "generation_number": 2, "model_version": "txn-v2.1"},
                )
                assert r_reg.status_code == 201
                assert r_reg.json()["active_production_version"] == "1.0.0"

                r_eval = await client.post("/v1/agents/transaction_agent/generations/2.1.0/evaluate", json={})
                assert r_eval.status_code == 200
                assert r_eval.json()["overall_passed"] is True

                r_sh = await client.post("/v1/agents/transaction_agent/generations/2.1.0/shadow", json={"traffic_percent": 50})
                assert r_sh.status_code == 200
                assert r_sh.json()["lifecycle_stage"] == "SHADOW"

                r_cn = await client.post("/v1/agents/transaction_agent/generations/2.1.0/canary", json={"traffic_percent": 15})
                assert r_cn.status_code == 200
                assert r_cn.json()["canary_traffic_percent"] == 15

                # Bridge telemetry feed (zero PII)
                hdrs_tel = sign_guardian_request(
                    method="GET", path="/v1/internal/guardian/telemetry/evolution", body_bytes=b"", key_id="v1", secret=hmac_key
                )
                r_tel = await client.get("/v1/internal/guardian/telemetry/evolution", headers=hdrs_tel)
                assert r_tel.status_code == 200
                tel = r_tel.json()
                assert tel["releases"][0]["agent_key"] == "transaction_agent"
                assert tel["evaluations"][0]["overall_passed"] is True

                # L0 blocks AGENT_PROMOTE bridge action
                promote_body = json.dumps({
                    "plan_id": "plan-prom-1",
                    "parameters": {"agent_key": "transaction_agent", "candidate_version": "2.1.0", "approved_by": admin.email},
                }).encode("utf-8")
                with patch.object(settings, "GUARDIAN_CERTIFIED", False), \
                     patch.object(settings, "GUARDIAN_REMOTE_ACTIONS_ENABLED", False):
                    h_l0 = sign_guardian_request(
                        method="POST", path="/v1/internal/guardian/actions/AGENT_PROMOTE", body_bytes=promote_body, key_id="v1", secret=hmac_key
                    )
                    r_l0 = await client.post(
                        "/v1/internal/guardian/actions/AGENT_PROMOTE",
                        content=promote_body,
                        headers={**h_l0, "Content-Type": "application/json"},
                    )
                    assert r_l0.status_code == 403

                # Certified L2 executes AGENT_PROMOTE & AGENT_ROLLBACK cleanly
                with patch.object(settings, "GUARDIAN_CERTIFIED", True), \
                     patch.object(settings, "GUARDIAN_REMOTE_ACTIONS_ENABLED", True):
                    h_ok = sign_guardian_request(
                        method="POST", path="/v1/internal/guardian/actions/AGENT_PROMOTE", body_bytes=promote_body, key_id="v1", secret=hmac_key
                    )
                    r_ok = await client.post(
                        "/v1/internal/guardian/actions/AGENT_PROMOTE",
                        content=promote_body,
                        headers={**h_ok, "Content-Type": "application/json"},
                    )
                    assert r_ok.status_code == 200
                    assert r_ok.json()["current_version"] == "2.1.0"

                    rb_body = json.dumps({
                        "plan_id": "plan-rb-1",
                        "parameters": {"agent_key": "transaction_agent", "reason": "Verified rollback test"},
                    }).encode("utf-8")
                    h_rb = sign_guardian_request(
                        method="POST", path="/v1/internal/guardian/actions/AGENT_ROLLBACK", body_bytes=rb_body, key_id="v1", secret=hmac_key
                    )
                    r_rb = await client.post(
                        "/v1/internal/guardian/actions/AGENT_ROLLBACK",
                        content=rb_body,
                        headers={**h_rb, "Content-Type": "application/json"},
                    )
                    assert r_rb.status_code == 200
                    assert r_rb.json()["current_version"] == "1.0.0"

                r_rep = await client.get("/v1/agents/transaction_agent/evolution")
                assert r_rep.status_code == 200
                assert r_rep.json()["active_production_version"] == "1.0.0"
    finally:
        app.dependency_overrides.clear()
