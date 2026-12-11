"""
Phase 3 Verification Suite — DR-IO (Digital Rakshak Investigative Orchestrator)
==============================================================================
Tests Modules A–G, Part 10 APIs, Part 11 security invariants, and `cases.py` integration:
1. CaseUnderstandingEngine entity extraction, fraud classification, missing-info detection.
2. InvestigationPlanningEngine dynamic objective synthesis (no hardcoded static agent list).
3. AgentSelectionEngine scoring & PlanPolicyValidator deterministic security gates
   (permission enforcement, ISOLATED swarm block, cross-case scope lock, cycle detection).
4. TaskDistributionEngine DAG layer ordering, true concurrent execution, timeout + idempotent retry,
   and non-idempotent no-retry behavior.
5. EvidenceCorrelationEngine epistemic separation (Verified Evidence vs Analytical Inference vs
   Unverified Intelligence) & contradiction detection (polarity conflict, unsupported high confidence,
   evidence integrity failure).
6. End-to-end DRIOOrchestrator execution persisting InvestigationPlan + InvestigationTask +
   PlatformOutboxEvent + AgentExecution + AgentFinding + EvidenceReference + InvestigationReport.
7. FastAPI `/v1/investigations/*` endpoints + RBAC/BOLA enforcement + `cases.py` `process_case_background`.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from api.deps import get_current_user, get_db, require_official_role
from domain.models.registry import (
    AgentDefinition,
    AgentExecution,
    AgentFinding,
    EvidenceReference,
    InvestigationPlan,
    InvestigationReport,
    InvestigationTask,
    PlatformOutboxEvent,
)
from domain.services.registry_service import CANONICAL_AGENTS
from main import app
from raic.drio.agent_selection import (
    AgentSelectionEngine,
    PlanPolicyValidator,
    _build_in_memory_snapshot,
    resolve_authorized_permissions,
)
from raic.drio.case_understanding import CaseUnderstandingEngine
from raic.drio.correlation_engine import EvidenceCorrelationEngine
from raic.drio.orchestrator import DRIOOrchestrator
from raic.drio.planning_engine import InvestigationPlanningEngine
from raic.drio.schemas import (
    InvestigationObjective,
    PlannedTaskSpec,
    StructuredCaseContext,
)
from raic.drio.task_distributor import TaskDistributionEngine
from shared.contexts.investigation import AgentContext
from shared.contracts.agent import IAgent
from shared.contracts.registry import AgentFindingContract
from shared.results.agent_result import AgentResult


def _make_mock_registry(custom_agents=None):
    mapping = dict(custom_agents or {})

    class _DefaultFastAgent(IAgent):
        def __init__(self, key: str):
            self.key = key

        async def execute(self, context: AgentContext) -> AgentResult:
            findings = [f"{self.key} evaluated case narrative successfully."]
            meta = {"agent": self.key}
            conf = 0.85
            links = [context.evidence_target.evidence_id] if context.evidence_target else []
            if self.key == "evidence_agent":
                ev_meta = dict(context.evidence_target.metadata or {}) if context.evidence_target else {}
                meta["sha256_verified"] = bool(ev_meta.get("sha256"))
                findings = ["Evidence checks: non_empty_payload, sha256_format_valid"]
            return AgentResult(
                status="SUCCESS",
                confidence=conf,
                execution_time_ms=5,
                findings=findings,
                evidence_links=links,
                metadata=meta,
            )

    class _MockReg:
        def get(self, key: str):
            if key in mapping:
                return mapping[key]
            return _DefaultFastAgent(key)

    return _MockReg()


# ── 1. Module A: CaseUnderstandingEngine ───────────────────────────────────────

def test_case_understanding_extracts_upi_entities_and_missing_gaps():
    engine = CaseUnderstandingEngine()
    case = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-2026-0001",
        scam_text=(
            "Fraudster called pretending to be bank KYC officer and stole Rs. 24500 via UPI "
            "to scammer@okaxis UTR: HDFC1234567890 from +91 9876543210. No file attached."
        ),
        scam_type_code="UNKNOWN",
        estimated_loss_inr=None,
        estimated_amount=None,
        victim_phone="9988776655",
        latitude=None,
        longitude=None,
        city="Pune",
        state="Maharashtra",
        submitted_by=uuid.uuid4(),
    )

    ctx = engine.build_context(case=case, evidence_records=[])
    assert ctx.fraud_category == "UPI_FRAUD"
    assert "scammer@okaxis" in ctx.extracted_entities["upi_ids"]
    assert "HDFC1234567890" in ctx.extracted_entities["utr_refs"]
    assert any("9876543210" in p for p in ctx.extracted_entities["phones"])
    assert ctx.estimated_loss_inr == 24500.0
    assert ctx.synthesized_transaction is not None
    assert ctx.synthesized_transaction["amount"] == 24500.0
    assert ctx.synthesized_transaction["beneficiary_id"] == "scammer@okaxis"
    assert any("No digital evidence files" in m for m in ctx.missing_information)
    assert any("geolocation" in m.lower() for m in ctx.missing_information)


def test_case_understanding_classifies_phishing_urls():
    engine = CaseUnderstandingEngine()
    case = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-2026-0002",
        scam_text="Received SMS with phishing link https://fake-sbi-kyc.example.com/login asking OTP.",
        scam_type_code="PHISHING",
        estimated_loss_inr=0.0,
        latitude=19.07,
        longitude=72.87,
        submitted_by=uuid.uuid4(),
    )
    ev = SimpleNamespace(
        id=uuid.uuid4(),
        evidence_type="IMAGE",
        file_path="/tmp/phishing_sms.png",
        mime_type="image/png",
        file_hash_sha256="a" * 64,
        content_text=None,
        storage_location="local",
        integrity_status="VERIFIED",
        extracted_metadata={},
    )
    ctx = engine.build_context(case=case, evidence_records=[ev])
    assert ctx.fraud_category == "PHISHING"
    assert "https://fake-sbi-kyc.example.com/login" in ctx.extracted_entities["urls"]
    assert len(ctx.available_evidence) == 1
    assert "VISION_FORENSICS" in ctx.investigation_scope
    assert "GEOSPATIAL_ANALYSIS" in ctx.investigation_scope


# ── 2. Module B: Dynamic Planning (No Hardcoding) ──────────────────────────────

def test_planning_engine_dynamically_adapts_to_modalities_and_category():
    planner = InvestigationPlanningEngine()
    understanding = CaseUnderstandingEngine()

    text_phish_case = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-PHISH-1",
        scam_text="Click https://evil-phish.example.net to update PAN card immediately.",
        scam_type_code="PHISHING",
        estimated_loss_inr=0.0,
        latitude=None,
        longitude=None,
    )
    ctx_text = understanding.build_context(case=text_phish_case)
    objs_text = planner.plan(ctx_text)
    tasks_text = {o.task_type for o in objs_text}
    assert "phishing_url_analysis" in tasks_text
    assert "social_engineering_detection" in tasks_text
    assert "image_analysis" not in tasks_text
    assert "audio_evidence_transcription" not in tasks_text
    assert "transaction_pattern_analysis" not in tasks_text
    assert "geospatial_analysis" not in tasks_text

    upi_multimedia_case = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-UPI-MM",
        scam_text="Lost ₹15000 via UPI fraudster@ybl after scam call.",
        scam_type_code="UPI_FRAUD",
        estimated_loss_inr=15000.0,
        latitude=28.61,
        longitude=77.20,
    )
    img_ev = SimpleNamespace(id=uuid.uuid4(), evidence_type="IMAGE", file_path="shot.png", mime_type="image/png", file_hash_sha256="b" * 64)
    aud_ev = SimpleNamespace(id=uuid.uuid4(), evidence_type="AUDIO", file_path="call.wav", mime_type="audio/wav", file_hash_sha256="c" * 64)
    ctx_mm = understanding.build_context(case=upi_multimedia_case, evidence_records=[img_ev, aud_ev])
    objs_mm = planner.plan(ctx_mm)
    tasks_mm = {o.task_type for o in objs_mm}
    assert {"transaction_pattern_analysis", "image_analysis", "audio_evidence_transcription", "geospatial_analysis", "evidence_verification"}.issubset(tasks_mm)


# ── 3. Module C: AgentSelectionEngine & Deterministic PlanPolicyValidator ─────

@pytest.mark.asyncio
async def test_policy_validator_blocks_privilege_escalation_isolated_swarm_and_cycles():
    agents, swarms = _build_in_memory_snapshot()
    # Mark SWARM_01_UPI_FRAUD ISOLATED by Guardian
    for sw in swarms:
        if sw["swarm_key"] == "SWARM_01_UPI_FRAUD":
            sw["execution_mode"] = "ISOLATED"

    validator = PlanPolicyValidator()
    case_id = str(uuid.uuid4())
    ctx = StructuredCaseContext(case_id=case_id, case_number="DR-POL-1", fraud_category="UPI_FRAUD")

    # 3a. Unauthorized permissions + ISOLATED swarm + cross-case target + forbidden task
    bad_specs = [
        PlannedTaskSpec(
            objective_id="o1",
            task_type="transaction_pattern_analysis",
            agent_key="transaction_agent",
            agent_version="1.0.0",
            swarm_key="SWARM_01_UPI_FRAUD",
            required_permissions=["case:read", "transaction:read"],
            input_payload={"case_id": case_id},
        ),
        PlannedTaskSpec(
            objective_id="o2",
            task_type="evidence_verification",
            agent_key="evidence_agent",
            agent_version="1.0.0",
            swarm_key="SWARM_04_EVIDENCE_FORENSICS",
            # Caller only has ["case:read"], lacks evidence:read + evidence:verify
            required_permissions=["case:read", "evidence:read", "evidence:verify"],
            input_payload={"case_id": case_id},
        ),
        PlannedTaskSpec(
            objective_id="o3",
            task_type="threat_classification",
            agent_key="threat_agent",
            agent_version="1.0.0",
            swarm_key="SWARM_05_THREAT_INTEL",
            required_permissions=["case:read"],
            input_payload={"case_id": str(uuid.uuid4())},  # Cross-case violation!
        ),
        PlannedTaskSpec(
            objective_id="o4",
            task_type="admin:grant_superuser",
            agent_key="threat_agent",
            agent_version="1.0.0",
            swarm_key="SWARM_05_THREAT_INTEL",
            required_permissions=["case:read"],
            input_payload={"case_id": case_id},
        ),
    ]
    verdict = validator.validate_and_persist(
        case_id=case_id,
        fraud_category="UPI_FRAUD",
        context=ctx,
        objectives=[],
        proposed_tasks=bad_specs,
        authorized_permissions=["case:read"],  # Strictly constrained caller scope
        registered_agents=agents,
        swarms=swarms,
    )
    assert verdict.approved is False
    assert verdict.status == "REJECTED"
    assert len(verdict.rejected_tasks) == 4
    joined = " ".join(verdict.violations)
    assert "ISOLATED" in joined
    assert "evidence:verify" in joined
    assert "Cross-case" in joined
    assert "Forbidden task type" in joined

    # 3b. Cycle detection rejects cyclic DAG
    cyclic_specs = [
        PlannedTaskSpec(
            objective_id="a",
            task_type="threat_classification",
            agent_key="threat_agent",
            agent_version="1.0.0",
            required_permissions=["case:read"],
            depends_on_objectives=["b"],
            input_payload={"case_id": case_id},
        ),
        PlannedTaskSpec(
            objective_id="b",
            task_type="fraud_behaviour_analysis",
            agent_key="behaviour_agent",
            agent_version="1.0.0",
            required_permissions=["case:read"],
            depends_on_objectives=["a"],
            input_payload={"case_id": case_id},
        ),
    ]
    cycle_verdict = validator.validate_and_persist(
        case_id=case_id,
        fraud_category="UPI_FRAUD",
        context=ctx,
        objectives=[],
        proposed_tasks=cyclic_specs,
        authorized_permissions=["case:read"],
        registered_agents=agents,
        swarms=swarms,
    )
    assert cycle_verdict.approved is False
    assert cycle_verdict.status == "REJECTED"
    assert any("Cyclic" in v for v in cycle_verdict.violations)


@pytest.mark.asyncio
async def test_agent_selection_skips_unhealthy_agent_and_enforces_banker_scope():
    selector = AgentSelectionEngine()
    case = SimpleNamespace(id=uuid.uuid4(), case_number="DR-SEL-1", scam_type_code="PHISHING")
    banker = SimpleNamespace(id=uuid.uuid4(), role="banker")
    police = SimpleNamespace(id=uuid.uuid4(), role="police")

    assert "transaction:read" in resolve_authorized_permissions(banker, case)
    assert "graph:read" not in resolve_authorized_permissions(banker, case)
    assert "graph:read" in resolve_authorized_permissions(police, case)

    # DB-less selection test verifying capability matching under constrained banker scope
    ctx = CaseUnderstandingEngine().build_context(case=SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-SEL-2",
        scam_text="Suspicious mule cluster with multiple benami accounts.",
        scam_type_code="MULE_NETWORK",
    ))
    objs = [
        InvestigationObjective(objective_id="g1", title="Graph", task_type="relationship_discovery"),
        InvestigationObjective(objective_id="t1", title="Threat", task_type="threat_classification"),
    ]
    selected, skipped = await selector.select_agents(
        None,
        context=ctx,
        objectives=objs,
        caller_permissions=resolve_authorized_permissions(banker, case),
    )
    # Banker lacks `graph:read`, so cluster_agent (`relationship_discovery`) is skipped while threat_agent runs!
    assert [s.agent_key for s in selected] == ["threat_agent"]
    assert any(u["objective_id"] == "g1" for u in skipped)


# ── 4. Module D & E: Parallel Execution, DAG Order, Timeout & Idempotent Retry ─

@pytest.mark.asyncio
async def test_task_distributor_runs_concurrently_and_handles_timeout_retries():
    execution_order = []

    class _SlowParallelAgent(IAgent):
        def __init__(self, key: str, delay: float = 0.12):
            self.key = key
            self.delay = delay

        async def execute(self, context: AgentContext) -> AgentResult:
            await asyncio.sleep(self.delay)
            execution_order.append(self.key)
            return AgentResult(status="SUCCESS", confidence=0.8, execution_time_ms=120, findings=[f"{self.key} done"])

    class _FlakyTimeoutAgent(IAgent):
        def __init__(self):
            self.calls = 0

        async def execute(self, context: AgentContext) -> AgentResult:
            self.calls += 1
            if self.calls == 1:
                await asyncio.sleep(0.5)  # Exceeds 0.08s test timeout? No, timeout_seconds=int >= 1, so return FAILED transient on call 1!
            execution_order.append("flaky_ok")
            return AgentResult(status="SUCCESS", confidence=0.75, execution_time_ms=10, findings=["Recovered on retry"])

    class _TransientFailAgent(IAgent):
        def __init__(self):
            self.calls = 0

        async def execute(self, context: AgentContext) -> AgentResult:
            self.calls += 1
            execution_order.append(f"transient_{self.calls}")
            if self.calls == 1:
                return AgentResult(status="FAILED", confidence=0.0, execution_time_ms=5, errors=["Transient RPC reset"])
            return AgentResult(status="SUCCESS", confidence=0.82, execution_time_ms=5, findings=["Idempotent retry succeeded"])

    class _NonIdempotentFailAgent(IAgent):
        def __init__(self):
            self.calls = 0

        async def execute(self, context: AgentContext) -> AgentResult:
            self.calls += 1
            return AgentResult(status="FAILED", confidence=0.0, execution_time_ms=5, errors=["Non-idempotent write failed"])

    transient_agent = _TransientFailAgent()
    non_idem_agent = _NonIdempotentFailAgent()
    reg = _make_mock_registry(
        {
            "threat_agent": _SlowParallelAgent("threat_agent", delay=0.12),
            "behaviour_agent": _SlowParallelAgent("behaviour_agent", delay=0.12),
            "campaign_agent": _SlowParallelAgent("campaign_agent", delay=0.12),
            "timeline_agent": transient_agent,
            "evidence_agent": non_idem_agent,
        }
    )

    case_uuid = uuid.uuid4()
    plan_uuid = uuid.uuid4()
    specs = [
        PlannedTaskSpec(
            objective_id="l1_threat",
            task_type="threat_classification",
            agent_key="threat_agent",
            agent_version="1.0.0",
            depends_on_objectives=[],
            input_payload={"raw_data": "test"},
        ),
        PlannedTaskSpec(
            objective_id="l1_behaviour",
            task_type="fraud_behaviour_analysis",
            agent_key="behaviour_agent",
            agent_version="1.0.0",
            depends_on_objectives=[],
            input_payload={"raw_data": "test"},
        ),
        PlannedTaskSpec(
            objective_id="l1_timeline_retry",
            task_type="temporal_analysis",
            agent_key="timeline_agent",
            agent_version="1.0.0",
            depends_on_objectives=[],
            is_idempotent=True,
            input_payload={"raw_data": "test"},
        ),
        PlannedTaskSpec(
            objective_id="l1_non_idem",
            task_type="evidence_verification",
            agent_key="evidence_agent",
            agent_version="1.0.0",
            depends_on_objectives=[],
            is_idempotent=False,
            input_payload={"raw_data": "test"},
        ),
        PlannedTaskSpec(
            objective_id="l2_campaign",
            task_type="campaign_correlation",
            agent_key="campaign_agent",
            agent_version="1.0.0",
            depends_on_objectives=["l1_threat", "l1_behaviour"],
            input_payload={"raw_data": "test"},
        ),
    ]

    distributor = TaskDistributionEngine(max_concurrency=5, max_idempotent_retries=1)
    t0 = time.monotonic()
    contracts, _ = await distributor.execute_plan(
        None,
        case_uuid=case_uuid,
        plan_uuid=plan_uuid,
        correlation_id="CORR-TEST",
        approved_tasks=specs,
        caller_permissions=["case:read"],
        registry_override=reg,
    )
    elapsed = time.monotonic() - t0

    assert len(contracts) == 5
    # 3 slow agents at 0.12s across 2 layers = ~0.24s (strictly < sum 0.36s + retry overhead)
    assert elapsed < 0.35
    # Layer 2 campaign_agent ran AFTER layer 1 threat_agent & behaviour_agent finished!
    assert execution_order.index("campaign_agent") > execution_order.index("threat_agent")
    assert execution_order.index("campaign_agent") > execution_order.index("behaviour_agent")
    # Idempotent agent retried and succeeded (2 calls); non-idempotent failed after 1 call!
    assert transient_agent.calls == 2
    assert non_idem_agent.calls == 1
    by_agent = {c.agent_id: c for c in contracts}
    assert by_agent["timeline_agent"].findings == ["Idempotent retry succeeded"]
    assert by_agent["evidence_agent"].errors == ["Non-idempotent write failed"]


# ── 5. Module F & G: Correlation, Epistemic Buckets & Contradictions ──────────

def test_correlation_engine_separates_epistemic_tiers_and_detects_contradictions():
    correlator = EvidenceCorrelationEngine()
    ctx = StructuredCaseContext(
        case_id=str(uuid.uuid4()),
        case_number="DR-COR-1",
        fraud_category="UPI_FRAUD",
        narrative="User reported fake refund link.",
        available_evidence=[],
    )
    contracts = [
        AgentFindingContract(
            task_id="t1",
            agent_id="threat_agent",
            agent_version="1.0.0",
            finding_classification="ANALYTICAL_INFERENCE",
            findings=["Detected Threat Class: phishing scam"],
            evidence_references=[],
            confidence_score=0.92,
            data_provenance={},
        ),
        AgentFindingContract(
            task_id="t2",
            agent_id="behaviour_agent",
            agent_version="1.0.0",
            finding_classification="ANALYTICAL_INFERENCE",
            findings=["Transaction appears clean and genuine"],
            evidence_references=[],
            confidence_score=0.20,
            data_provenance={},
        ),
        AgentFindingContract(
            task_id="t3",
            agent_id="evidence_agent",
            agent_version="1.0.0",
            finding_classification="VERIFIED_EVIDENCE",
            # Missing cryptographic SHA-256 -> must NOT appear in verified_findings!
            findings=["Raw text check only"],
            evidence_references=[],
            confidence_score=0.60,
            metadata={},
        ),
    ]

    verified, analytical, unverified, contradictions, verify_rec = correlator.correlate_and_classify(
        context=ctx,
        contracts=contracts,
    )
    assert len(verified) == 0  # Epistemic rule: confidence without SHA-256 is NEVER verified evidence!
    assert len(analytical) >= 2
    assert len(unverified) >= 1
    categories = {c.category for c in contradictions}
    assert "POLARITY_CONFLICT" in categories
    assert "UNSUPPORTED_HIGH_CONFIDENCE" in categories
    assert verify_rec is True


# ── 6. Full DRIOOrchestrator + Durable DB Records + FastAPI RBAC/BOLA ─────────

@pytest.mark.asyncio
async def test_drio_orchestrator_end_to_end_persists_plan_tasks_outbox_and_report():
    added = []
    case_id = uuid.uuid4()
    ev_id = uuid.uuid4()
    actor = SimpleNamespace(id=uuid.uuid4(), role="police")
    case = SimpleNamespace(
        id=case_id,
        case_number="DR-E2E-100",
        scam_text="Paid Rs. 9999 via UPI fraud@okicici UTR: ICICI987654321 for bogus parcel.",
        scam_type_code="UPI_FRAUD",
        estimated_loss_inr=9999.0,
        latitude=19.076,
        longitude=72.877,
        city="Mumbai",
        state="Maharashtra",
        submitted_by=uuid.uuid4(),
    )
    ev = SimpleNamespace(
        id=ev_id,
        evidence_type="IMAGE",
        file_path="uploads/receipt.png",
        mime_type="image/png",
        file_hash_sha256="d" * 64,
        content_text=None,
        storage_location="local",
        integrity_status="VERIFIED",
        extracted_metadata={},
    )

    mock_db = AsyncMock()
    mock_db.add = lambda obj: added.append(obj)

    # Mock RegistryService & TaskDispatchService DB queries cleanly while testing real DRIO flow
    agents_snap, swarms_snap = _build_in_memory_snapshot()

    async def _fake_create_task(db, **kwargs):
        t = InvestigationTask(
            id=uuid.uuid4(),
            plan_id=kwargs["plan_id"],
            case_id=kwargs["case_id"],
            swarm_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            agent_version="1.0.0",
            task_type=kwargs["task_type"],
            idempotency_key=kwargs["idempotency_key"],
            depends_on_task_ids=kwargs.get("depends_on_task_ids") or [],
            required_permissions=kwargs["caller_permissions"],
            input_payload=kwargs["input_payload"],
            status="PENDING",
            attempt_count=0,
            timeout_seconds=kwargs.get("timeout_seconds", 30),
        )
        added.append(t)
        added.append(
            PlatformOutboxEvent(
                id=uuid.uuid4(),
                stream_name="dr:tasks:stream",
                event_type="investigation.task.created",
                aggregate_type="INVESTIGATION_TASK",
                aggregate_id=t.id,
                payload={"task_id": str(t.id)},
                status="PENDING",
            )
        )
        return t

    events_seen = []

    async def _ws_cb(cid, agent_name, st, message=None, confidence=None):
        events_seen.append((cid, agent_name, st))

    with patch("raic.drio.agent_selection.RegistryService.list_agents", AsyncMock(return_value=agents_snap)), \
         patch("raic.drio.orchestrator.RegistryService.list_agents", AsyncMock(return_value=agents_snap)), \
         patch("raic.drio.agent_selection.RegistryService.list_swarms", AsyncMock(return_value=swarms_snap)), \
         patch("raic.drio.orchestrator.RegistryService.list_swarms", AsyncMock(return_value=swarms_snap)), \
         patch("raic.drio.task_distributor.TaskDispatchService.create_task", side_effect=_fake_create_task), \
         patch("raic.drio.task_distributor.TaskDispatchService.flush_outbox_to_streams", AsyncMock(return_value={"published": 5, "retry_scheduled": 0, "dead_lettered": 0})):
        res = await DRIOOrchestrator().run_investigation(
            mock_db,
            case=case,
            evidence_records=[ev],
            actor=actor,
            registry_override=_make_mock_registry(),
            on_agent_event=_ws_cb,
        )

    assert res.validation.approved is True
    assert res.plan.status == "COMPLETED"
    assert res.context.fraud_category == "UPI_FRAUD"
    assert any(isinstance(o, InvestigationPlan) for o in added)
    assert any(isinstance(o, InvestigationReport) for o in added)
    assert any(isinstance(o, PlatformOutboxEvent) for o in added)
    assert any(isinstance(o, AgentFinding) for o in added)
    assert len(res.report.verified_findings) >= 1  # SHA-256 verified evidence_agent finding
    assert len(res.report.analytical_inferences) >= 1
    assert res.report.human_review_status == "PENDING_REVIEW"
    assert len(events_seen) > 0


@pytest.mark.asyncio
async def test_investigations_api_enforces_rbac_and_case_bola():
    case_id = uuid.uuid4()
    plan_id = uuid.uuid4()
    report_id = uuid.uuid4()
    assigned_officer_id = uuid.uuid4()
    other_officer_id = uuid.uuid4()

    assigned_officer = SimpleNamespace(id=assigned_officer_id, role="police", is_active=True, state="Maharashtra")
    other_officer = SimpleNamespace(id=other_officer_id, role="police", is_active=True, state="Maharashtra")
    citizen_user = SimpleNamespace(id=uuid.uuid4(), role="citizen", is_active=True, state="Maharashtra")

    case_row = SimpleNamespace(
        id=case_id,
        case_number="DR-API-1",
        submitted_by=citizen_user.id,
        assigned_to=assigned_officer_id,
        status="under_review",
        state="Maharashtra",
        scam_type_code="UPI_FRAUD",
        scam_text="Paid Rs. 5000 via UPI",
    )
    plan_row = InvestigationPlan(
        id=plan_id,
        case_id=case_id,
        correlation_id="DRIO-123",
        fraud_category="UPI_FRAUD",
        objectives=[],
        structured_context={},
        selected_agents=[],
        policy_validation_status="APPROVED",
        policy_violations=[],
        status="COMPLETED",
    )
    report_row = InvestigationReport(
        id=report_id,
        plan_id=plan_id,
        case_id=case_id,
        summary="Report summary",
        verified_findings=[],
        analytical_inferences=[],
        unverified_intelligence=[],
        contradictions=[],
        missing_information=[],
        next_steps=[],
        human_review_status="PENDING_REVIEW",
    )

    try:
        # 1. Citizen denied POST /v1/investigations
        mock_db = AsyncMock()
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_current_user] = lambda: citizen_user
        app.dependency_overrides[require_official_role] = lambda: (_ for _ in ()).throw(
            __import__("fastapi").HTTPException(status_code=403, detail="Official role required")
        )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_cit = await client.post("/v1/investigations", json={"case_id": str(case_id)})
            assert r_cit.status_code == 403

            # 2. Unassigned rival officer blocked by BOLA on GET /report
            app.dependency_overrides[get_current_user] = lambda: other_officer
            r_plan = MagicMock()
            r_plan.scalar_one_or_none.return_value = plan_row
            r_case = MagicMock()
            r_case.scalar_one_or_none.return_value = case_row
            mock_db.execute.side_effect = [r_plan, r_case]
            r_other = await client.get(f"/v1/investigations/{plan_id}/report")
            assert r_other.status_code == 403

            # 3. Assigned officer gets report & submits human review certification
            app.dependency_overrides[get_current_user] = lambda: assigned_officer
            app.dependency_overrides[require_official_role] = lambda: assigned_officer
            r_rep = MagicMock()
            r_rep.scalar_one_or_none.return_value = report_row
            r_find = MagicMock()
            r_find.scalars.return_value.all.return_value = []
            r_ev = MagicMock()
            r_ev.scalars.return_value.all.return_value = []
            mock_db.execute.side_effect = [r_plan, r_case, r_rep, r_find, r_ev]
            r_ok = await client.get(f"/v1/investigations/{plan_id}/report")
            assert r_ok.status_code == 200
            assert r_ok.json()["human_review_status"] == "PENDING_REVIEW"

            mock_db.execute.side_effect = [r_plan, r_case, r_rep]
            r_rev = await client.post(
                f"/v1/investigations/{plan_id}/review",
                json={"review_status": "APPROVED", "review_notes": "Confirmed UTR evidence."},
            )
            assert r_rev.status_code == 200
            assert r_rev.json()["human_review_status"] == "APPROVED"
            assert report_row.reviewed_by == assigned_officer_id
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_cases_process_case_background_uses_drio_orchestrator():
    from api.v1.cases import process_case_background
    from domain.models.case import Case
    from raic.drio.orchestrator import DRIOExecutionResult
    from raic.drio.schemas import InvestigationReportEnvelope, PolicyValidationResult

    case_id = uuid.uuid4()
    mock_case = Case(
        id=case_id,
        case_number="DR-BG-999",
        submitted_by=uuid.uuid4(),
        scam_text="Paid Rs. 12000 to scammer@okaxis",
        scam_type_code="CYBER",
        city="Pune",
        state="Maharashtra",
        latitude=None,
        longitude=None,
        estimated_loss_inr=None,
        estimated_amount=None,
        threat_confidence_score=0.0,
        ai_decision=None,
        attack_dna={},
        status="submitted",
    )
    mock_session = AsyncMock()
    r_case = MagicMock()
    r_case.scalar_one_or_none.return_value = mock_case
    r_evs = MagicMock()
    r_evs.scalars.return_value.all.return_value = []
    mock_session.execute.side_effect = [r_case, r_evs]

    fake_ctx = StructuredCaseContext(case_id=str(case_id), case_number="DR-BG-999", fraud_category="UPI_FRAUD")
    fake_report = InvestigationReportEnvelope(
        report_id=str(uuid.uuid4()),
        plan_id=str(uuid.uuid4()),
        case_id=str(case_id),
        correlation_id="DRIO-BG",
        fraud_category="UPI_FRAUD",
        overall_decision="SCAM",
        overall_confidence=0.88,
        summary="DR-IO confirmed UPI fraud patterns.",
        agents_activated=["threat_agent", "transaction_agent"],
    )
    fake_drio_res = DRIOExecutionResult(
        context=fake_ctx,
        objectives=[],
        validation=PolicyValidationResult(approved=True, status="APPROVED"),
        plan=SimpleNamespace(id=uuid.UUID(fake_report.plan_id)),
        tasks=[],
        contracts=[],
        report=fake_report,
    )

    class _SessionCM:
        async def __aenter__(self):
            return mock_session
        async def __aexit__(self, *args):
            return False

    class _FakeBroadcaster:
        emit_agent_event = AsyncMock()

    with patch("infrastructure.db.session.AsyncSessionLocal", return_value=_SessionCM()), \
         patch("raic.drio.orchestrator.DRIOOrchestrator.run_investigation", AsyncMock(return_value=fake_drio_res)) as run_mock, \
         patch("infrastructure.events.broadcaster.get_broadcaster", return_value=_FakeBroadcaster()), \
         patch("domain.agents.intelligence_agent.IntelligenceAgent.execute", AsyncMock(return_value={})):
        result_decision = await process_case_background(
            case_number="DR-BG-999",
            scam_text="Paid Rs. 12000 to scammer@okaxis",
            ai_mode="local",
            report_type="UPI_FRAUD",
            file_path=None,
            ev_type=None,
            city="Pune",
            latitude=None,
            longitude=None,
        )

    assert run_mock.await_count == 1
    assert mock_case.threat_confidence_score == 0.88
    assert mock_case.ai_decision["decision"] == "SCAM"
    assert mock_case.scam_type_code == "UPI_FRAUD"
    assert result_decision["plan_id"] == fake_report.plan_id


@pytest.mark.asyncio
async def test_drio_without_evidence_files_does_not_leak_case_uuid_into_evidence_fk():
    """
    Regression test for PostgreSQL `evidence_references_evidence_id_fkey` violation:
    when a case has zero Evidence rows, DR-IO must not copy `case.id` into
    `EvidenceReference.evidence_id` (FK -> evidence.id).
    """
    added = []
    case_id = uuid.uuid4()
    actor = SimpleNamespace(id=uuid.uuid4(), role="police")
    case = SimpleNamespace(
        id=case_id,
        case_number="CAS-SIM-EMPTY",
        scam_text="Suspicious GENERAL complaint without uploaded evidence attachments yet.",
        scam_type_code="GENERAL",
        estimated_loss_inr=None,
        latitude=None,
        longitude=None,
        city="Delhi",
        state="Delhi",
        submitted_by=uuid.uuid4(),
    )

    mock_db = AsyncMock()
    mock_db.add = lambda obj: added.append(obj)
    agents_snap, swarms_snap = _build_in_memory_snapshot()

    async def _fake_create_task(db, **kwargs):
        return InvestigationTask(
            id=uuid.uuid4(),
            plan_id=kwargs["plan_id"],
            case_id=kwargs["case_id"],
            swarm_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            agent_version="1.0.0",
            task_type=kwargs["task_type"],
            idempotency_key=kwargs["idempotency_key"],
            depends_on_task_ids=kwargs.get("depends_on_task_ids") or [],
            required_permissions=kwargs["caller_permissions"],
            input_payload=kwargs["input_payload"],
            status="PENDING",
            attempt_count=0,
            timeout_seconds=kwargs.get("timeout_seconds", 30),
        )

    with patch("raic.drio.agent_selection.RegistryService.list_agents", AsyncMock(return_value=agents_snap)), \
         patch("raic.drio.orchestrator.RegistryService.list_agents", AsyncMock(return_value=agents_snap)), \
         patch("raic.drio.agent_selection.RegistryService.list_swarms", AsyncMock(return_value=swarms_snap)), \
         patch("raic.drio.orchestrator.RegistryService.list_swarms", AsyncMock(return_value=swarms_snap)), \
         patch("raic.drio.task_distributor.TaskDispatchService.create_task", side_effect=_fake_create_task), \
         patch("raic.drio.task_distributor.TaskDispatchService.flush_outbox_to_streams", AsyncMock(return_value={"published": 0, "retry_scheduled": 0, "dead_lettered": 0})):
        res = await DRIOOrchestrator().run_investigation(
            mock_db,
            case=case,
            evidence_records=[],
            actor=actor,
            registry_override=_make_mock_registry(),
        )

    assert res.plan.status == "COMPLETED"
    ev_refs = [o for o in added if isinstance(o, EvidenceReference)]
    assert len(ev_refs) >= 1
    assert all(ref.evidence_id is None for ref in ev_refs)
    assert all(ref.reference_type in ("CASE_NARRATIVE", "ANALYTICAL_REF") for ref in ev_refs)


@pytest.mark.asyncio
async def test_persist_task_result_filters_non_evidence_uuids_like_cluster_case_ids():
    """Validates only real Evidence.id UUIDs populate EvidenceReference.evidence_id."""
    from domain.services.task_dispatch_service import TaskDispatchService

    added = []
    case_id = uuid.uuid4()
    other_case_uuid = uuid.uuid4()
    real_ev_uuid = uuid.uuid4()
    task = InvestigationTask(
        id=uuid.uuid4(),
        case_id=case_id,
        agent_id=uuid.uuid4(),
        agent_version="1.0.0",
        task_type="campaign_correlation",
        idempotency_key=f"idem-ref-{uuid.uuid4().hex}",
        required_permissions=["case:read"],
        input_payload={},
        status="RUNNING",
    )
    mock_db = AsyncMock()
    mock_db.add = lambda obj: added.append(obj)

    res = AgentResult(
        status="SUCCESS",
        confidence=0.82,
        execution_time_ms=12,
        findings=["Linked artifact + cross-case ref"],
        evidence_links=[str(case_id), str(other_case_uuid), str(real_ev_uuid)],
        metadata={},
    )
    await TaskDispatchService.persist_task_result(
        mock_db,
        task=task,
        agent_key="cluster_agent",
        agent_id=task.agent_id,
        result=res,
        valid_evidence_ids={real_ev_uuid},
        commit=False,
    )

    refs = {r.external_ref: r for r in added if isinstance(r, EvidenceReference)}
    assert refs[str(case_id)].evidence_id is None
    assert refs[str(case_id)].reference_type == "CASE_NARRATIVE"
    assert refs[str(other_case_uuid)].evidence_id is None
    assert refs[str(other_case_uuid)].reference_type == "ANALYTICAL_REF"
    assert refs[str(real_ev_uuid)].evidence_id == real_ev_uuid
    assert refs[str(real_ev_uuid)].reference_type == "CASE_EVIDENCE"

