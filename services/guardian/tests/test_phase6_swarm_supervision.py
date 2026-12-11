"""
Phase 6 Standalone Guardian Multi-Swarm Supervision Tests
=========================================================
Verifies:
1. Anti-flapping: single transient failure does NOT open circuit or trigger failover.
2. Sustained failure opens circuit (`OPEN`) and recommends L0 failover without mutating platform.
3. Compatibility & cooldown gates reject isolated / mismatched standbys and rapid re-failover.
4. Certified L2 simulation triggers idempotent `SWARM_FAILOVER_REDIRECT` + outcome verification.
5. FastAPI `/v1/guardian/swarms*` and `/v1/guardian/agents/{k}/lifecycle` enforce L0 lock (`403`).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from guardian_app.clients.auth import verify_inbound_service_hmac
from guardian_app.config import guardian_settings
from guardian_app.core.swarm_supervisor import GuardianSwarmSupervisor
from guardian_app.db.models.swarm import (
    AgentEvaluationRecord,
    AgentReleaseRecord,
    GuardianSwarmState,
    SwarmFailoverEvent,
    SwarmHealthEvent,
)
from guardian_app.db.session import get_db
from guardian_app.main import app


def _make_state(key: str, *, mode: str = "ACTIVE", caps=None, health: str = "HEALTHY", sec: str = "PASSED"):
    return GuardianSwarmState(
        id=uuid.uuid4(),
        swarm_key=key,
        name=key,
        category="FINANCIAL_FRAUD",
        execution_mode=mode,
        current_version="1.0.0",
        available_versions=["1.0.0"],
        capabilities=caps or ["transaction_relationship_analysis", "timeline_reconstruction"],
        compatibility_info={},
        security_evaluation_status=sec,
        health_status=health,
        circuit_state="CLOSED",
        consecutive_failures=0,
        metrics_snapshot={},
    )


@pytest.mark.asyncio
async def test_anti_flapping_and_l0_recommendation_only():
    supervisor = GuardianSwarmSupervisor(consecutive_failures_to_open=2, failure_rate_threshold=0.25)

    primary = _make_state("SWARM_01_UPI_FRAUD", mode="ACTIVE")
    standby = _make_state("SWARM_01_UPI_FRAUD_STANDBY", mode="STANDBY")

    telemetry_bad = {
        "swarms": [
            {
                "swarm_key": "SWARM_01_UPI_FRAUD",
                "name": "UPI Primary",
                "category": "FINANCIAL_FRAUD",
                "execution_mode": "ACTIVE",
                "health_status": "DEGRADED",
                "capabilities": ["transaction_relationship_analysis", "timeline_reconstruction"],
                "security_evaluation_status": "PASSED",
                "metrics_15m": {"failure_rate": 0.45, "avg_latency_ms": 1200.0, "invalid_output_rate": 0.0},
            },
            {
                "swarm_key": "SWARM_01_UPI_FRAUD_STANDBY",
                "name": "UPI Standby",
                "category": "FINANCIAL_FRAUD",
                "execution_mode": "STANDBY",
                "health_status": "HEALTHY",
                "capabilities": ["transaction_relationship_analysis", "timeline_reconstruction"],
                "security_evaluation_status": "PASSED",
                "metrics_15m": {"failure_rate": 0.0, "avg_latency_ms": 200.0, "invalid_output_rate": 0.0},
            },
        ],
        "agents": [],
    }

    added = []
    mock_db = AsyncMock(spec=AsyncSession)
    mock_db.add = lambda o: added.append(o)

    def _side_effect_for(st_map):
        res_p = MagicMock()
        res_p.scalar_one_or_none.return_value = st_map["SWARM_01_UPI_FRAUD"]
        res_s = MagicMock()
        res_s.scalar_one_or_none.return_value = st_map["SWARM_01_UPI_FRAUD_STANDBY"]
        res_none = MagicMock()
        res_none.scalar_one_or_none.return_value = None
        return [res_p, res_s, res_none]

    # Sample 1 (single transient error): MUST NOT open circuit or create failover event
    mock_db.execute.side_effect = _side_effect_for({"SWARM_01_UPI_FRAUD": primary, "SWARM_01_UPI_FRAUD_STANDBY": standby})[:2]
    r1 = await supervisor.reconcile_swarm_telemetry(mock_db, telemetry_bad)
    assert primary.consecutive_failures == 1
    assert primary.circuit_state == "CLOSED"
    assert r1["failover_events"] == []

    # Sample 2 (sustained abnormal): opens circuit and emits L0 RECOMMENDED without calling platform bridge
    mock_db.execute.side_effect = _side_effect_for({"SWARM_01_UPI_FRAUD": primary, "SWARM_01_UPI_FRAUD_STANDBY": standby})
    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", False), \
         patch("guardian_app.core.swarm_supervisor.platform_client.invoke_bridge_action", AsyncMock()) as bridge_mock:
        r2 = await supervisor.reconcile_swarm_telemetry(mock_db, telemetry_bad)

    assert primary.consecutive_failures == 2
    assert primary.circuit_state == "OPEN"
    assert len(r2["failover_events"]) == 1
    assert bridge_mock.await_count == 0
    failover_rows = [o for o in added if isinstance(o, SwarmFailoverEvent)]
    assert len(failover_rows) == 1
    assert failover_rows[0].status == "RECOMMENDED"
    assert failover_rows[0].autonomy_level == "L0"
    assert failover_rows[0].requires_approval is True


@pytest.mark.asyncio
async def test_failover_compatibility_cooldown_and_certified_l2_execution():
    supervisor = GuardianSwarmSupervisor(failover_cooldown_minutes=15)
    primary = _make_state("SWARM_01", mode="ACTIVE", caps=["cap_a", "cap_b"])
    incompatible = _make_state("SWARM_BAD_CAPS", mode="STANDBY", caps=["cap_a"])
    isolated_sb = _make_state("SWARM_ISOLATED", mode="ISOLATED", caps=["cap_a", "cap_b"])
    valid_sb = _make_state("SWARM_01_SB", mode="STANDBY", caps=["cap_a", "cap_b", "cap_c"])

    mock_db = AsyncMock(spec=AsyncSession)
    mock_db.add = MagicMock()

    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", True):
        # 1. Incompatible capabilities rejected
        r_p = MagicMock(); r_p.scalar_one_or_none.return_value = primary
        r_inc = MagicMock(); r_inc.scalar_one_or_none.return_value = incompatible
        mock_db.execute.side_effect = [r_p, r_inc]
        with pytest.raises(ValueError, match="incompatible"):
            await supervisor.trigger_failover(mock_db, primary_swarm_key="SWARM_01", standby_swarm_key="SWARM_BAD_CAPS", reason="test")

        # 2. ISOLATED standby rejected
        r_iso = MagicMock(); r_iso.scalar_one_or_none.return_value = isolated_sb
        mock_db.execute.side_effect = [r_p, r_iso]
        with pytest.raises(ValueError, match="incompatible"):
            await supervisor.trigger_failover(mock_db, primary_swarm_key="SWARM_01", standby_swarm_key="SWARM_ISOLATED", reason="test")

        # 3. Valid compatible certified failover executes bridge & marks VERIFIED
        r_ok = MagicMock(); r_ok.scalar_one_or_none.return_value = valid_sb
        r_none = MagicMock(); r_none.scalar_one_or_none.return_value = None
        mock_db.execute.side_effect = [r_p, r_ok, r_none]
        with patch(
            "guardian_app.core.swarm_supervisor.platform_client.invoke_bridge_action",
            AsyncMock(return_value={"status": "EXECUTED", "redirected_tasks": 3, "manual_reconcile_tasks": 1}),
        ) as invoke_mock:
            ev = await supervisor.trigger_failover(
                mock_db,
                primary_swarm_key="SWARM_01",
                standby_swarm_key="SWARM_01_SB",
                reason="High error rate",
                idempotency_key="fo-key-1",
            )
        assert invoke_mock.await_count == 1
        assert ev.status == "VERIFIED"
        assert ev.outcome_verified is True
        assert ev.reconciled_task_count == 3
        assert primary.execution_mode == "ISOLATED"
        assert valid_sb.execution_mode == "ACTIVE"

        # 4. Immediate repeat triggers cooldown suppression
        mock_db.execute.side_effect = [r_p, r_ok]
        with pytest.raises(ValueError, match="cooldown"):
            await supervisor.trigger_failover(
                mock_db,
                primary_swarm_key="SWARM_01",
                standby_swarm_key="SWARM_01_SB",
                reason="Flapping retry",
            )


@pytest.mark.asyncio
async def test_swarm_api_enforces_l0_lock_and_returns_lifecycle():
    mock_db = AsyncMock(spec=AsyncSession)
    sw = _make_state("SWARM_01_UPI_FRAUD", mode="ACTIVE")
    r_swarms = MagicMock(); r_swarms.scalars.return_value.all.return_value = [sw]
    r_rel = MagicMock(); r_rel.scalars.return_value.all.return_value = [
        AgentReleaseRecord(
            id=uuid.uuid4(),
            agent_key="transaction_agent",
            version="1.0.0",
            release_stage="PRODUCTION",
            is_approved=True,
        )
    ]
    r_eval = MagicMock(); r_eval.scalars.return_value.all.return_value = []

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[verify_inbound_service_hmac] = lambda: ("v1", "test-nonce-123456")
    try:
        with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", False):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                mock_db.execute.side_effect = [r_swarms]
                r_list = await client.get("/v1/guardian/swarms?sync_live=false")
                assert r_list.status_code == 200
                assert r_list.json()["guardian_certified"] is False
                assert r_list.json()["swarms"][0]["swarm_key"] == "SWARM_01_UPI_FRAUD"

                # L0 locks block failover, isolate, and rollback HTTP actions cleanly (403)
                r_fo = await client.post(
                    "/v1/guardian/swarms/SWARM_01_UPI_FRAUD/failover",
                    json={"standby_swarm_key": "SWARM_01_SB", "reason": "Test L0 block"},
                )
                assert r_fo.status_code == 403

                r_iso = await client.post(
                    "/v1/guardian/swarms/SWARM_01_UPI_FRAUD/isolate",
                    json={"target_mode": "ISOLATED", "reason": "Test L0 block"},
                )
                assert r_iso.status_code == 403

                r_rb = await client.post(
                    "/v1/guardian/swarms/SWARM_01_UPI_FRAUD/rollback",
                    json={"reason": "Test L0 block"},
                )
                assert r_rb.status_code == 403

                mock_db.execute.side_effect = [r_rel, r_eval]
                r_lc = await client.get("/v1/guardian/agents/transaction_agent/lifecycle")
                assert r_lc.status_code == 200
                assert r_lc.json()["releases"][0]["version"] == "1.0.0"
    finally:
        app.dependency_overrides.clear()
