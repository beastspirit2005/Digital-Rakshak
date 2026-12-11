"""
Phase 1 Platform Security Closure & Stage 4 Bridge Shadow Verification Suite
=============================================================================
Verifies all Track B non-Guardian security hardening items and confirms that
Stage 4 Guardian telemetry bridge operates without importing legacy `guardian/`.
"""

from __future__ import annotations

import json
import os
import ssl
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from api.deps import get_current_user, get_db
from api.v1.evidence import _check_evidence_access, verify_evidence_integrity
from api.v1.graph import get_network
from api.v1.internal_sweeper import verify_scheduler_secret
from api.v1.transactions import (
    _verify_account_network_access,
    _verify_transaction_access,
    get_attack_campaigns,
    get_risk_feed,
    ingest_transaction,
)
from core.case_access import can_user_access_case
from core.config import settings
from core.security import create_access_token, decode_access_token, is_token_revoked, revoke_token_payload
from domain.models.transaction import Transaction
from domain.services.evidence_integrity_service import EvidenceIntegrityService
from main import app


def _make_user(role: str, *, state: str | None = None, user_id: uuid.UUID | None = None):
    return SimpleNamespace(
        id=user_id or uuid.uuid4(),
        email=f"{role}_{uuid.uuid4().hex[:6]}@digitalrakshak.test",
        full_name=f"Test {role}",
        role=role,
        state=state,
        phone=None,
        is_active=True,
        is_approved=True,
    )


# ── 1. Scoped Case & Evidence Access (BOLA Prevention) ────────────────────────

def test_case_access_isolates_assigned_investigators_and_jurisdiction():
    officer_a = _make_user("police", state="Delhi")
    officer_b = _make_user("police", state="Delhi")
    admin = _make_user("admin")
    citizen_owner = _make_user("citizen")
    other_citizen = _make_user("citizen")

    assigned_case = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-CASE-101",
        submitted_by=citizen_owner.id,
        assigned_to=officer_a.id,
        status="investigating",
        state="Delhi",
        scam_type_code="PHISHING",
    )

    assert can_user_access_case(assigned_case, officer_a)[0] is True
    assert can_user_access_case(assigned_case, officer_b)[0] is False
    assert can_user_access_case(assigned_case, admin)[0] is True
    assert can_user_access_case(assigned_case, citizen_owner)[0] is True
    assert can_user_access_case(assigned_case, other_citizen)[0] is False

    # Unassigned intake case must match state jurisdiction for `police`
    unassigned_maharashtra = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="DR-CASE-102",
        submitted_by=citizen_owner.id,
        assigned_to=None,
        status="submitted",
        state="Maharashtra",
        scam_type_code="FIN-PAY-UPI",
    )
    officer_mh = _make_user("police", state="Maharashtra")
    assert can_user_access_case(unassigned_maharashtra, officer_a)[0] is False
    assert can_user_access_case(unassigned_maharashtra, officer_mh)[0] is True


@pytest.mark.asyncio
async def test_evidence_blocks_unattached_snooping_and_cross_investigator_access():
    officer_a = _make_user("police", state="Delhi")
    officer_b = _make_user("police", state="Delhi")
    citizen_a = _make_user("citizen")

    # 1. Unattached citizen evidence cannot be opened by police
    unattached_ev = SimpleNamespace(
        id=uuid.uuid4(),
        case_id=None,
        evidence_owner=citizen_a.id,
    )
    with pytest.raises(HTTPException) as exc1:
        await _check_evidence_access(unattached_ev, officer_a, AsyncMock())
    assert exc1.value.status_code == 403

    # 2. Evidence on case assigned to Officer A is forbidden to Officer B
    attached_ev = SimpleNamespace(
        id=uuid.uuid4(),
        case_id=uuid.uuid4(),
        evidence_owner=citizen_a.id,
    )
    case_assigned_to_a = SimpleNamespace(
        id=attached_ev.case_id,
        case_number="DR-CASE-EVID-1",
        submitted_by=citizen_a.id,
        assigned_to=officer_a.id,
        status="investigating",
        state="Delhi",
        scam_type_code="FIN-PAY-UPI",
    )
    mock_res = MagicMock()
    mock_res.scalars.return_value.first.return_value = case_assigned_to_a
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_res
    mock_db.add = MagicMock()

    with pytest.raises(HTTPException) as exc2:
        await _check_evidence_access(attached_ev, officer_b, mock_db)
    assert exc2.value.status_code == 403

    # Officer A succeeds
    await _check_evidence_access(attached_ev, officer_a, mock_db)


