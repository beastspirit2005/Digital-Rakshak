"""
Phase 7 Verification Suite — DR-DAE (Defensive Deception & Adversary Engagement Engine)
========================================================================================
Covers:
  1. Isolation controls: boundary mode, deny-by-default egress, secret disjointness,
     passive bounded payload fingerprinting without execution/eval, synthetic-only fixtures.
  2. Hash-chained InteractionCollector + defensive sliding-window rate limits.
  3. DeceptionAnalysisSwarm exploit/canary/burst detection & strictly defensive action filtering.
  4. DeceptionService full canary -> incident -> indicator -> outbox -> reset lifecycle.
  5. Decoy gateways (/v1/decoy/*), Role-gated CTI/Admin endpoints (/v1/deception/*),
     and sanitized Guardian telemetry bridge (/v1/internal/guardian/telemetry/deception).
"""

from __future__ import annotations

import hashlib
import os
import sys
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.deps import get_current_user, get_db  # noqa: E402
from core.config import settings  # noqa: E402
from core.guardian_hmac import verify_guardian_hmac_request  # noqa: E402
from deception.analysis_swarm import DeceptionAnalysisSwarm  # noqa: E402
from deception.collector import GENESIS_INTERACTION_HASH, InteractionCollector  # noqa: E402
from deception.isolation import (  # noqa: E402
    ALLOWED_DEFENSIVE_RESPONSES,
    CANARY_TOKEN_PREFIX,
    MAX_DECOY_PAYLOAD_BYTES,
    MAX_SNIPPET_CHARS,
    SYNTHETIC_CASE_PREFIX,
    DeceptionIsolationViolation,
    assert_isolated_boundary_policy,
    build_synthetic_case_records,
    generate_canary_token,
    passive_fingerprint_payload,
)
from deception.service import DeceptionService  # noqa: E402
from domain.models.deception import (  # noqa: E402
    DeceptionEnvironment,
    DeceptionIncident,
    DeceptionInteraction,
    DeceptionResource,
    ThreatIndicator,
)
from domain.models.registry import PlatformOutboxEvent  # noqa: E402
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


