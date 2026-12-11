"""
Standalone Digital Rakshak Guardian Test Suite
==============================================
Validates complete isolation, L0 certification lock, single-use approval tokens,
HMAC-SHA256 service auth (with fail-closed Redis nonce check), HTTP bridge probes,
and all 10 engines.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from guardian_app.clients.auth import sign_service_request, verify_inbound_service_hmac
from guardian_app.config import guardian_settings
from guardian_app.core.coordinator import get_guardian_coordinator
from guardian_app.core.policy import FORBIDDEN_ACTIONS, PolicyAuthority
from guardian_app.core.tokens import ApprovalTokenAuthority
from guardian_app.engines.evidence_integrity import EvidenceIntegrityGuardianEngine
from guardian_app.engines.sentinel import SentinelEngine
from guardian_app.schemas.events import EngineAutonomyUpdate
from guardian_app.testing.chaos import ChaosHarness


def test_zero_imports_from_digital_rakshak():
    """Verify standalone repo contains zero imports of DigitalRakshak backend modules."""
    root = Path(__file__).resolve().parent.parent / "guardian_app"
    forbidden_prefixes = ("from infrastructure", "from domain", "from raic", "from rie", "from core.", "from api.")
    for py_file in root.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        for line in content.splitlines():
            stripped = line.strip()
            assert not any(stripped.startswith(p) for p in forbidden_prefixes), (
                f"Forbidden platform import in {py_file}: {stripped}"
            )


def test_all_ten_engines_registered():
    coord = get_guardian_coordinator()
    names = {e.ENGINE_NAME for e in coord.list_engines()}
    assert len(names) == 10
    assert "sentinel" in names
    assert "evidence_integrity_guardian" in names


def test_l0_certification_lock_enforced():
    policy = PolicyAuthority()
    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", False):
        with pytest.raises(PermissionError):
            PolicyAuthority.enforce_certification("L1")
        decision = policy.evaluate("REINITIALISE_CONNECTION_POOL", "LOW", "sentinel", "L2")
        assert decision.permitted is False
        assert decision.reason == "AUTONOMY_L0_OBSERVE_ONLY"

    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", True):
        for action in FORBIDDEN_ACTIONS:
            d = policy.evaluate(action, "LOW", "sentinel", "L3")
            assert d.permitted is False
            assert d.reason == "FORBIDDEN"


@pytest.mark.asyncio
async def test_single_use_approval_token_and_replay_rejection():
    sim_auth = ApprovalTokenAuthority(secret=f"standalone-tok-{uuid.uuid4().hex}")
    engine = EvidenceIntegrityGuardianEngine()
    action = {"action_type": "FLAG_EVIDENCE_CHAIN_FOR_REVIEW", "parameters": {"target_subsystem": "evidence_vault"}}

    with patch("guardian_app.core.tokens.approval_token_authority", sim_auth):
        with pytest.raises(PermissionError):
            await engine.execute(action, "invalid.token")

        tok = sim_auth.issue(
            plan_id="standalone-1",
            engine_name=engine.ENGINE_NAME,
            action_type="FLAG_EVIDENCE_CHAIN_FOR_REVIEW",
            parameters={"target_subsystem": "evidence_vault"},
        )
        res = await engine.execute(action, tok)
        assert res["success"] is True

        # Replay fails
        with pytest.raises(PermissionError):
            await engine.execute(action, tok)


@pytest.mark.asyncio
async def test_inbound_hmac_auth_and_fail_closed_redis():
    path = "/v1/guardian/pulse"
    secrets_json = json.dumps({"v1": f"standalone-hmac-{uuid.uuid4().hex}"})

    async def _body():
        return b""

    req = SimpleNamespace(method="GET", url=SimpleNamespace(path=path), body=_body)
    with patch.object(guardian_settings, "GUARDIAN_SERVICE_SECRETS", secrets_json):
        headers = sign_service_request(method="GET", path=path, key_id="v1")

        # Redis unavailable -> fail closed with 503
        with patch("guardian_app.clients.auth._get_redis_client", new=AsyncMock(return_value=None)):
            with pytest.raises(HTTPException) as exc_503:
                await verify_inbound_service_hmac(
                    req,
                    x_guardian_key_id=headers["X-Guardian-Key-Id"],
                    x_guardian_timestamp=headers["X-Guardian-Timestamp"],
                    x_guardian_nonce=headers["X-Guardian-Nonce"],
                    x_guardian_signature=headers["X-Guardian-Signature"],
                )
            assert exc_503.value.status_code == 503

        # Valid Redis NX -> succeeds
        fake_redis = MagicMock()
        fake_redis.set = AsyncMock(return_value=True)
        fake_redis.aclose = AsyncMock()
        with patch("guardian_app.clients.auth._get_redis_client", new=AsyncMock(return_value=fake_redis)):
            kid, _ = await verify_inbound_service_hmac(
                req,
                x_guardian_key_id=headers["X-Guardian-Key-Id"],
                x_guardian_timestamp=headers["X-Guardian-Timestamp"],
                x_guardian_nonce=headers["X-Guardian-Nonce"],
                x_guardian_signature=headers["X-Guardian-Signature"],
            )
            assert kid == "v1"


@pytest.mark.asyncio
async def test_sentinel_probes_via_http_bridge():
    sentinel = SentinelEngine()
    fake_snap = {
        "postgres": {"status": "HEALTHY", "latency_ms": 4.2, "pool_size": 15, "checked_out": 2},
        "redis": {"status": "HEALTHY", "latency_ms": 1.1},
        "neo4j": {"status": "HEALTHY", "latency_ms": 8.0},
        "outbox": {"status": "HEALTHY", "expired_leases": 0, "pending_count": 0, "failed_count": 0},
    }
    with patch("guardian_app.engines.sentinel.platform_client.fetch_platform_telemetry", new=AsyncMock(return_value=fake_snap)):
        tel = await sentinel.inspect()
        assert tel["error_message"] is None
        assert tel["subsystems"]["postgres"]["status"] == "HEALTHY"
        assert await sentinel.diagnose(tel) is None


@pytest.mark.asyncio
async def test_autonomy_api_blocked_while_uncertified():
    from guardian_app.api.routes import update_engine_autonomy

    db = MagicMock()
    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", False):
        with pytest.raises(HTTPException) as exc:
            await update_engine_autonomy(
                EngineAutonomyUpdate(engine_name="sentinel", autonomy_level="L2"),
                db=db,
            )
        assert exc.value.status_code == 403


def test_chaos_blocked_in_production():
    with patch.dict(os.environ, {"ENVIRONMENT": "production"}):
        with patch.object(guardian_settings, "ENVIRONMENT", "production"):
            h = ChaosHarness(enabled=True)
            with pytest.raises(PermissionError):
                h.simulate_db_connection_failure()