@pytest.mark.asyncio
async def test_evidence_verify_endpoint_enforces_access_control():
    """POST /v1/evidence/{id}/verify previously lacked _check_evidence_access."""
    citizen_owner = _make_user("citizen")
    intruder_citizen = _make_user("citizen")

    target_ev = SimpleNamespace(
        id=uuid.uuid4(),
        case_id=None,
        evidence_owner=citizen_owner.id,
    )
    mock_res = MagicMock()
    mock_res.scalars.return_value.first.return_value = target_ev
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_res

    with pytest.raises(HTTPException) as exc:
        await verify_evidence_integrity(
            evidence_id=target_ev.id,
            db=mock_db,
            user=intruder_citizen,
        )
    assert exc.value.status_code == 403


# ── 2. Scoped Transactions & Graph Endpoints ──────────────────────────────────

@pytest.mark.asyncio
async def test_transactions_bulk_switch_and_feed_block_citizen_and_police():
    citizen = _make_user("citizen")
    police = _make_user("police")

    for caller in (citizen, police):
        with pytest.raises(HTTPException) as exc_ingest:
            await ingest_transaction(
                payload=MagicMock(),
                background_tasks=MagicMock(),
                db=AsyncMock(),
                user=caller,
            )
        assert exc_ingest.value.status_code == 403

        with pytest.raises(HTTPException) as exc_feed:
            await get_risk_feed(db=AsyncMock(), user=caller)
        assert exc_feed.value.status_code == 403

        with pytest.raises(HTTPException) as exc_camp:
            await get_attack_campaigns(db=AsyncMock(), user=caller)
        assert exc_camp.value.status_code == 403


@pytest.mark.asyncio
async def test_police_transaction_and_account_network_require_accessible_case():
    officer_a = _make_user("police")
    officer_b = _make_user("police")
    txn = Transaction(
        id=uuid.uuid4(),
        transaction_id="TXN-SCOPED-999",
        account_id="ACC-TARGET-1",
        beneficiary_id="mule@ybl",
        amount=50000.0,
        raw_metadata={"escalated_case_number": "CASE-TXN-2026-001"},
    )

    # Case assigned strictly to Officer A
    case_a = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="CASE-TXN-2026-001",
        submitted_by=uuid.uuid4(),
        assigned_to=officer_a.id,
        status="investigating",
        state="Delhi",
        scam_type_code="FIN-TXN-UPI",
    )

    mock_case_res = MagicMock()
    mock_case_res.scalar_one_or_none.return_value = case_a
    mock_case_list_res = MagicMock()
    mock_case_list_res.scalars.return_value.all.return_value = [case_a]
    mock_db = AsyncMock()
    mock_db.execute.side_effect = [
        mock_case_res,
        mock_case_list_res,
        mock_case_res,
        mock_case_list_res,
    ]

    # Officer A succeeds; Officer B rejected with 403
    await _verify_transaction_access(mock_db, txn, officer_a)
    with pytest.raises(HTTPException) as exc:
        await _verify_transaction_access(mock_db, txn, officer_b)
    assert exc.value.status_code == 403

    # Account network lookup similarly requires accessible case for police
    mock_empty = MagicMock()
    mock_empty.scalars.return_value.all.return_value = []
    mock_db2 = AsyncMock()
    mock_db2.execute.return_value = mock_empty
    with pytest.raises(HTTPException) as exc_net:
        await _verify_account_network_access(mock_db2, "ACC-UNLINKED", officer_b)
    assert exc_net.value.status_code == 403


