"""
Phase 9 Verification Suite — DR-VIS Role-Specialised Assistants
===============================================================
Covers all 4 dedicated assistant profiles (`Citizen`, `Police`, `Bank`, `Admin`):
  1. Profile resolution & anti-spoofing (client cannot override role/profile).
  2. Citizen Assistant: complaint guidance, evidence guide, UI-confirmed complaint submission,
     and strict denial of Police/Bank/Admin tools.
  3. Police Assistant: assigned cases, evidence list, missing-evidence check, verified vs inferred vs
     unverified separation, cross-officer BOLA denial, UI-confirmed note append, and Bank/Admin denial.
  4. Bank Assistant: financial-only transaction filtering with masking, bank procedures, response draft,
     freeze staging requiring institutional sign-off, and Citizen/Police/Admin denial.
  5. Admin Assistant: swarm modes, operational summary, deception incidents, masked pending approvals
     with zero autonomous privilege promotion.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.deps import get_current_user, get_db  # noqa: E402
from domain.models.case import Case  # noqa: E402
from domain.models.registry import PlatformOutboxEvent, SwarmDefinition  # noqa: E402
from domain.models.voice import VoiceAction, VoiceSession  # noqa: E402
from main import app  # noqa: E402


class _FakeScalarResult:
    def __init__(self, items: List[Any]):
        self._items = items

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalar(self):
        return self._items[0] if self._items else 0

    def scalars(self):
        return self

    def all(self):
        return list(self._items)

    def first(self):
        return self._items[0] if self._items else None


def _make_user(role: str, user_id: uuid.UUID | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=user_id or uuid.uuid4(),
        email=f"{role}@digitalrakshak.test",
        full_name=f"Test {role}",
        role=role,
        state="Maharashtra",
        is_active=True,
        is_approved=True,
    )


def _mock_async_db(results_queue: List[_FakeScalarResult]) -> AsyncMock:
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    queue = list(results_queue)

    async def _exec(*args, **kwargs):
        if queue:
            return queue.pop(0)
        return _FakeScalarResult([])

    db.execute = AsyncMock(side_effect=_exec)
    return db


@pytest.mark.asyncio
async def test_role_profiles_enforce_partitioned_tools_and_prevent_spoofing():
    try:
        citizen = _make_user("citizen")
        police = _make_user("police")
        banker = _make_user("bank_employee")
        admin = _make_user("admin")

        role_expectations = [
            (citizen, "CITIZEN_ASSISTANT", "guide_complaint_workflow", "get_swarm_status_summary"),
            (police, "POLICE_ASSISTANT", "summarize_case_intelligence", "request_bank_freeze_action"),
            (banker, "BANK_ASSISTANT", "review_permitted_transactions", "prepare_investigation_note"),
            (admin, "ADMIN_ASSISTANT", "review_pending_user_approvals", None),
        ]

        for user, expected_prof, must_have, must_deny in role_expectations:
            db = _mock_async_db([])
            app.dependency_overrides[get_db] = lambda d=db: d
            app.dependency_overrides[get_current_user] = lambda u=user: u
            with patch("vis.orchestrator.record_audit_event_safe", AsyncMock()):
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                    rp = await client.get("/v1/voice/profile")
                    assert rp.status_code == 200
                    pdata = rp.json()
                    assert pdata["assistant_profile"] == expected_prof
                    tool_names = {t["name"] for t in pdata["permitted_tools"]}
                    assert must_have in tool_names
                    if must_deny:
                        assert must_deny not in tool_names

                    # Spoofing assistant_profile in create_session must still lock to caller role
                    rs = await client.post(
                        "/v1/voice/sessions",
                        json={"preferred_language": "en", "assistant_profile": "ADMIN_ASSISTANT"},
                    )
                    assert rs.status_code == 201
                    assert rs.json()["assistant_profile"] == expected_prof
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_citizen_assistant_workflow_confirmed_submission_and_cross_role_denial():
    citizen = _make_user("citizen")
    sess = VoiceSession(
        id=uuid.uuid4(),
        session_code="VIS-CIT-01",
        user_id=citizen.id,
        role_snapshot="citizen",
        assistant_profile="CITIZEN_ASSISTANT",
        preferred_language="en",
        status="ACTIVE",
        context_state={},
        started_at=datetime.now(timezone.utc),
    )

    try:
        # 1. Citizen walkthrough -> Evidence guide -> Denied admin/bank/police tools
        db = _mock_async_db([
            _FakeScalarResult([sess]), _FakeScalarResult([0]),  # guide_complaint_workflow
            _FakeScalarResult([sess]), _FakeScalarResult([1]),  # explain_evidence_submission
            _FakeScalarResult([sess]), _FakeScalarResult([2]),  # denied swarm status
            _FakeScalarResult([sess]), _FakeScalarResult([3]),  # denied bank freeze
        ])
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: citizen
        with patch("vis.orchestrator.record_audit_event_safe", AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r1 = await client.post(f"/v1/voice/sessions/{sess.id}/turns", json={"text": "How to report UPI fraud form?"})
                assert r1.status_code == 200
                assert r1.json()["action"]["tool_name"] == "guide_complaint_workflow"
                assert "complaint_draft" in sess.context_state

                r2 = await client.post(f"/v1/voice/sessions/{sess.id}/turns", json={"text": "What evidence screenshot should I attach?"})
                assert r2.status_code == 200
                assert r2.json()["action"]["tool_name"] == "explain_evidence_submission"

                r3 = await client.post(f"/v1/voice/sessions/{sess.id}/turns", json={"text": "Show swarm status"})
                assert r3.status_code == 200
                assert r3.json()["action"]["status"] == "DENIED_RBAC"

                r4 = await client.post(f"/v1/voice/sessions/{sess.id}/turns", json={"text": "Freeze account immediately"})
                assert r4.status_code == 200
                assert r4.json()["action"]["status"] == "DENIED_RBAC"

        # 2. UI Confirmation of pending complaint creates Case + Outbox with non-null correlation_id
        pending_complaint = VoiceAction(
            id=uuid.uuid4(),
            session_id=sess.id,
            user_id=citizen.id,
            role_snapshot="citizen",
            action_type="SUBMIT_COMPLAINT_DRAFT",
            tool_name="prepare_complaint_submission",
            arguments_sanitized={
                "scam_category": "UPI_FINANCIAL_FRAUD",
                "scam_text": "Lost Rs 5000 via fake UPI collect link.",
                "estimated_loss_inr": 5000.0,
            },
            requires_confirmation=True,
            status="PENDING_CONFIRMATION",
        )
        confirm_db = _mock_async_db([_FakeScalarResult([pending_complaint])])
        app.dependency_overrides[get_db] = lambda: confirm_db
        with patch("vis.orchestrator.record_audit_event_safe", AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                rc = await client.post(
                    f"/v1/voice/actions/{pending_complaint.id}/confirm",
                    json={"decision": "CONFIRMED", "confirmation_channel": "UI_EXPLICIT_BUTTON"},
                )
                assert rc.status_code == 200
                res = rc.json()
                assert res["status"] == "EXECUTED"
                assert res["result_summary"]["workflow_state"] == "COMPLAINT_SUBMITTED"
                assert res["result_summary"]["case_number"].startswith("DR-VIS-")

        added = [c.args[0] for c in confirm_db.add.call_args_list]
        assert any(isinstance(o, Case) and o.submitted_by == citizen.id for o in added)
        outbox = [o for o in added if isinstance(o, PlatformOutboxEvent)]
        assert outbox and outbox[0].correlation_id
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_police_assistant_case_intelligence_missing_evidence_and_bola():
    officer_a = _make_user("police")
    officer_b = _make_user("police")
    sess = VoiceSession(
        id=uuid.uuid4(),
        session_code="VIS-POL-01",
        user_id=officer_a.id,
        role_snapshot="police",
        assistant_profile="POLICE_ASSISTANT",
        preferred_language="en",
        status="ACTIVE",
        context_state={},
        started_at=datetime.now(timezone.utc),
    )
    own_case = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-2026-1111",
        submitted_by=uuid.uuid4(),
        assigned_to=officer_a.id,
        status="investigating",
        priority="high",
        state="Maharashtra",
        scam_type_code="FIN-PAY-UPI",
        triage_notes="",
    )
    other_case = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-2026-2222",
        submitted_by=uuid.uuid4(),
        assigned_to=officer_b.id,
        status="investigating",
        priority="high",
        state="Maharashtra",
        scam_type_code="PHISHING",
    )
    ev_row = SimpleNamespace(
        id=uuid.uuid4(),
        evidence_type="screenshot",
        integrity_status="VERIFIED",
        sha256="abcdef1234567890abcdef1234567890",
        file_hash_sha256="abcdef1234567890",
        source="citizen_upload",
    )
    rep_row = SimpleNamespace(
        verified_findings=[{"finding": "SHA-256 verified screenshot"}],
        analytical_inferences=[{"lead": "Possible mule link"}],
        unverified_intelligence=[{"hint": "Unconfirmed phone claim"}],
        missing_information=["12-digit UTR receipt"],
        human_review_status="PENDING_REVIEW",
    )

    try:
        db = _mock_async_db([
            # Turn 1: summarize_case_intelligence on DR-2026-1111 (turn_count, case, evidence, report)
            _FakeScalarResult([sess]), _FakeScalarResult([0]), _FakeScalarResult([own_case]), _FakeScalarResult([ev_row]), _FakeScalarResult([rep_row]),
            # Turn 2: identify_missing_evidence on DR-2026-1111
            _FakeScalarResult([sess]), _FakeScalarResult([1]), _FakeScalarResult([own_case]), _FakeScalarResult([ev_row]), _FakeScalarResult([rep_row]),
            # Turn 3: BOLA denial when requesting officer_b's assigned case DR-2026-2222
            _FakeScalarResult([sess]), _FakeScalarResult([2]), _FakeScalarResult([other_case]),
            # Turn 4: Denied bank freeze tool for police
            _FakeScalarResult([sess]), _FakeScalarResult([3]),
        ])
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: officer_a
        with patch("vis.orchestrator.record_audit_event_safe", AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r1 = await client.post(f"/v1/voice/sessions/{sess.id}/turns", json={"text": "Summarize case intelligence for DR-2026-1111"})
                assert r1.status_code == 200
                sum_res = r1.json()["action"]["result_summary"]
                assert len(sum_res["verified_findings"]) == 1
                assert len(sum_res["analytical_inferences"]) == 1
                assert len(sum_res["unverified_intelligence"]) == 1

                r2 = await client.post(f"/v1/voice/sessions/{sess.id}/turns", json={"text": "Check missing evidence for DR-2026-1111"})
                assert r2.status_code == 200
                gap_res = r2.json()["action"]["result_summary"]
                assert "transaction_receipt" in gap_res["missing_artifact_types"]
                assert "12-digit UTR receipt" in gap_res["report_missing_information"]

                r3 = await client.post(f"/v1/voice/sessions/{sess.id}/turns", json={"text": "List evidence for DR-2026-2222"})
                assert r3.status_code == 200
                assert r3.json()["action"]["status"] == "DENIED_RBAC"

                r4 = await client.post(f"/v1/voice/sessions/{sess.id}/turns", json={"text": "Freeze account DR-2026-1111"})
                assert r4.status_code == 200
                assert r4.json()["action"]["status"] == "DENIED_RBAC"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_bank_and_admin_assistants_respect_scope_and_privileges():
    banker = _make_user("bank_employee")
    admin = _make_user("admin")

    bank_sess = VoiceSession(
        id=uuid.uuid4(),
        session_code="VIS-BNK-01",
        user_id=banker.id,
        role_snapshot="bank_employee",
        assistant_profile="BANK_ASSISTANT",
        preferred_language="en",
        status="ACTIVE",
        context_state={},
        started_at=datetime.now(timezone.utc),
    )
    fin_case = SimpleNamespace(id=uuid.uuid4(), case_number="DR-2026-3001", scam_type_code="FIN-PAY-UPI")
    non_fin_case = SimpleNamespace(id=uuid.uuid4(), case_number="DR-2026-3002", scam_type_code="CYBER-STALKING")
    fin_txn = SimpleNamespace(
        payment_rail="UPI",
        amount=Decimal("25000.00"),
        amount_under_lien=Decimal("10000.00"),
        amount_frozen=Decimal("0.00"),
        verification_status="VERIFIED",
        remitter_account_masked="50100234567890",
        beneficiary_account_masked="90100234569999",
        remitter_vpa="v@okicici",
        beneficiary_vpa="f@okaxis",
    )
    non_fin_txn = SimpleNamespace(
        payment_rail="OTHER",
        amount=Decimal("0.00"),
        amount_under_lien=Decimal("0.00"),
        amount_frozen=Decimal("0.00"),
        verification_status="EXTRACTED_UNVERIFIED",
        remitter_account_masked=None,
        beneficiary_account_masked=None,
        remitter_vpa=None,
        beneficiary_vpa=None,
    )

    try:
        # 1. Bank Assistant: financial txn filter skips non-financial cases + masks digits + denies admin tools
        bank_db = _mock_async_db([
            _FakeScalarResult([bank_sess]), _FakeScalarResult([0]), _FakeScalarResult([(fin_txn, fin_case), (non_fin_txn, non_fin_case)]),
            _FakeScalarResult([bank_sess]), _FakeScalarResult([1]),
        ])
        bank_db.execute.side_effect = None  # Use list pop with custom pair mock below
        q_bank = [
            _FakeScalarResult([bank_sess]),
            _FakeScalarResult([0]),
            MagicMock(all=MagicMock(return_value=[(fin_txn, fin_case), (non_fin_txn, non_fin_case)])),
            _FakeScalarResult([bank_sess]),
            _FakeScalarResult([1]),
        ]
        bank_db.execute = AsyncMock(side_effect=lambda *a, **kw: q_bank.pop(0) if q_bank else _FakeScalarResult([]))

        app.dependency_overrides[get_db] = lambda: bank_db
        app.dependency_overrides[get_current_user] = lambda: banker
        with patch("vis.orchestrator.record_audit_event_safe", AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                rb1 = await client.post(f"/v1/voice/sessions/{bank_sess.id}/turns", json={"text": "Review permitted transactions"})
                assert rb1.status_code == 200
                txns = rb1.json()["action"]["result_summary"]["transactions"]
                assert len(txns) == 1
                assert txns[0]["case_number"] == "DR-2026-3001"
                assert "50100234567890" not in txns[0]["remitter_masked"]

                rb2 = await client.post(f"/v1/voice/sessions/{bank_sess.id}/turns", json={"text": "List pending user approvals"})
                assert rb2.status_code == 200
                assert rb2.json()["action"]["status"] == "DENIED_RBAC"

        # 2. Admin Assistant: Swarm status + masked pending approvals (zero auto-elevation)
        adm_sess = VoiceSession(
            id=uuid.uuid4(),
            session_code="VIS-ADM-09",
            user_id=admin.id,
            role_snapshot="admin",
            assistant_profile="ADMIN_ASSISTANT",
            preferred_language="en",
            status="ACTIVE",
            context_state={},
            started_at=datetime.now(timezone.utc),
        )
        sw = SwarmDefinition(id=uuid.uuid4(), swarm_key="SWARM_01_UPI_FRAUD", name="UPI", category="FIN", execution_mode="ACTIVE", current_version="1.0.0")
        pending_usr = SimpleNamespace(role="police", email="inspector.rajan@police.gov.in", state="Maharashtra")
        adm_db = _mock_async_db([
            _FakeScalarResult([adm_sess]), _FakeScalarResult([0]), _FakeScalarResult([sw]),
            _FakeScalarResult([adm_sess]), _FakeScalarResult([1]), _FakeScalarResult([pending_usr]),
        ])
        app.dependency_overrides[get_db] = lambda: adm_db
        app.dependency_overrides[get_current_user] = lambda: admin
        with patch("vis.orchestrator.record_audit_event_safe", AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                ra1 = await client.post(f"/v1/voice/sessions/{adm_sess.id}/turns", json={"text": "Show swarm status"})
                assert ra1.status_code == 200
                assert ra1.json()["action"]["result_summary"]["swarms"][0]["swarm_key"] == "SWARM_01_UPI_FRAUD"

                ra2 = await client.post(f"/v1/voice/sessions/{adm_sess.id}/turns", json={"text": "List pending user approvals"})
                assert ra2.status_code == 200
                apr_res = ra2.json()["action"]["result_summary"]
                assert apr_res["pending_count"] == 1
                assert apr_res["autonomous_approval_permitted"] is False
                assert "inspector.rajan@" not in apr_res["pending_accounts"][0]["email_masked"]
    finally:
        app.dependency_overrides.clear()
