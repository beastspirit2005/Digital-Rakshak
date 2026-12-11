"""
Phase 2 Verification Suite — Agent & Swarm Registry, Outbox Dispatch, Consolidated RAIC
========================================================================================
Covers:
1. Canonical zero-duplication catalog invariants across the 6 swarms.
2. Repaired RAICFactory -> RuntimeRegistry -> IntelligenceEngine -> Capability -> IAgent
   end-to-end execution through real RAICOrchestrator & ExecutionEngine (with AgentResult).
3. EvidenceVerificationAgent SHA-256 rejection + KnowledgeEnrichmentAgent KB integration.
4. TaskDispatchService permission validation, swarm isolation, idempotency_key dedup,
   atomic InvestigationTask + PlatformOutboxEvent creation, and Redis Streams relay.
5. FastAPI Registry routes (/v1/agents, /v1/swarms, RBAC, route non-collision with /v1/agents/models).
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from api.deps import get_current_admin, get_current_user, get_db, require_official_role
from domain.models.registry import AgentDefinition, InvestigationTask, PlatformOutboxEvent, SwarmDefinition
from domain.services.registry_service import CANONICAL_AGENTS, CANONICAL_SWARMS, RegistryService
from domain.services.task_dispatch_service import (
    TaskAuthorizationError,
    TaskDispatchService,
    TaskNotFoundError,
)
from main import app
from raic.decision.calibration import ConfidenceCalibration
from raic.decision.consensus import ConsensusEngine
from raic.decision.decision import DecisionEngine
from raic.decision.explainability import ExplainabilityEngine
from raic.decision.fusion import EvidenceFusion
from raic.execution_engine import ExecutionEngine
from raic.factory import RAICFactory
from raic.orchestrator import RAICOrchestrator
from shared.contexts.investigation import AgentContext, EvidenceContext, InvestigationContext, RuntimeContext
from shared.contracts.registry import AgentFindingContract, SwarmModeUpdateRequest
from shared.results.agent_result import AgentResult


# ── 1. Zero-Duplication Canonical Catalog Invariants ──────────────────────────

def test_canonical_catalog_has_unique_reusable_agents_across_six_swarms():
    agent_keys = [a["agent_key"] for a in CANONICAL_AGENTS]
    assert len(agent_keys) == len(set(agent_keys)), "Duplicate agent_key found in CANONICAL_AGENTS"
    assert len(CANONICAL_SWARMS) == 6

    swarm_usage_counts = {k: 0 for k in agent_keys}
    for s in CANONICAL_SWARMS:
        member_keys = [m[0] for m in s["members"]]
        assert len(member_keys) == len(set(member_keys)), f"Duplicate member inside {s['swarm_key']}"
        for mk in member_keys:
            assert mk in swarm_usage_counts, f"Swarm {s['swarm_key']} references unknown agent {mk}"
            swarm_usage_counts[mk] += 1

    # Confirm key capabilities (evidence, campaign, behaviour, timeline, geo, cluster) are reused across multiple swarms
    assert swarm_usage_counts["evidence_agent"] >= 3
    assert swarm_usage_counts["campaign_agent"] >= 3
    assert swarm_usage_counts["behaviour_agent"] >= 3


# ── 2. Real RAICFactory + Real ExecutionEngine + Decision Core ────────────────

@pytest.mark.asyncio
async def test_repaired_raic_factory_and_real_orchestrator_end_to_end():
    registry, planner, engine = RAICFactory.build(ai_mode="local")
    for expected in (
        "threat_agent",
        "behaviour_agent",
        "campaign_agent",
        "vision_agent",
        "voice_agent",
        "transaction_agent",
        "evidence_agent",
        "knowledge_agent",
        "trust_validation_agent",
        "timeline_agent",
        "geo_agent",
        "cluster_agent",
    ):
        assert registry.get(expected) is not None

    # Patch only ML/inference internals on Classification stage so test stays fast & offline
    async def _fast_success(ctx: AgentContext) -> AgentResult:
        return AgentResult(
            status="SUCCESS",
            confidence=0.88,
            execution_time_ms=5,
            findings=["Simulated verified analytical output"],
            evidence_links=[ctx.evidence_target.evidence_id] if ctx.evidence_target else [],
            metadata={"threat_class": "UPI_FRAUD"},
        )

    for key in ("threat_agent", "behaviour_agent", "campaign_agent", "knowledge_agent"):
        registry.get(key).execute = _fast_success  # type: ignore[method-assign]

    orchestrator = RAICOrchestrator(
        planner=planner,
        engine=engine,
        fusion=EvidenceFusion(),
        consensus=ConsensusEngine(),
        calibration=ConfidenceCalibration(),
        decision=DecisionEngine(),
        explainability=ExplainabilityEngine(),
    )

    fake_case = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-CASE-PHASE2-01",
        scam_text="URGENT: Share OTP immediately to verify SBI UPI KYC or account is blocked.",
        report_type="upi_fraud",
        city="Delhi",
        state="Delhi",
    )
    inv_ctx = RAICFactory.build_investigation_context(fake_case)
    state = await orchestrator.execute_investigation(inv_ctx)

    assert state.status == "COMPLETED_GRAPH"
    assert isinstance(state.ai_results["evidence_agent"], AgentResult)
    assert state.ai_results["evidence_agent"].status == "SUCCESS"
    assert state.confidence_score > 0.85
    assert state.decision["decision"] == "TAKEDOWN_RECOMMENDED"
    assert "threat_agent" in state.recommendations[0]


@pytest.mark.asyncio
async def test_evidence_agent_rejects_malformed_sha256_and_knowledge_agent_uses_kb():
    registry, _, _ = RAICFactory.build(ai_mode="local")
    evidence_agent = registry.get("evidence_agent")

    bad_ctx = AgentContext(
        investigation_id=str(uuid.uuid4()),
        correlation_id="corr-1",
        evidence_target=EvidenceContext(
            evidence_id="ev-bad-hash",
            content_type="text/plain",
            raw_data="sample receipt",
            metadata={"sha256": "not_a_valid_64_hex_digest"},
        ),
        runtime=RuntimeContext(),
    )
    bad_res = await evidence_agent.execute(bad_ctx)
    assert bad_res.status == "INCONCLUSIVE"
    assert bad_res.confidence < 0.5

    good_ctx = AgentContext(
        investigation_id=str(uuid.uuid4()),
        correlation_id="corr-2",
        evidence_target=EvidenceContext(
            evidence_id="ev-good-hash",
            content_type="text/plain",
            raw_data="sample receipt",
            metadata={"sha256": "a" * 64},
        ),
        runtime=RuntimeContext(),
    )
    good_res = await evidence_agent.execute(good_ctx)
    assert good_res.status == "SUCCESS"
    assert good_res.confidence >= 0.85

    # KnowledgeIntelligenceEngine calls KnowledgeBase when db_session is passed (no static fake insight strings)
    from rie.runtime_registry import RuntimeRegistry
    from rie.engines.knowledge_intelligence_engine import KnowledgeIntelligenceEngine

    rt_reg = RuntimeRegistry()
    mock_kb = MagicMock()
    mock_kb.search_relevant_laws = AsyncMock(return_value=[{"title": "IT Act Sec 66D", "source": "MHA"}])
    mock_kb.search_fraud_patterns = AsyncMock(return_value=[{"pattern": "UPI Collect Request"}])

    k_engine = KnowledgeIntelligenceEngine(rt_reg)
    with patch("infrastructure.db.knowledge.KnowledgeBase", return_value=mock_kb):
        out = await k_engine.analyze({"query": "UPI collect scam", "db_session": AsyncMock()})
    assert any("IT Act Sec 66D" in i for i in out["insights"])
    assert out["metadata"]["kb_queried"] is True


# ── 3. Task Authorization, Swarm Isolation, Idempotency & Outbox ──────────────

@pytest.mark.asyncio
async def test_task_dispatch_enforces_permissions_isolation_and_atomic_outbox():
    case_id = uuid.uuid4()
    agent_def = AgentDefinition(
        id=uuid.uuid4(),
        agent_key="transaction_agent",
        display_name="Transaction Agent",
        required_permissions=["case:read", "transaction:read"],
        current_version="1.0.0",
        status="ACTIVE",
        health_status="HEALTHY",
        availability=True,
    )
    isolated_swarm = SwarmDefinition(
        id=uuid.uuid4(),
        swarm_key="SWARM_01_UPI_FRAUD",
        name="UPI Fraud",
        category="FINANCIAL_FRAUD",
        execution_mode="ISOLATED",
    )

    # 1. Missing required permission (`transaction:read`) rejected before creating task
    res_none = MagicMock()
    res_none.scalar_one_or_none.return_value = None
    res_agent = MagicMock()
    res_agent.scalar_one_or_none.return_value = agent_def
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.execute.side_effect = [res_none, res_agent]

    with pytest.raises(TaskAuthorizationError):
        await TaskDispatchService.create_task(
            mock_db,
            case_id=case_id,
            agent_key="transaction_agent",
            task_type="transaction_pattern_analysis",
            idempotency_key="idem-perm-deny",
            caller_permissions=["case:read"],
            input_payload={"text": "test"},
        )

    # 2. Isolated swarm rejected cleanly
    res_swarm = MagicMock()
    res_swarm.scalar_one_or_none.return_value = isolated_swarm
    mock_db.execute.side_effect = [res_none, res_agent, res_swarm]
    with pytest.raises(TaskAuthorizationError):
        await TaskDispatchService.create_task(
            mock_db,
            case_id=case_id,
            agent_key="transaction_agent",
            task_type="transaction_pattern_analysis",
            idempotency_key="idem-isolated-swarm",
            caller_permissions=["case:read", "transaction:read"],
            input_payload={"text": "test"},
            swarm_key="SWARM_01_UPI_FRAUD",
        )

    # 3. Valid call atomically inserts InvestigationTask + PlatformOutboxEvent
    active_swarm = SwarmDefinition(
        id=uuid.uuid4(),
        swarm_key="SWARM_01_UPI_FRAUD",
        name="UPI Fraud",
        category="FINANCIAL_FRAUD",
        execution_mode="ACTIVE",
    )
    res_active_swarm = MagicMock()
    res_active_swarm.scalar_one_or_none.return_value = active_swarm
    mock_db.execute.side_effect = [res_none, res_agent, res_active_swarm]
    added_objects = []
    mock_db.add = lambda obj: added_objects.append(obj)

    task = await TaskDispatchService.create_task(
        mock_db,
        case_id=case_id,
        agent_key="transaction_agent",
        task_type="transaction_pattern_analysis",
        idempotency_key="idem-valid-001",
        caller_permissions=["case:read", "transaction:read"],
        input_payload={"text": "txn data"},
        swarm_key="SWARM_01_UPI_FRAUD",
    )
    assert task.idempotency_key == "idem-valid-001"
    outbox_rows = [o for o in added_objects if isinstance(o, PlatformOutboxEvent)]
    assert len(outbox_rows) == 1
    assert outbox_rows[0].stream_name == "dr:tasks:stream"
    assert outbox_rows[0].aggregate_id == task.id

    # 4. Outbox flush relays to Redis when available and marks RETRY_SCHEDULED when Redis down
    mock_flush_db = AsyncMock()
    outbox_ev = outbox_rows[0]
    flush_res = MagicMock()
    flush_res.scalars.return_value.all.return_value = [outbox_ev]
    mock_flush_db.execute.return_value = flush_res

    with patch("infrastructure.event_bus.redis_streams.event_bus._get_redis", AsyncMock(return_value=None)):
        summary_down = await TaskDispatchService.flush_outbox_to_streams(mock_flush_db)
    assert summary_down["retry_scheduled"] == 1
    assert outbox_ev.status == "RETRY_SCHEDULED"

    outbox_ev.available_at = task.created_at
    fake_redis = MagicMock()
    mock_flush_db.execute.return_value = flush_res
    with patch("infrastructure.event_bus.redis_streams.event_bus._get_redis", AsyncMock(return_value=fake_redis)):
        with patch("infrastructure.event_bus.redis_streams.event_bus.publish", AsyncMock()) as pub_mock:
            summary_up = await TaskDispatchService.flush_outbox_to_streams(mock_flush_db)
    assert summary_up["published"] == 1
    assert outbox_ev.status == "PUBLISHED"
    assert pub_mock.await_count == 1


@pytest.mark.asyncio
async def test_execute_task_returns_schema_validated_finding_contract():
    case_id = uuid.uuid4()
    agent_id = uuid.uuid4()
    ev_uuid = uuid.uuid4()
    task = InvestigationTask(
        id=uuid.uuid4(),
        case_id=case_id,
        agent_id=agent_id,
        agent_version="1.0.0",
        task_type="evidence_verification",
        idempotency_key="idem-exec-1",
        required_permissions=["case:read", "evidence:read"],
        input_payload={
            "evidence_id": str(ev_uuid),
            "content_type": "text/plain",
            "raw_data": "Bank statement payload",
            "metadata": {"sha256": "b" * 64},
        },
        status="PENDING",
        attempt_count=0,
        timeout_seconds=30,
    )
    agent_def = AgentDefinition(
        id=agent_id,
        agent_key="evidence_agent",
        display_name="Evidence Verification Agent",
        required_permissions=["case:read", "evidence:read"],
        current_version="1.0.0",
        status="ACTIVE",
        health_status="HEALTHY",
        availability=True,
    )

    res_task = MagicMock()
    res_task.scalar_one_or_none.return_value = task
    res_agent = MagicMock()
    res_agent.scalar_one_or_none.return_value = agent_def

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [res_task, res_agent]
    mock_db.add = MagicMock()

    registry, _, _ = RAICFactory.build(ai_mode="local")
    finding = await TaskDispatchService.execute_task(mock_db, task.id, registry_override=registry)

    assert isinstance(finding, AgentFindingContract)
    assert finding.agent_id == "evidence_agent"
    assert finding.finding_classification == "VERIFIED_EVIDENCE"
    assert str(ev_uuid) in finding.evidence_references
    assert task.status == "SUCCEEDED"


# ── 4. FastAPI Registry Routes & Route Non-Collision ──────────────────────────

@pytest.mark.asyncio
async def test_registry_endpoints_rbac_and_existing_agents_models_route():
    citizen = SimpleNamespace(id=uuid.uuid4(), email="c@test.in", role="citizen", is_active=True, is_approved=True)
    police = SimpleNamespace(id=uuid.uuid4(), email="p@test.in", role="police", is_active=True, is_approved=True)
    admin = SimpleNamespace(id=uuid.uuid4(), email="a@test.in", role="admin", is_active=True, is_approved=True)

    async def _override_db():
        mock_db = AsyncMock()
        mock_db.add = MagicMock()
        yield mock_db

    app.dependency_overrides[get_db] = _override_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Existing /v1/agents/models static route remains reachable without registry shadow collision
            app.dependency_overrides[get_current_user] = lambda: citizen
            from api.deps import get_current_user_allow_unapproved
            app.dependency_overrides[get_current_user_allow_unapproved] = lambda: citizen
            with patch("api.v1.agents.ollama.AsyncClient") as ollama_mock:
                ollama_mock.return_value.list = AsyncMock(return_value={"models": []})
                res_models = await client.get("/v1/agents/models")
            assert res_models.status_code == 200
            assert "models" in res_models.json()

            # 2. Citizen is denied access to /v1/agents and /v1/swarms
            res_cit_agents = await client.get("/v1/agents")
            assert res_cit_agents.status_code == 403
            res_cit_swarms = await client.get("/v1/swarms")
            assert res_cit_swarms.status_code == 403

            # 3. Police can read /v1/swarms but CANNOT mutate swarm execution mode
            app.dependency_overrides[get_current_user] = lambda: police
            with patch("domain.services.registry_service.RegistryService.list_swarms", AsyncMock(return_value=[])):
                res_pol_swarms = await client.get("/v1/swarms")
            assert res_pol_swarms.status_code == 200

            res_pol_mode = await client.patch(
                "/v1/swarms/SWARM_01_UPI_FRAUD/mode",
                json={"execution_mode": "ISOLATED", "reason": "Unauthorized escalation attempt"},
            )
            assert res_pol_mode.status_code == 403

            # 4. Admin can update swarm execution mode cleanly
            app.dependency_overrides[get_current_user] = lambda: admin
            mode_payload = {
                "swarm_key": "SWARM_01_UPI_FRAUD",
                "previous_mode": "ACTIVE",
                "execution_mode": "STANDBY",
                "security_evaluation_status": "APPROVED",
            }
            with patch("domain.services.registry_service.RegistryService.update_swarm_mode", AsyncMock(return_value=mode_payload)):
                res_adm_mode = await client.patch(
                    "/v1/swarms/SWARM_01_UPI_FRAUD/mode",
                    json={"execution_mode": "STANDBY", "reason": "Scheduled canary transition"},
                )
            assert res_adm_mode.status_code == 200
            assert res_adm_mode.json()["execution_mode"] == "STANDBY"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_idempotency_key_dedup_and_capability_discovery_health_derivation():
    from domain.models.registry import AgentCapability, SwarmMembership
    from shared.contracts.registry import AgentHealthReportRequest

    # 1. Duplicate idempotency_key returns existing task without emitting a second outbox row
    existing_task = InvestigationTask(
        id=uuid.uuid4(),
        case_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        agent_version="1.0.0",
        task_type="threat_classification",
        idempotency_key="idem-duplicate-check",
        status="PENDING",
    )
    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = existing_task
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_res
    mock_db.add = MagicMock()

    returned = await TaskDispatchService.create_task(
        mock_db,
        case_id=existing_task.case_id,
        agent_key="threat_agent",
        task_type="threat_classification",
        idempotency_key="idem-duplicate-check",
        caller_permissions=["case:read"],
        input_payload={"text": "test"},
    )
    assert returned.id == existing_task.id
    assert mock_db.add.call_count == 0

    # 2. Capability discovery filters by caller permissions & evidence type; health isolation marks unavailable
    cap_txn = AgentCapability(
        id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        capability_key="financial.transaction_analysis",
        supported_tasks=["transaction_pattern_analysis"],
        supported_evidence_types=["application/json"],
        expected_latency_ms=150,
        cost_tier="LOW",
        required_data_scopes=["financial_transactions"],
    )
    txn_agent = AgentDefinition(
        id=cap_txn.agent_id,
        agent_key="transaction_agent",
        display_name="Transaction Agent",
        required_permissions=["case:read", "transaction:read"],
        current_version="1.0.0",
        status="ACTIVE",
        health_status="HEALTHY",
        availability=True,
        capabilities=[cap_txn],
    )
    res_agents = MagicMock()
    res_agents.scalars.return_value.all.return_value = [txn_agent]
    mock_db_disc = AsyncMock()
    mock_db_disc.execute.return_value = res_agents

    # Caller without `transaction:read` sees empty list; caller with scope discovers agent
    no_perm_matches = await RegistryService.discover_eligible_agents(
        mock_db_disc, task_type="transaction_pattern_analysis", caller_permissions=["case:read"]
    )
    assert no_perm_matches == []

    full_matches = await RegistryService.discover_eligible_agents(
        mock_db_disc,
        task_type="transaction_pattern_analysis",
        caller_permissions=["case:read", "transaction:read"],
        evidence_type="application/json",
    )
    assert len(full_matches) == 1
    assert full_matches[0]["agent_key"] == "transaction_agent"

    # Security ISOLATED report flips status & availability=False
    res_single = MagicMock()
    res_single.scalar_one_or_none.return_value = txn_agent
    mock_db_health = AsyncMock()
    mock_db_health.execute.return_value = res_single
    mock_db_health.add = MagicMock()
    updated = await RegistryService.record_agent_health(
        mock_db_health,
        "transaction_agent",
        AgentHealthReportRequest(health_status="UNHEALTHY", availability=False, security_status="ISOLATED"),
        actor_label="guardian_hmac:v1",
    )
    assert updated["status"] == "ISOLATED"
    assert updated["availability"] is False

    # Swarm health derives DEGRADED when a required member is isolated/unavailable
    swarm = SwarmDefinition(
        id=uuid.uuid4(),
        swarm_key="SWARM_01_UPI_FRAUD",
        name="UPI Fraud",
        category="FINANCIAL_FRAUD",
        execution_mode="ACTIVE",
        health_status="HEALTHY",
        security_evaluation_status="APPROVED",
        memberships=[SwarmMembership(swarm_id=uuid.uuid4(), agent_id=txn_agent.id, is_required=True, agent=txn_agent)],
    )
    res_sw = MagicMock()
    res_sw.scalar_one_or_none.return_value = swarm
    mock_db_sw = AsyncMock()
    mock_db_sw.execute.return_value = res_sw
    sw_health = await RegistryService.get_swarm_health(mock_db_sw, "SWARM_01_UPI_FRAUD")
    assert sw_health["health_status"] == "DEGRADED"
    assert "transaction_agent" in sw_health["required_unhealthy_members"]