@pytest.mark.asyncio
async def test_graph_network_denies_cross_officer_case_filter():
    officer_a = _make_user("police")
    officer_b = _make_user("police")
    case_a = SimpleNamespace(
        id=uuid.uuid4(),
        case_number="CASE-GRAPH-001",
        submitted_by=uuid.uuid4(),
        assigned_to=officer_a.id,
        status="investigating",
        state="Delhi",
        scam_type_code="PHISHING",
    )

    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = case_a
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_res

    with pytest.raises(HTTPException) as exc:
        await get_network(case_number="CASE-GRAPH-001", db=mock_db, user=officer_b)
    assert exc.value.status_code == 403


# ── 3. Fail-Closed Secrets & TLS Enforcement ──────────────────────────────────

def test_checkpoint_signing_key_fails_closed_in_production():
    with patch.object(settings, "ENVIRONMENT", "production"):
        with patch.object(settings, "EVIDENCE_CHECKPOINT_SIGNING_KEY", None):
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("EVIDENCE_CHECKPOINT_SIGNING_KEY", None)
                with pytest.raises(RuntimeError):
                    EvidenceIntegrityService.sign_checkpoint_hash("abc123")

        legacy_ckpt_key = "dr_institutional_" + "checkpoint_master_key_2026"
        with patch.object(settings, "EVIDENCE_CHECKPOINT_SIGNING_KEY", legacy_ckpt_key):
            with pytest.raises(RuntimeError):
                EvidenceIntegrityService.sign_checkpoint_hash("abc123")


def test_cron_secret_fails_closed_when_unset_or_legacy():
    with patch.object(settings, "CRON_SECRET", None):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CRON_SECRET", None)
            with pytest.raises(HTTPException) as exc:
                verify_scheduler_secret(authorization="Bearer anything_at_all_123456")
            assert exc.value.status_code == 503

    legacy_cron = "dr_cron_" + "secret_v24_hardened"
    with patch.object(settings, "CRON_SECRET", legacy_cron):
        with pytest.raises(HTTPException) as exc_legacy:
            verify_scheduler_secret(authorization=f"Bearer {legacy_cron}")
        assert exc_legacy.value.status_code == 503


def test_session_enforces_tls_verification_for_remote_database_hosts():
    import infrastructure.db.session as db_session

    assert db_session.ssl_context.verify_mode == ssl.CERT_REQUIRED
    assert db_session.ssl_context.check_hostname is True


# ── 4. JWT jti Revocation & Logout ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_jwt_jti_revocation_blocks_logged_out_token():
    token = create_access_token({"sub": str(uuid.uuid4()), "role": "citizen"})
    payload = decode_access_token(token)
    assert payload is not None
    assert "jti" in payload
    assert await is_token_revoked(payload) is False

    await revoke_token_payload(payload)
    assert await is_token_revoked(payload) is True

    # Logout HTTP endpoint test with mocked DB
    user_token = create_access_token({"sub": str(uuid.uuid4()), "role": "citizen"})
    user_payload = decode_access_token(user_token)
    assert await is_token_revoked(user_payload) is False

    mock_db = AsyncMock()
    mock_db.add = MagicMock()

    async def _override_db():
        yield mock_db

    app.dependency_overrides[get_db] = _override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/v1/auth/logout",
                headers={"Authorization": f"Bearer {user_token}"},
            )
            assert resp.status_code == 200
            assert resp.json()["status"] == "logged_out"
    finally:
        app.dependency_overrides.clear()

    assert await is_token_revoked(user_payload) is True


# ── 5. Stage 4 Shadow Contract (Zero Legacy Coupling + Standalone Sentinel) ───