def _make_user(role: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        email=f"{role}@digitalrakshak.test",
        full_name=f"Test {role.title()}",
        role=role,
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


def test_isolation_policy_enforces_synthetic_and_disjoint_secrets():
    assert_isolated_boundary_policy(
        boundary_mode="ISOLATED_SYNTHETIC",
        outbound_policy="DENY_BY_DEFAULT",
    )

    with pytest.raises(DeceptionIsolationViolation):
        assert_isolated_boundary_policy(
            boundary_mode="PRODUCTION_SHARED",
            outbound_policy="DENY_BY_DEFAULT",
        )

    with pytest.raises(DeceptionIsolationViolation):
        assert_isolated_boundary_policy(
            boundary_mode="ISOLATED_SYNTHETIC",
            outbound_policy="ALLOW_INTERNET",
        )

    with pytest.raises(DeceptionIsolationViolation):
        assert_isolated_boundary_policy(
            boundary_mode="ISOLATED_SYNTHETIC",
            outbound_policy="DENY_BY_DEFAULT",
            secret_candidate=settings.SECRET_KEY,
        )


def test_canary_generation_and_passive_payload_fingerprinting():
    raw, digest, prefix = generate_canary_token()
    assert raw.startswith(CANARY_TOKEN_PREFIX)
    assert digest == hashlib.sha256(raw.encode("utf-8")).hexdigest()
    assert len(prefix) <= 18
    assert raw != settings.SECRET_KEY

    # Oversized XSS payload must be passively hashed, bounded, escaped, and never executed
    xss_payload = (b'<script>alert("pwn")</script>\x00' + b"A" * (MAX_DECOY_PAYLOAD_BYTES + 200))
    sha, excerpt, truncated = passive_fingerprint_payload(xss_payload)
    assert truncated is True
    assert len(sha) == 64
    assert "<script>" not in excerpt
    assert "&lt;script&gt;" in excerpt
    assert len(excerpt) <= MAX_SNIPPET_CHARS + 32  # HTML entity expansion bounded cleanly

    # Synthetic fixtures strictly stay on RFC 5737 & .invalid namespaces
    records = build_synthetic_case_records("test-seed-01")
    assert len(records) == 2
    assert all(r["case_number"].startswith(SYNTHETIC_CASE_PREFIX) for r in records)
    assert all(r["is_synthetic_decoy"] is True for r in records)


@pytest.mark.asyncio
async def test_collector_hash_chain_and_sliding_window_rate_limit():
    env = DeceptionEnvironment(
        id=uuid.uuid4(),
        env_key="DECOY-TEST-01",
        name="Test Decoy",
        status="ACTIVE",
        boundary_mode="ISOLATED_SYNTHETIC",
        outbound_network_policy="DENY_BY_DEFAULT",
        synthetic_seed="seed123",
        max_requests_per_minute=3,
    )

    # First interaction links from GENESIS_INTERACTION_HASH; second links from first.event_hash
    db1 = _mock_async_db([
        _FakeScalarResult([0]),     # count
        _FakeScalarResult([]),      # no previous interaction
    ])
    first = await InteractionCollector.record_interaction(
        db1,
        environment=env,
        resource=None,
        session_identifier="sess-alpha",
        http_method="POST",
        endpoint_path="/v1/decoy/auth/login",
        attempted_resource="/v1/decoy/auth/login",
        raw_payload=b'{"user":"admin"}',
        client_ip="198.51.100.10",
    )
    assert first.previous_hash == GENESIS_INTERACTION_HASH
    assert first.sequence_number == 1

    db2 = _mock_async_db([
        _FakeScalarResult([1]),
        _FakeScalarResult([first.event_hash]),
    ])
    second = await InteractionCollector.record_interaction(
        db2,
        environment=env,
        resource=None,
        session_identifier="sess-alpha",
        http_method="GET",
        endpoint_path="/v1/decoy/api/cases",
        attempted_resource="/v1/decoy/api/cases",
        raw_payload=b"q=1 UNION SELECT * FROM users",
        client_ip="198.51.100.10",
    )
    assert second.previous_hash == first.event_hash
    assert second.sequence_number == 2
    assert second.event_hash != first.event_hash

    # In-memory defensive rate limit fallback when Redis is absent
    with patch("infrastructure.event_bus.redis_streams.event_bus._get_redis", AsyncMock(return_value=None)):
        InteractionCollector._local_rate_windows.clear()
        sess = f"rl-test-{uuid.uuid4().hex[:6]}"
        r1 = await InteractionCollector.check_and_increment_rate_limit(
            env_key=env.env_key, session_id=sess, limit_per_minute=2
        )
        r2 = await InteractionCollector.check_and_increment_rate_limit(
            env_key=env.env_key, session_id=sess, limit_per_minute=2
        )
        r3 = await InteractionCollector.check_and_increment_rate_limit(
            env_key=env.env_key, session_id=sess, limit_per_minute=2
        )
        assert r1 == (True, 1)
        assert r2 == (True, 2)
        assert r3 == (False, 3)


def test_analysis_swarm_classifies_canary_sqli_and_filters_defensive_only():
    swarm = DeceptionAnalysisSwarm()

    canary_interaction = DeceptionInteraction(
        id=uuid.uuid4(),
        environment_id=uuid.uuid4(),
        session_identifier="sess-canary",
        sequence_number=1,
        network_indicator="203.0.113.77",
        http_method="POST",
        endpoint_path="/v1/decoy/auth/token",
        attempted_resource="/v1/decoy/auth/token",
        payload_sha256="a" * 64,
        canary_triggered=True,
        previous_hash=GENESIS_INTERACTION_HASH,
        event_hash="b" * 64,
    )
    res_canary = swarm.analyze(
        interaction=canary_interaction,
        raw_payload_text="https://evil-phish.invalid/drop",
        rate_exceeded=False,
    )
    assert res_canary.threat_category == "CANARY_TOKEN_MISUSE"
    assert res_canary.severity == "CRITICAL"
    assert res_canary.notify_guardian is True
    assert "REVOKE_CANARY_SESSION" in res_canary.defensive_actions
    assert "BLOCK_SOURCE_INDICATOR" in res_canary.defensive_actions
    assert set(res_canary.defensive_actions).issubset(ALLOWED_DEFENSIVE_RESPONSES)

    sqli_interaction = DeceptionInteraction(
        id=uuid.uuid4(),
        environment_id=uuid.uuid4(),
        session_identifier="sess-sqli",
        sequence_number=3,
        network_indicator="198.51.100.88",
        http_method="GET",
        endpoint_path="/v1/decoy/api/evidence/export",
        attempted_resource="/v1/decoy/api/evidence/export?id=../../etc/passwd",
        payload_sha256="c" * 64,
        canary_triggered=False,
        previous_hash="b" * 64,
        event_hash="d" * 64,
    )
    res_sqli = swarm.analyze(
        interaction=sqli_interaction,
        raw_payload_text="UNION SELECT password FROM users; http://198.51.100.88/c2",
        rate_exceeded=True,
    )
    assert res_sqli.threat_category == "EXPLOIT_PROBE"
    assert res_sqli.severity == "HIGH"
    assert "SQLI_PROBE" in res_sqli.behavior_tags
    assert "PATH_TRAVERSAL_PROBE" in res_sqli.behavior_tags
    assert "MULTI_STEP_ENUMERATION_SEQUENCE" in res_sqli.behavior_tags
    assert set(res_sqli.defensive_actions).issubset(ALLOWED_DEFENSIVE_RESPONSES)


@pytest.mark.asyncio
async def test_service_canary_trigger_and_environment_reset_rotation():
    env = DeceptionEnvironment(
        id=uuid.uuid4(),
        env_key="DECOY-PRIM-01",
        name="Primary Decoy",
        status="ACTIVE",
        boundary_mode="ISOLATED_SYNTHETIC",
        outbound_network_policy="DENY_BY_DEFAULT",
        synthetic_seed="oldseed1234",
        max_requests_per_minute=30,
    )
    raw_tok, tok_hash, tok_prefix = generate_canary_token()
    canary_res = DeceptionResource(
        id=uuid.uuid4(),
        environment_id=env.id,
        resource_key="canary-api-key-01",
        resource_type="NON_PROD_CREDENTIAL",
        route_or_identifier="/v1/decoy/auth/token",
        canary_token_hash=tok_hash,
        canary_token_prefix=tok_prefix,
        synthetic_payload={"notice": "decoy"},
        is_active=True,
        hit_count=0,
    )

    # DB sequence for process_decoy_interaction when canary token hits
    db = _mock_async_db([
        _FakeScalarResult([env]),        # ensure_default_environment
        _FakeScalarResult([canary_res]), # detect_canary_match
        _FakeScalarResult([0]),          # collector count
        _FakeScalarResult([]),           # collector prev_hash
        _FakeScalarResult([]),           # history query
        _FakeScalarResult([]),           # open incident check -> None (creates new)
        _FakeScalarResult([]),           # existing indicator check 1 -> None
        _FakeScalarResult([]),           # existing indicator check 2 -> None
    ])

    with patch("infrastructure.event_bus.redis_streams.event_bus._get_redis", AsyncMock(return_value=None)):
        InteractionCollector._local_rate_windows.clear()
        outcome = await DeceptionService.process_decoy_interaction(
            db,
            route_path="/v1/decoy/auth/token",
            http_method="POST",
            attempted_resource="/v1/decoy/auth/token",
            raw_payload=b'{"token":"' + raw_tok.encode("utf-8") + b'"}',
            client_ip="198.51.100.99",
            candidate_tokens=[raw_tok],
        )

    assert outcome["canary_triggered"] is True
    assert outcome["severity"] == "CRITICAL"
    assert outcome["incident_code"].startswith("DAE-")
    assert "REVOKE_CANARY_SESSION" in outcome["defensive_actions"]

    added_objs = [call.args[0] for call in db.add.call_args_list]
    assert any(isinstance(o, DeceptionIncident) and o.severity == "CRITICAL" for o in added_objs)
    assert any(
        isinstance(o, ThreatIndicator) and o.classification == "CONFIRMED_HOSTILE_DECOY_HIT"
        for o in added_objs
    )
    assert any(
        isinstance(o, PlatformOutboxEvent) and o.stream_name == "dr:deception:events"
        for o in added_objs
    )

    # Now test reset_environment rotates hash and seed cleanly
    reset_db = _mock_async_db([
        _FakeScalarResult([env]),
        _FakeScalarResult([canary_res]),
    ])
    with patch("deception.service.record_audit_event_safe", AsyncMock()):
        reset_env = await DeceptionService.reset_environment(reset_db, env_key="DECOY-PRIM-01")
    assert reset_env.synthetic_seed != "oldseed1234"
    assert canary_res.canary_token_hash != tok_hash
    assert reset_env.boundary_mode == "ISOLATED_SYNTHETIC"
    assert reset_env.outbound_network_policy == "DENY_BY_DEFAULT"


@pytest.mark.asyncio
async def test_http_decoy_gateways_return_synthetic_responses_and_rate_limit():
    mock_result = {
        "interaction_id": str(uuid.uuid4()),
        "event_hash": "e" * 64,
        "session_identifier": "decoy-sess-01",
        "sequence_number": 1,
        "rate_limited": False,
        "request_count_1m": 1,
        "canary_triggered": False,
        "incident_id": None,
        "incident_code": None,
        "severity": "LOW",
        "defensive_actions": ["CREATE_SECURITY_INCIDENT"],
        "synthetic_payload": {"records": build_synthetic_case_records("http-test")},
    }
    mock_db = _mock_async_db([])

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch.object(DeceptionService, "process_decoy_interaction", AsyncMock(return_value=mock_result)) as proc_mock:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_auth = await client.post("/v1/decoy/auth/login", json={"username": "admin", "password": "dr_canary_fakevalue99"})
                assert r_auth.status_code == 401
                assert r_auth.headers.get("X-Decoy-Boundary") == "ISOLATED_SYNTHETIC"
                assert "access_token" not in r_auth.json()
                assert "dr_canary_fakevalue99" in proc_mock.call_args.kwargs["candidate_tokens"]

                r_cases = await client.get("/v1/decoy/api/cases")
                assert r_cases.status_code == 200
                body = r_cases.json()
                assert body["synthetic_boundary"] == "ISOLATED_SYNTHETIC"
                assert body["records"][0]["case_number"].startswith(SYNTHETIC_CASE_PREFIX)

            # Verify rate-limited hits return 429 cleanly
            mock_rl = {**mock_result, "rate_limited": True}
            with patch.object(DeceptionService, "process_decoy_interaction", AsyncMock(return_value=mock_rl)):
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                    r_429 = await client.post("/v1/decoy/auth/token", json={})
                    assert r_429.status_code == 429
                    assert r_429.headers.get("Retry-After") == "60"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_deception_rbac_denies_citizen_and_banker_and_allows_police_and_admin():
    mock_db = _mock_async_db([])
    sample_incident = DeceptionIncident(
        id=uuid.uuid4(),
        incident_code="DAE-99AABBCC",
        environment_id=uuid.uuid4(),
        threat_category="EXPLOIT_PROBE",
        severity="HIGH",
        status="ANALYZED",
        attacker_session_id="sess-x",
        behavior_tags=["SQLI_PROBE"],
        defensive_actions_taken=["RATE_LIMIT_SESSION"],
        analysis_summary="Test summary",
        confidence_score=0.9,
        guardian_notified=True,
        detected_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    try:
        # 1. Citizen & Banker must be rejected with 403 across /v1/deception/*
        for denied_role in ("citizen", "banker"):
            app.dependency_overrides[get_db] = lambda: mock_db
            app.dependency_overrides[get_current_user] = lambda r=denied_role: _make_user(r)
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                assert (await client.get("/v1/deception/environments")).status_code == 403
                assert (await client.get("/v1/deception/incidents")).status_code == 403
                assert (await client.get("/v1/deception/indicators")).status_code == 403
                assert (
                    await client.post("/v1/deception/canary/check", json={"candidate_token": "dr_canary_test123"})
                ).status_code == 403

        # 2. Police can inspect incidents/indicators (200), but CANNOT create canary resources (403 admin-only)
        police_db = _mock_async_db([_FakeScalarResult([sample_incident])])
        app.dependency_overrides[get_db] = lambda: police_db
        app.dependency_overrides[get_current_user] = lambda: _make_user("police")
        with patch("api.v1.deception.record_audit_event_safe", AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_inc = await client.get("/v1/deception/incidents")
                assert r_inc.status_code == 200
                assert r_inc.json()[0]["incident_code"] == "DAE-99AABBCC"

                r_create = await client.post(
                    "/v1/deception/resources",
                    json={
                        "env_key": "DECOY-PRIM-01",
                        "resource_key": "decoy-test",
                        "resource_type": "CANARY_DOCUMENT",
                        "route_or_identifier": "/v1/decoy/doc",
                    },
                )
                assert r_create.status_code == 403

        # 3. Admin can mint canary resources cleanly (201)
        admin_db = _mock_async_db([])
        app.dependency_overrides[get_db] = lambda: admin_db
        app.dependency_overrides[get_current_user] = lambda: _make_user("admin")
        with patch.object(
            DeceptionService,
            "create_canary_resource",
            AsyncMock(
                return_value={
                    "resource_id": str(uuid.uuid4()),
                    "resource_key": "canary-doc-test",
                    "resource_type": "CANARY_DOCUMENT",
                    "canary_token": "dr_canary_sample_once",
                    "canary_token_prefix": "dr_canary_sample",
                }
            ),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_ok = await client.post(
                    "/v1/deception/resources",
                    json={
                        "env_key": "DECOY-PRIM-01",
                        "resource_key": "canary-doc-test",
                        "resource_type": "CANARY_DOCUMENT",
                        "route_or_identifier": "/v1/decoy/doc",
                    },
                )
                assert r_ok.status_code == 201
                assert r_ok.json()["canary_token"].startswith(CANARY_TOKEN_PREFIX)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_guardian_deception_telemetry_fails_closed_and_returns_counts_only():
    # Without valid HMAC secrets or headers, must fail closed (401/403/503)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_unauth_noconfig = await client.get("/v1/internal/guardian/telemetry/deception")
        assert r_unauth_noconfig.status_code in (401, 403, 503)

    with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", "k1:test-guardian-secret-key"):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_unauth_missing_sig = await client.get("/v1/internal/guardian/telemetry/deception")
            assert r_unauth_missing_sig.status_code in (401, 403)

    # With verified HMAC, returns sanitized aggregate integer counts only
    telemetry_db = _mock_async_db([
        _FakeScalarResult([1]),  # active_envs
        _FakeScalarResult([0]),  # contained_envs
        _FakeScalarResult([3]),  # open_incidents
        _FakeScalarResult([1]),  # critical_incidents
        _FakeScalarResult([2]),  # canary_triggers_24h
        _FakeScalarResult([4]),  # active_indicator_blocks
    ])
    app.dependency_overrides[get_db] = lambda: telemetry_db
    app.dependency_overrides[verify_guardian_hmac_request] = lambda: ("key-1", "nonce-1")
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_ok = await client.get("/v1/internal/guardian/telemetry/deception")
            assert r_ok.status_code == 200
            data = r_ok.json()
            assert data["environments"] == {"active": 1, "contained": 0}
            assert data["incidents"] == {"open": 3, "critical_open": 1}
            assert data["canary_triggers_24h"] == 2
            assert data["active_indicator_blocks"] == 4
            assert "payload" not in str(data).lower()
            assert "ip" not in str(data).lower()
            assert "dr_canary_" not in str(data)
    finally:
        app.dependency_overrides.clear()
