"""
Contract & Security Tests for Digital Rakshak Guardian Bridge & BFF Proxy
=========================================================================
Verifies:
  1. Fail-closed HMAC-SHA256 authentication + timestamp + key rotation + Redis nonce replay protection.
  2. Fail-closed 503 when Redis is unavailable for nonce verification.
  3. Bridge API minimisation (only aggregate telemetry; zero PII/user/case fields).
  4. Bridge Action endpoint hard-disabled at L0 (`403 ACTION_ENDPOINT_DISABLED_AT_L0`).
  5. BFF Proxy independent failure handling (Guardian offline -> UNAVAILABLE pulse, no 500).
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import settings
from core.guardian_hmac import (
    parse_service_secrets,
    sign_guardian_request,
    verify_guardian_hmac_request,
)


def _make_request(method: str, path: str, body: bytes = b""):
    async def _body():
        return body

    return SimpleNamespace(
        method=method,
        url=SimpleNamespace(path=path),
        body=_body,
    )


def test_parse_service_secrets_supports_json_and_csv():
    s1 = parse_service_secrets('{"v1":"secret-one-123456","v2":"secret-two-123456"}')
    assert s1 == {"v1": "secret-one-123456", "v2": "secret-two-123456"}

    s2 = parse_service_secrets("v1:secret-one-123456, v2:secret-two-123456")
    assert s2 == {"v1": "secret-one-123456", "v2": "secret-two-123456"}


@pytest.mark.asyncio
async def test_hmac_verification_and_key_rotation():
    path = "/v1/internal/guardian/telemetry/platform"
    v1_key = f"rot-v1-{uuid.uuid4().hex[:12]}"
    v2_key = f"rot-v2-{uuid.uuid4().hex[:12]}"
    secrets_json = json.dumps({"v1": v1_key, "v2": v2_key})
    headers = sign_guardian_request(
        method="GET",
        path=path,
        key_id="v2",
        secret=v2_key,
    )
    req = _make_request("GET", path)

    fake_redis = MagicMock()
    fake_redis.set = AsyncMock(return_value=True)

    with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", secrets_json):
        with patch("core.guardian_hmac._get_nonce_redis", new=AsyncMock(return_value=fake_redis)):
            key_id, nonce = await verify_guardian_hmac_request(
                req,
                x_guardian_key_id=headers["X-Guardian-Key-Id"],
                x_guardian_timestamp=headers["X-Guardian-Timestamp"],
                x_guardian_nonce=headers["X-Guardian-Nonce"],
                x_guardian_signature=headers["X-Guardian-Signature"],
            )
            assert key_id == "v2"
            assert nonce == headers["X-Guardian-Nonce"]


@pytest.mark.asyncio
async def test_hmac_rejects_expired_tampered_and_replayed_requests():
    path = "/v1/internal/guardian/telemetry/platform"
    active_key = f"hmac-v1-{uuid.uuid4().hex}"
    secrets_json = json.dumps({"v1": active_key})
    req = _make_request("GET", path)

    # 1. Expired timestamp
    old_ts = str(int(time.time()) - 180)
    expired_headers = sign_guardian_request(
        method="GET", path=path, key_id="v1", secret=active_key, timestamp=old_ts
    )
    with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", secrets_json):
        with pytest.raises(HTTPException) as exc_exp:
            await verify_guardian_hmac_request(
                req,
                x_guardian_key_id=expired_headers["X-Guardian-Key-Id"],
                x_guardian_timestamp=expired_headers["X-Guardian-Timestamp"],
                x_guardian_nonce=expired_headers["X-Guardian-Nonce"],
                x_guardian_signature=expired_headers["X-Guardian-Signature"],
            )
        assert exc_exp.value.status_code == 401

    # 2. Tampered signature
    valid_headers = sign_guardian_request(method="GET", path=path, key_id="v1", secret=active_key)
    with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", secrets_json):
        with pytest.raises(HTTPException) as exc_sig:
            await verify_guardian_hmac_request(
                req,
                x_guardian_key_id=valid_headers["X-Guardian-Key-Id"],
                x_guardian_timestamp=valid_headers["X-Guardian-Timestamp"],
                x_guardian_nonce=valid_headers["X-Guardian-Nonce"],
                x_guardian_signature="0" * 64,
            )
        assert exc_sig.value.status_code == 401

    # 3. Replayed nonce rejected
    fake_redis = MagicMock()
    fake_redis.set = AsyncMock(return_value=False)  # NX failed -> replay!
    with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", secrets_json):
        with patch("core.guardian_hmac._get_nonce_redis", new=AsyncMock(return_value=fake_redis)):
            with pytest.raises(HTTPException) as exc_rep:
                await verify_guardian_hmac_request(
                    req,
                    x_guardian_key_id=valid_headers["X-Guardian-Key-Id"],
                    x_guardian_timestamp=valid_headers["X-Guardian-Timestamp"],
                    x_guardian_nonce=valid_headers["X-Guardian-Nonce"],
                    x_guardian_signature=valid_headers["X-Guardian-Signature"],
                )
            assert exc_rep.value.status_code == 401


@pytest.mark.asyncio
async def test_hmac_fails_closed_when_redis_unavailable():
    """Mandatory: if Redis is down for nonce verification, reject rather than bypassing."""
    path = "/v1/internal/guardian/telemetry/platform"
    active_key = f"hmac-v1-{uuid.uuid4().hex}"
    secrets_json = json.dumps({"v1": active_key})
    headers = sign_guardian_request(method="GET", path=path, key_id="v1", secret=active_key)
    req = _make_request("GET", path)

    with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", secrets_json):
        with patch("core.guardian_hmac._get_nonce_redis", new=AsyncMock(return_value=None)):
            with pytest.raises(HTTPException) as exc_redis:
                await verify_guardian_hmac_request(
                    req,
                    x_guardian_key_id=headers["X-Guardian-Key-Id"],
                    x_guardian_timestamp=headers["X-Guardian-Timestamp"],
                    x_guardian_nonce=headers["X-Guardian-Nonce"],
                    x_guardian_signature=headers["X-Guardian-Signature"],
                )
            assert exc_redis.value.status_code == 503


@pytest.mark.asyncio
async def test_bridge_telemetry_is_minimized_and_actions_disabled_at_l0():
    from api.v1.guardian_bridge import (
        BridgeActionRequest,
        execute_bridge_action,
        get_minimal_platform_telemetry,
    )

    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()

    # Scalar query mock returning 1 for SELECT 1 and 0 for counts
    def _res(val=0):
        r = MagicMock()
        r.scalar.return_value = val
        return r

    db.execute = AsyncMock(side_effect=[_res(1), _res(0), _res(0), _res(0), _res(0), _res(0), _res(0), _res(0)])

    with patch("api.v1.guardian_bridge.is_analysis_degraded", new=AsyncMock(return_value=False)):
        with patch.object(settings, "NEO4J_URI", ""):
            tel = await get_minimal_platform_telemetry(db=db, auth_meta=("v1", "nonce123456789012"))

    # Verify minimal keys only (zero PII / user / case keys)
    expected_top_keys = {
        "generated_at",
        "environment",
        "postgres",
        "redis",
        "neo4j",
        "outbox",
        "bank_escalations",
        "auth_security",
        "evidence_integrity",
        "ai_providers",
    }
    assert set(tel.keys()) == expected_top_keys
    serialized = json.dumps(tel).lower()
    for forbidden_substr in ("scam_text", "hashed_password", "email", "victim_phone"):
        assert forbidden_substr not in serialized

    # Verify Bridge action endpoint is hard-disabled at L0
    with pytest.raises(HTTPException) as exc_act:
        await execute_bridge_action(
            "RECOVER_EXPIRED_OUTBOX_LEASES",
            BridgeActionRequest(plan_id="p-1", parameters={}),
            db=db,
            auth_meta=("v1", "nonce123456789012"),
        )
    assert exc_act.value.status_code == 403
    assert "ACTION_ENDPOINT_DISABLED_AT_L0" in exc_act.value.detail


@pytest.mark.asyncio
async def test_bff_proxy_graceful_fallback_when_guardian_offline():
    """Guardian offline must return UNAVAILABLE pulse snapshot without crashing Digital Rakshak."""
    from api.v1.guardian_proxy import _reset_proxy_circuit, proxy_pulse

    _reset_proxy_circuit()
    admin = SimpleNamespace(id=uuid.uuid4(), role="admin", email="admin@digitalrakshak.in")

    with patch.object(settings, "GUARDIAN_SERVICE_URL", "http://127.0.0.1:8099"):
        with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", json.dumps({"v1": f"offline-check-{uuid.uuid4().hex}"})):
            with patch.object(settings, "GUARDIAN_SERVICE_KEY_ID", "v1"):
                with patch("httpx.AsyncClient.request", side_effect=httpx.ConnectError("connection refused")):
                    pulse = await proxy_pulse(admin=admin)

    assert pulse["overall_status"] == "UNAVAILABLE"
    assert pulse["guardian_reachable"] is False
    _reset_proxy_circuit()


@pytest.mark.asyncio
async def test_cross_repo_hmac_contract_between_bff_and_standalone_guardian():
    """
    Stage 3-4 Contract Test: Exercises DigitalRakshak BFF Proxy -> Standalone Guardian FastAPI
    over real ASGI transport with HMAC-SHA256 + timestamp + nonce verification.
    """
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
        pytest.skip("Guardian service directory not accessible in current environment")

    if str(guardian_repo) not in sys.path:
        sys.path.insert(0, str(guardian_repo))
    from guardian_app.config import guardian_settings as standalone_settings
    from guardian_app.db.session import get_db as standalone_get_db
    from guardian_app.main import app as standalone_app
    from api.v1.guardian_proxy import _reset_proxy_circuit, proxy_get_settings, proxy_update_autonomy

    _reset_proxy_circuit()
    shared_secrets = json.dumps({"v1": f"cross-repo-{uuid.uuid4().hex}"})
    admin = SimpleNamespace(id=uuid.uuid4(), role="admin", email="admin@digitalrakshak.in")

    fake_redis = MagicMock()
    fake_redis.set = AsyncMock(return_value=True)
    fake_redis.aclose = AsyncMock()

    async def _override_db():
        yield MagicMock()

    standalone_app.dependency_overrides[standalone_get_db] = _override_db

    real_async_client = httpx.AsyncClient
    transport = httpx.ASGITransport(app=standalone_app)

    def _patched_client(*args, **kwargs):
        return real_async_client(transport=transport, base_url="http://guardian.local")

    try:
        with patch.object(settings, "GUARDIAN_SERVICE_URL", "http://guardian.local"):
            with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", shared_secrets):
                with patch.object(settings, "GUARDIAN_SERVICE_KEY_ID", "v1"):
                    with patch.object(standalone_settings, "GUARDIAN_SERVICE_SECRETS", shared_secrets):
                        with patch.object(standalone_settings, "GUARDIAN_CERTIFIED", False):
                            with patch("guardian_app.clients.auth._get_redis_client", new=AsyncMock(return_value=fake_redis)):
                                with patch("api.v1.guardian_proxy.httpx.AsyncClient", side_effect=_patched_client):
                                    # 1. GET /v1/guardian/settings succeeds over signed HMAC
                                    cfg = await proxy_get_settings(admin=admin)
                                    assert cfg["default_autonomy_level"] == "L0"

                                    # 2. PATCH /v1/guardian/settings/engine-autonomy -> L2 blocked (403)
                                    req = _make_request(
                                        "PATCH",
                                        "/v1/guardian/settings/engine-autonomy",
                                        body=b'{"engine_name":"sentinel","autonomy_level":"L2"}',
                                    )
                                    req.json = AsyncMock(return_value={"engine_name": "sentinel", "autonomy_level": "L2"})
                                    db = MagicMock()
                                    db.add = MagicMock()
                                    db.commit = AsyncMock()

                                    with pytest.raises(HTTPException) as exc_403:
                                        await proxy_update_autonomy(req, db=db, admin=admin)
                                    assert exc_403.value.status_code == 403
    finally:
        standalone_app.dependency_overrides.clear()
        _reset_proxy_circuit()