@pytest.mark.asyncio
async def test_stage4_shadow_bridge_telemetry_and_standalone_sentinel():
    """
    Verifies Stage 4 shadow observation between standalone `digital-rakshak-guardian`
    SentinelEngine/PlatformTelemetryClient and DigitalRakshak `/v1/internal/guardian/*`
    with zero imports from legacy `backend/guardian/`.
    """
    import inspect
    import api.v1.guardian_bridge as bridge_mod

    bridge_src = inspect.getsource(bridge_mod)
    assert "from guardian." not in bridge_src

    repo_root = Path(__file__).resolve().parents[2]
    candidates = [
        repo_root / "services" / "guardian",
        Path(r"C:\Users\Lenovo\Desktop\digital-rakshak-guardian"),
    ]
    guardian_repo = None
    for cand in candidates:
        try:
            if (cand / "guardian_app" / "config.py").is_file():
                guardian_repo = cand
                break
        except PermissionError:
            continue
    if guardian_repo is None:
        pytest.skip("Guardian service directory inaccessible in current environment")

    if str(guardian_repo) not in sys.path:
        sys.path.insert(0, str(guardian_repo))

    from guardian_app.config import guardian_settings
    from guardian_app.engines.sentinel import SentinelEngine

    shared_secret = json.dumps({"v1": f"stage4-shadow-{uuid.uuid4().hex}"})
    mock_db = AsyncMock()
    scalar_res = MagicMock()
    scalar_res.scalar.return_value = 0
    mock_db.execute.return_value = scalar_res
    mock_db.add = MagicMock()

    async def _override_db():
        yield mock_db

    fake_redis = MagicMock()
    fake_redis.set = AsyncMock(return_value=True)
    fake_redis.ping = AsyncMock(return_value=True)

    app.dependency_overrides[get_db] = _override_db
    real_async_client = httpx.AsyncClient
    platform_transport = ASGITransport(app=app)

    def _patched_client(*args, **kwargs):
        return real_async_client(transport=platform_transport, base_url="http://platform.local")

    try:
        with patch.object(settings, "GUARDIAN_BRIDGE_MODE", "shadow"):
            with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", shared_secret):
                with patch.object(settings, "GUARDIAN_CERTIFIED", False):
                    with patch.object(settings, "GUARDIAN_REMOTE_ACTIONS_ENABLED", False):
                        with patch.object(guardian_settings, "GUARDIAN_SERVICE_SECRETS", shared_secret):
                            with patch.object(guardian_settings, "GUARDIAN_SERVICE_KEY_ID", "v1"):
                                with patch.object(guardian_settings, "PLATFORM_BASE_URL", "http://platform.local/v1"):
                                    with patch("core.guardian_hmac._get_nonce_redis", AsyncMock(return_value=fake_redis)):
                                        with patch("core.analysis_state.is_analysis_degraded", AsyncMock(return_value=False)):
                                            with patch("guardian_app.clients.platform_client.httpx.AsyncClient", side_effect=_patched_client):
                                                sentinel = SentinelEngine()
                                                telemetry = await sentinel.inspect()

                                                assert telemetry["error_message"] is None
                                                assert "postgres" in telemetry["subsystems"]
                                                assert "outbox" in telemetry["subsystems"]
                                                # Zero PII keys leaked
                                                assert "users" not in telemetry["subsystems"]

                                                # Verify remote action remains hard-blocked at L0
                                                from guardian_app.clients.platform_client import platform_client
                                                with pytest.raises(httpx.HTTPStatusError) as exc_l0:
                                                    await platform_client.invoke_bridge_action(
                                                        "REQUEUE_STUCK_OUTBOX_EVENTS",
                                                        plan_id=str(uuid.uuid4()),
                                                    )
                                                assert exc_l0.value.response.status_code == 403
    finally:
        app.dependency_overrides.clear()
