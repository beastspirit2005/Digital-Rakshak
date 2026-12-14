"""
Verification Suite: Automatic Swarm Routing, Citizen Badge Redaction & Admin Proximity Dispatch
===============================================================================================
Tests the end-to-end changes across:
  1. `citizen_triage_projector`: plain-language swarm badges + strict internal redaction.
  2. `cases.py` citizen routes (`GET /v1/cases/my`, `GET /v1/cases/{case_number}`): internals stripped.
  3. `analyze_case_with_drio`: pre-DR-IO loss/category hinting & counterfeit routing through DR-IO.
  4. `vis/role_executors.py` + `runtime/stream_consumer.py`: DR-VIS voice complaint triggers DR-IO
     and stream consumer processes `voice.complaint.submitted`.
  5. `proximity_recommendation` + `GET /v1/cases/{case_number}/recommended-officers`:
     ranks verified active officers by distance, jurisdiction & workload without auto-assigning.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.deps import get_current_user, get_db  # noqa: E402
from api.v1.cases import analyze_case_with_drio  # noqa: E402
from domain.models.case import Case, CaseStatus  # noqa: E402
from domain.models.registry import PlatformOutboxEvent  # noqa: E402
from domain.models.voice import VoiceAction  # noqa: E402
from domain.services.citizen_triage_projector import (  # noqa: E402
    build_citizen_swarm_badges,
    sanitize_ai_decision_for_citizen,
)
from domain.services.proximity_recommendation import recommend_officers_for_case  # noqa: E402
from main import app  # noqa: E402
from runtime.stream_consumer import StreamConsumer  # noqa: E402
from vis.role_executors import execute_confirmed_role_action  # noqa: E402


class _FakeResult:
    def __init__(self, items: List[Any]):
        self._items = items

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalars(self):
        return self

    def all(self):
        return list(self._items)


def _mock_db(queue_items: List[_FakeResult]) -> AsyncMock:
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    queue = list(queue_items)

    async def _exec(*args, **kwargs):
        if queue:
            return queue.pop(0)
        return _FakeResult([])

    db.execute = AsyncMock(side_effect=_exec)
    return db


def test_citizen_triage_projector_redacts_internals_and_maps_badges():
    raw_decision = {
        "decision": "SCAM",
        "confidence": 0.91,
        "scam_type_classification": "UPI_FRAUD",
        "threat_class": "UPI_FRAUD",
        "plan_id": str(uuid.uuid4()),
        "report_id": str(uuid.uuid4()),
        "swarms_activated": ["SWARM_01_UPI_FRAUD", "SWARM_04_EVIDENCE_FORENSICS"],
        "agents_activated": ["transaction_pattern_agent", "evidence_verification_agent"],
        "contradictions": [{"description": "internal conflict note"}],
        "missing_information": ["Internal investigator prompt"],
        "extracted_entities": {"upi_ids": ["fraud@okaxis"]},
        "unverified_intelligence_count": 3,
        "summary": "Likely unauthorized UPI payment request.",
        "ztivf_metrics": {"integrity_score": 0.85},
        "six_dim_score": {"financial_risk": 90},
    }

    sanitized = sanitize_ai_decision_for_citizen(
        raw_decision,
        scam_type_code="UPI_FRAUD",
        threat_confidence_score=0.91,
        case_status="under_review",
    )

    for hidden_key in (
        "plan_id",
        "report_id",
        "swarms_activated",
        "agents_activated",
        "contradictions",
        "missing_information",
        "extracted_entities",
        "unverified_intelligence_count",
    ):
        assert hidden_key not in sanitized

    assert sanitized["threat_class"] == "UPI_FRAUD"
    assert sanitized["ztivf_metrics"] == {"integrity_score": 0.85}
    assert sanitized["six_dim_score"] == {"financial_risk": 90}
    badges = sanitized["assigned_swarms"]
    assert [b["label"] for b in badges] == [
        "Financial & UPI Analysis",
        "Digital Evidence Verification",
    ]
    assert all("SWARM_" not in str(b) and "_agent" not in str(b) for b in badges)


@pytest.mark.asyncio
async def test_citizen_get_my_and_get_case_redact_drio_internals():
    citizen_id = uuid.uuid4()
    citizen = SimpleNamespace(id=citizen_id, email="cit@test.in", role="citizen")
    case_row = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="CAS-CIT101",
        created_at=datetime.now(timezone.utc),
        status=CaseStatus.under_review,
        priority="high",
        scam_type_code="PHISHING",
        scam_text="Fake bank login SMS with http://scam-link.example",
        assigned_phone=None,
        city="Bengaluru",
        state="Karnataka",
        victim_phone=None,
        victim_address=None,
        threat_confidence_score=0.88,
        assigned_to=None,
        timeline_events=[],
        attack_dna={},
        estimated_loss_inr=12000.0,
        fir_number=None,
        fir_registered=False,
        submitted_by=citizen_id,
        ai_decision={
            "decision": "SCAM",
            "confidence": 0.88,
            "threat_class": "PHISHING",
            "swarms_activated": ["SWARM_02_PHISHING", "SWARM_05_THREAT_INTEL"],
            "agents_activated": ["phishing_url_agent"],
            "plan_id": "secret-plan-uuid",
            "contradictions": [{"description": "hidden contradiction"}],
            "extracted_entities": {"urls": ["http://scam-link.example"]},
        },
    )

    try:
        db_my = _mock_db([_FakeResult([case_row])])
        app.dependency_overrides[get_db] = lambda: db_my
        app.dependency_overrides[get_current_user] = lambda: citizen
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res_my = await client.get("/api/v1/cases/my")
            assert res_my.status_code == 200
            c_payload = res_my.json()["cases"][0]
            assert [b["label"] for b in c_payload["assigned_swarms"]] == [
                "Phishing & Link Screening",
                "Threat & Advisory Matching",
            ]
            assert "plan_id" not in c_payload["ai_decision"]
            assert "agents_activated" not in c_payload["ai_decision"]
            assert "contradictions" not in c_payload["ai_decision"]

        db_one = _mock_db([_FakeResult([case_row])])
        app.dependency_overrides[get_db] = lambda: db_one
        with patch("core.case_access.can_user_access_case", return_value=(True, "")):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                res_one = await client.get("/api/v1/cases/CAS-CIT101")
                assert res_one.status_code == 200
                one_data = res_one.json()
                assert "agents_activated" not in one_data["ai_decision"]
                assert "plan_id" not in one_data["ai_decision"]
                assert one_data["assigned_swarms"][0]["label"] == "Phishing & Link Screening"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_proximity_recommendation_ranks_nearest_officer_and_requires_admin():
    case_obj = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="CAS-PROX01",
        city="Bengaluru",
        state="Karnataka",
        latitude=12.9716,
        longitude=77.5946,
        scam_type_code="UPI_FRAUD",
        assigned_to=None,
    )
    near_specialist = SimpleNamespace(
        id=uuid.uuid4(),
        full_name="Insp. Meera Rao",
        email="meera@police.gov.in",
        role="cyber_cell",
        station_name="Bengaluru Cyber Cell HQ",
        badge_number="KA-CC-101",
        designation="Cyber Inspector",
        station_phone_number="080-2222",
        city="Bengaluru",
        state="Karnataka",
        latitude=12.9818,
        longitude=77.5898,
        is_active=True,
        is_approved=True,
    )
    busy_same_city = SimpleNamespace(
        id=uuid.uuid4(),
        full_name="SI Vikram Singh",
        email="vikram@police.gov.in",
        role="police",
        station_name="Whitefield PS",
        badge_number="KA-PS-202",
        designation="Sub-Inspector",
        station_phone_number="080-3333",
        city="Bengaluru",
        state="Karnataka",
        latitude=12.9698,
        longitude=77.7500,
        is_active=True,
        is_approved=True,
    )
    far_officer = SimpleNamespace(
        id=uuid.uuid4(),
        full_name="Insp. Rajesh Patil",
        email="rajesh@police.gov.in",
        role="cyber_cell",
        station_name="Mumbai Cyber HQ",
        badge_number="MH-CC-303",
        designation="Cyber Inspector",
        station_phone_number="022-4444",
        city="Mumbai",
        state="Maharashtra",
        latitude=19.0760,
        longitude=72.8777,
        is_active=True,
        is_approved=True,
    )

    db = _mock_db([
        _FakeResult([]),  # OfficialLocation rows
        _FakeResult([far_officer, busy_same_city, near_specialist]),
        _FakeResult([(busy_same_city.id, 4), (near_specialist.id, 1)]),
    ])
    rec_payload = await recommend_officers_for_case(db, case=case_obj, limit=10)

    assert case_obj.assigned_to is None
    recs = rec_payload["recommendations"]
    assert len(recs) == 3
    assert recs[0]["name"] == "Insp. Meera Rao"
    assert recs[0]["recommended"] is True
    assert recs[0]["distance_km"] < 5.0
    assert recs[1]["name"] == "SI Vikram Singh"
    assert recs[2]["name"] == "Insp. Rajesh Patil"

    # API RBAC check: non-admin rejected, admin permitted
    admin_user = SimpleNamespace(id=uuid.uuid4(), role="admin", email="admin@rakshak.in")
    police_user = SimpleNamespace(id=uuid.uuid4(), role="police", email="pol@rakshak.in")
    try:
        app.dependency_overrides[get_db] = lambda: _mock_db([
            _FakeResult([case_obj]),
            _FakeResult([]),
            _FakeResult([near_specialist]),
            _FakeResult([]),
        ])
        app.dependency_overrides[get_current_user] = lambda: police_user
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_denied = await client.get("/api/v1/cases/CAS-PROX01/recommended-officers")
            assert r_denied.status_code == 403

        app.dependency_overrides[get_current_user] = lambda: admin_user
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_ok = await client.get("/api/v1/cases/CAS-PROX01/recommended-officers")
            assert r_ok.status_code == 200
            assert r_ok.json()["recommendations"][0]["id"] == str(near_specialist.id)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_drvis_voice_complaint_triggers_drio_and_stream_consumer_accepts_event():
    citizen = SimpleNamespace(id=uuid.uuid4(), role="citizen", email="cit@test.in")
    action = VoiceAction(
        id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        user_id=citizen.id,
        role_snapshot="citizen",
        action_type="SUBMIT_COMPLAINT_DRAFT",
        tool_name="prepare_complaint_submission",
        arguments_sanitized={
            "scam_category": "UPI_FINANCIAL_FRAUD",
            "scam_text": "Lost Rs 5000 via fake UPI collect request to scammer@okicici.",
            "estimated_loss_inr": 5000.0,
            "city": "Bengaluru",
        },
        requires_confirmation=True,
        status="PENDING_CONFIRMATION",
    )
    db = _mock_db([])

    async def _fake_analyze(_db, *, case, **kwargs):
        case.status = CaseStatus.under_review
        case.scam_type_code = "UPI_FRAUD"
        return {
            "decision": "SCAM",
            "confidence": 0.9,
            "swarms_activated": ["SWARM_01_UPI_FRAUD", "SWARM_04_EVIDENCE_FORENSICS"],
        }

    with patch("api.v1.cases.analyze_case_with_drio", new=AsyncMock(side_effect=_fake_analyze)) as mocked_analyze:
        summary = await execute_confirmed_role_action(db, action=action, user=citizen)

    assert mocked_analyze.await_count == 1
    assert summary["workflow_state"] == "COMPLAINT_SUBMITTED"
    assert summary["case_status"] == CaseStatus.under_review.value
    assert [b["label"] for b in summary["assigned_swarms"]] == [
        "Financial & UPI Analysis",
        "Digital Evidence Verification",
    ]
    outbox_events = [c.args[0] for c in db.add.call_args_list if isinstance(c.args[0], PlatformOutboxEvent)]
    assert any(ev.event_type == "voice.complaint.submitted" for ev in outbox_events)

    consumer = StreamConsumer()
    stream_res = await consumer.process_event_direct({
        "event_id": str(uuid.uuid4()),
        "event_type": "voice.complaint.submitted",
        "source": "internal",
        "payload": {"case_number": summary["case_number"]},
    })
    assert stream_res == {"status": "processed", "event_type": "voice.complaint.submitted"}


@pytest.mark.asyncio
async def test_analyze_case_with_drio_enriches_before_orchestrator_and_routes_counterfeit():
    case_obj = Case(
        id=uuid.uuid4(),
        case_number="CAS-CF100",
        submitted_by=uuid.uuid4(),
        scam_text="Counterfeit currency note photo submitted for Rs 2000 loss",
        scam_type_code=None,
        estimated_loss_inr=None,
        estimated_amount=None,
        attack_dna={},
        city="Mumbai",
        latitude=None,
        longitude=None,
        threat_confidence_score=0.0,
        ai_decision={},
        status=CaseStatus.submitted.value,
    )
    db = _mock_db([_FakeResult([])])

    captured_call: dict[str, Any] = {}

    async def _fake_run_investigation(_db, *, case, **kwargs):
        captured_call["scam_type_before_drio"] = case.scam_type_code
        captured_call["loss_before_drio"] = case.estimated_loss_inr
        captured_call["lat_before_drio"] = case.latitude
        captured_call["extra_metadata"] = kwargs.get("extra_metadata")
        return SimpleNamespace(
            plan=SimpleNamespace(id=uuid.uuid4()),
            context=SimpleNamespace(fraud_category="GENERAL_CYBERCRIME", extracted_entities={}),
            swarms_activated=["SWARM_04_EVIDENCE_FORENSICS"],
            report=SimpleNamespace(
                report_id=str(uuid.uuid4()),
                overall_decision="SUSPICIOUS",
                overall_confidence=0.84,
                agents_activated=["vision_agent", "evidence_verification_agent"],
                verified_findings=[],
                analytical_inferences=[],
                unverified_intelligence=[],
                contradictions=[],
                missing_information=[],
                summary="Forensic screening completed.",
                human_review_status="PENDING_REVIEW",
            ),
        )

    fake_broadcaster = SimpleNamespace(emit_agent_event=AsyncMock())
    fake_orch = SimpleNamespace(run_investigation=AsyncMock(side_effect=_fake_run_investigation))
    fake_intel = SimpleNamespace(execute=AsyncMock(return_value={}))
    fake_vision = SimpleNamespace(execute=AsyncMock(return_value={
        "decision": "Suspected counterfeit ink pattern.",
        "confidence": 0.92,
        "threat_class": "Counterfeit Note",
    }))

    with (
        patch("infrastructure.events.broadcaster.get_broadcaster", return_value=fake_broadcaster),
        patch("raic.drio.orchestrator.DRIOOrchestrator", return_value=fake_orch),
        patch("domain.agents.intelligence_agent.IntelligenceAgent", return_value=fake_intel),
        patch("domain.agents.vision_agent.VisionAgent", return_value=fake_vision),
    ):
        fused = await analyze_case_with_drio(
            db,
            case=case_obj,
            scam_text=case_obj.scam_text,
            ai_mode="auto",
            report_type="counterfeit",
            file_path="note_sample.jpg",
            ev_type="screenshot",
            city="Mumbai",
            latitude=None,
            longitude=None,
            intake_channel="counterfeit_form",
        )

    assert captured_call["scam_type_before_drio"] == "COUNTERFEIT_CURRENCY"
    assert captured_call["loss_before_drio"] == 2000.0
    assert captured_call["lat_before_drio"] == pytest.approx(19.0760)
    assert captured_call["extra_metadata"]["report_type"] == "counterfeit"
    assert fused["swarms_activated"] == ["SWARM_04_EVIDENCE_FORENSICS"]
    assert fused["threat_class"] == "Counterfeit Note"


@pytest.mark.asyncio
async def test_verify_case_survives_rlhf_vector_failure_and_handles_false_positive():
    case_row = Case(
        id=uuid.uuid4(),
        case_number="CAS-08200BE4",
        submitted_by=uuid.uuid4(),
        scam_text="Suspicious UPI collect request for Rs 4500",
        threat_confidence_score=0.71,
        ai_decision={"decision": "Suspicious UPI Fraud", "confidence": 0.71},
        timeline_events=[],
        status=CaseStatus.resolved.value,
    )
    admin_user = SimpleNamespace(
        id=uuid.uuid4(),
        email="admin2@digitalrakshak.in",
        full_name="Admin Two",
        role="admin",
    )
    citizen_user = SimpleNamespace(id=uuid.uuid4(), email="cit@test.in", role="citizen")

    # Simulate first commit (case update) succeeding, second commit (MistakeCorrection pgvector) failing on Neon/Vercel
    from sqlalchemy.orm.attributes import instance_state

    db = _mock_db([_FakeResult([case_row])])
    commit_calls = {"count": 0}
    captured_ai_decision = {}

    async def _commit_side_effect():
        commit_calls["count"] += 1
        if commit_calls["count"] == 1:
            captured_ai_decision.update(case_row.ai_decision or {})
        if commit_calls["count"] == 2:
            raise RuntimeError('relation "mistake_corrections" does not exist')

    async def _rollback_side_effect():
        # Mirror SQLAlchemy AsyncSession.rollback(): expire all ORM attributes on identity-mapped objects
        instance_state(case_row)._expire(case_row.__dict__, set())

    db.commit = AsyncMock(side_effect=_commit_side_effect)
    db.rollback = AsyncMock(side_effect=_rollback_side_effect)

    try:
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: citizen_user
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_forbidden = await client.post(
                "/api/v1/cases/CAS-08200BE4/verify",
                data={"correction": "VERIFIED_TRUE_POSITIVE"},
            )
            assert r_forbidden.status_code == 403

        app.dependency_overrides[get_current_user] = lambda: admin_user
        with patch("core.case_access.record_audit_event_safe", AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_ok = await client.post(
                    "/api/v1/cases/CAS-08200BE4/verify",
                    data={"correction": "VERIFIED_TRUE_POSITIVE"},
                )
                assert r_ok.status_code == 200
                body = r_ok.json()
                assert body["case_number"] == "CAS-08200BE4"
                assert body["status"] == CaseStatus.verified.value
                assert body["confidence"] == 0.99
                assert body["rlhf_logged"] is False
                assert db.rollback.await_count == 1
                assert captured_ai_decision["human_verification"]["status"] == "VERIFIED_TRUE_POSITIVE"

        # Verify FLAGGED_FALSE_POSITIVE handling: unassigned non-intake denied for other officers, allowed for assigned officer
        case_row_fp = Case(
            id=uuid.uuid4(),
            case_number="CAS-08200BE4",
            submitted_by=uuid.uuid4(),
            scam_text="Suspicious UPI collect request for Rs 4500",
            threat_confidence_score=0.99,
            ai_decision={"decision": "[OFFICIAL VERIFIED] Suspicious UPI Fraud", "confidence": 0.99},
            timeline_events=[],
            status=CaseStatus.verified.value,
        )
        cyber_officer = SimpleNamespace(
            id=uuid.uuid4(),
            email="cc@police.gov.in",
            full_name="Cyber Inspector",
            role="cyber_cell",
        )
        other_officer = SimpleNamespace(
            id=uuid.uuid4(),
            email="other@police.gov.in",
            full_name="Other Officer",
            role="police",
        )
        db_denied = _mock_db([_FakeResult([case_row_fp])])
        app.dependency_overrides[get_db] = lambda: db_denied
        app.dependency_overrides[get_current_user] = lambda: other_officer
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_bola = await client.post(
                "/api/v1/cases/CAS-08200BE4/verify",
                data={"correction": "FLAGGED_FALSE_POSITIVE: Unauthorized test"},
            )
            assert r_bola.status_code == 403

        case_row_fp.assigned_to = cyber_officer.id
        db_fp = _mock_db([_FakeResult([case_row_fp])])
        app.dependency_overrides[get_db] = lambda: db_fp
        app.dependency_overrides[get_current_user] = lambda: cyber_officer
        with patch("core.case_access.record_audit_event_safe", AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_fp = await client.post(
                    "/api/v1/cases/CAS-08200BE4/verify",
                    data={"correction": "FLAGGED_FALSE_POSITIVE: Authorized self transfer"},
                )
                assert r_fp.status_code == 200
                fp_body = r_fp.json()
                assert fp_body["status"] == CaseStatus.closed.value
                assert fp_body["confidence"] == 0.05
                assert case_row_fp.ai_decision["human_verification"]["status"] == "FLAGGED_FALSE_POSITIVE"
    finally:
        app.dependency_overrides.clear()


def test_vector_fallback_serializes_lists_for_asyncpg():
    from infrastructure.db.knowledge import Vector

    vec = Vector(3)
    bind = getattr(vec, "bind_processor", None)
    if bind is not None:
        proc = bind(None)
        if proc is not None:
            assert proc([0.1, 0.2, 0.3]) == "[0.1,0.2,0.3]"

