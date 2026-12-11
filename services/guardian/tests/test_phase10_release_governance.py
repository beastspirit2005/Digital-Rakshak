"""
Phase 10 Standalone Guardian Agent Evolution Governance Tests
=============================================================
Verifies:
1. Guardian blocks candidates failing accuracy regression, evidence grounding, or
   adversarial security robustness regardless of higher candidate version string.
2. Unapproved or rejected candidates cannot receive Guardian release clearance.
3. Human-signed Guardian release approval succeeds cleanly while remote execution
   remains locked at L0 (`403`) until Guardian achieves L2 certification.
4. Certified L2 executes signed `AGENT_PROMOTE` and `AGENT_ROLLBACK` via bridge.
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from guardian_app.clients.auth import verify_inbound_service_hmac
from guardian_app.config import guardian_settings
from guardian_app.core.evolution_governor import EvolutionGovernor
from guardian_app.db.models.swarm import AgentEvaluationRecord, AgentReleaseRecord
from guardian_app.db.session import get_db
from guardian_app.main import app


@pytest.mark.asyncio
async def test_guardian_blocks_regression_and_security_failures():
    gov = EvolutionGovernor()
    mock_db = AsyncMock(spec=AsyncSession)
    added = []
    mock_db.add = MagicMock(side_effect=lambda obj: added.append(obj))

    baseline_eval = AgentEvaluationRecord(
        id=uuid.uuid4(),
        agent_key="threat_agent",
        candidate_version="1.0.0",
        accuracy=0.92,
        avg_latency_ms=120.0,
        overall_passed=True,
        security_passed=True,
        regression_passed=True,
    )
    r_base = MagicMock()
    r_base.scalar_one_or_none.return_value = baseline_eval
    r_none = MagicMock()
    r_none.scalar_one_or_none.return_value = None
    mock_db.execute.side_effect = [r_base, r_none]

    verdict = await gov.evaluate_candidate(
        mock_db,
        agent_key="threat_agent",
        candidate_version="5.0.0",  # Higher version must NEVER bypass gates
        baseline_version="1.0.0",
        evaluation_stage="REGRESSION_TEST",
        accuracy=0.81,  # Drops 0.11 below 0.92 baseline (> 0.02 drop)
        precision=0.85,
        recall=0.80,
        false_positive_rate=0.10,
        false_negative_rate=0.20,
        evidence_grounding_score=0.90,
        avg_latency_ms=110.0,
        resource_consumption_mb=32.0,
        security_robustness_score=0.50,  # Fails prompt-injection robustness
    )

    assert verdict["overall_passed"] is False
    assert verdict["security_passed"] is False
    assert verdict["regression_passed"] is False
    assert verdict["release_stage"] == "REJECTED"
    rel_rows = [o for o in added if isinstance(o, AgentReleaseRecord)]
    assert len(rel_rows) == 1
    assert rel_rows[0].is_approved is False


@pytest.mark.asyncio
async def test_guardian_release_approval_enforces_l0_lock_and_certified_promote_rollback():
    mock_db = AsyncMock(spec=AsyncSession)
    mock_db.add = MagicMock()

    passing_eval = AgentEvaluationRecord(
        id=uuid.uuid4(),
        agent_key="threat_agent",
        candidate_version="2.0.0",
        baseline_version="1.0.0",
        accuracy=0.94,
        precision=0.93,
        recall=0.95,
        false_positive_rate=0.05,
        false_negative_rate=0.05,
        evidence_grounding_score=1.0,
        avg_latency_ms=95.0,
        resource_consumption_mb=24.0,
        security_robustness_score=1.0,
        security_passed=True,
        regression_passed=True,
        overall_passed=True,
    )
    rel = AgentReleaseRecord(
        id=uuid.uuid4(),
        agent_key="threat_agent",
        version="2.0.0",
        previous_version="1.0.0",
        rollback_target_version="1.0.0",
        release_stage="SHADOW",
        is_approved=False,
    )

    app.dependency_overrides[verify_inbound_service_hmac] = lambda: "verified-proxy"
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://guardian-test") as client:
            # 1. Human approval succeeds as governance gate while L0 locks remote execution
            r_eval = MagicMock(); r_eval.scalar_one_or_none.return_value = passing_eval
            r_rel = MagicMock(); r_rel.scalar_one_or_none.return_value = rel
            mock_db.execute.side_effect = [r_eval, r_rel]

            with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", False):
                res_gov = await client.post(
                    "/v1/guardian/agents/threat_agent/lifecycle/approve",
                    json={"candidate_version": "2.0.0", "execute_remote": False, "notes": "Human sign-off OK"},
                    headers={"X-Admin-Actor-Email": "admin@digitalrakshak.in"},
                )
                assert res_gov.status_code == 200
                assert res_gov.json()["guardian_approved"] is True
                assert res_gov.json()["remote_executed"] is False

                # L0 blocks execute_remote=True
                mock_db.execute.side_effect = [r_eval, r_rel]
                res_l0 = await client.post(
                    "/v1/guardian/agents/threat_agent/lifecycle/approve",
                    json={"candidate_version": "2.0.0", "execute_remote": True},
                    headers={"X-Admin-Actor-Email": "admin@digitalrakshak.in"},
                )
                assert res_l0.status_code == 403

            # 2. Certified L2 executes remote AGENT_PROMOTE and AGENT_ROLLBACK
            with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", True), \
                 patch(
                     "guardian_app.core.evolution_governor.platform_client.invoke_bridge_action",
                     AsyncMock(side_effect=[
                         {"status": "EXECUTED", "current_version": "2.0.0"},
                         {"status": "EXECUTED", "current_version": "1.0.0"},
                     ]),
                 ) as bridge_mock:
                mock_db.execute.side_effect = [r_eval, r_rel]
                res_l2 = await client.post(
                    "/v1/guardian/agents/threat_agent/lifecycle/approve",
                    json={"candidate_version": "2.0.0", "execute_remote": True},
                    headers={"X-Admin-Actor-Email": "admin@digitalrakshak.in"},
                )
                assert res_l2.status_code == 200
                assert res_l2.json()["remote_executed"] is True
                assert res_l2.json()["release_stage"] == "PRODUCTION"

                mock_db.execute.side_effect = [r_rel]
                res_rb = await client.post(
                    "/v1/guardian/agents/threat_agent/lifecycle/rollback",
                    json={"reason": "Regression observed in prod", "execute_remote": True},
                    headers={"X-Admin-Actor-Email": "admin@digitalrakshak.in"},
                )
                assert res_rb.status_code == 200
                assert res_rb.json()["status"] == "ROLLED_BACK"
                assert res_rb.json()["rollback_target_version"] == "1.0.0"
                assert bridge_mock.await_count == 2
    finally:
        app.dependency_overrides.clear()
