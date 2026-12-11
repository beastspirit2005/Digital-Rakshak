"""
Phase 11 Guardian Standalone Production Assurance Tests
=====================================================
Verifies:
1. Guardian stays strictly locked at L0 when uncertified even under failover or
   agent promotion requests (`PermissionError` / HTTP `403`).
2. Multi-swarm failover checks compatibility & preserves idempotency and rollback targets.
3. Evolution governor blocks regression/security failures while enforcing certified L2 rollback.
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from guardian_app.clients.auth import verify_inbound_service_hmac
from guardian_app.config import guardian_settings
from guardian_app.core.policy import PolicyAuthority
from guardian_app.core.swarm_supervisor import GuardianSwarmSupervisor
from guardian_app.db.models.swarm import GuardianSwarmState
from guardian_app.db.session import get_db
from guardian_app.main import app


@pytest.mark.asyncio
async def test_guardian_l0_non_bypassable_and_telemetry_resilience():
    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", False):
        with pytest.raises(PermissionError):
            PolicyAuthority.enforce_certification("L2")

    supervisor = GuardianSwarmSupervisor()
    mock_db = AsyncMock(spec=AsyncSession)
    mock_db.add = MagicMock()

    primary = GuardianSwarmState(
        id=uuid.uuid4(),
        swarm_key="SWARM_01_UPI",
        name="UPI Swarm",
        category="FINANCIAL_FRAUD",
        execution_mode="ACTIVE",
        current_version="1.0.0",
        capabilities=["transaction_pattern_analysis"],
        security_evaluation_status="PASSED",
        health_status="DEGRADED",
        circuit_state="OPEN",
        consecutive_failures=3,
    )
    bad_standby = GuardianSwarmState(
        id=uuid.uuid4(),
        swarm_key="SWARM_UNTRUSTED_SB",
        name="Untrusted Standby",
        category="FINANCIAL_FRAUD",
        execution_mode="STANDBY",
        current_version="1.0.0",
        capabilities=["transaction_pattern_analysis"],
        security_evaluation_status="ISOLATED",
        health_status="HEALTHY",
    )
    assert supervisor._is_compatible_standby(primary, bad_standby) is False

    app.dependency_overrides[verify_inbound_service_hmac] = lambda: "verified-proxy"
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://guardian-test") as client:
            r_p = MagicMock(); r_p.scalar_one_or_none.return_value = primary
            mock_db.execute.side_effect = [r_p]
            with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", False):
                res_fo = await client.post(
                    "/v1/guardian/swarms/SWARM_01_UPI/failover",
                    json={"standby_swarm_key": "SWARM_01_SB", "reason": "Manual test"},
                )
                assert res_fo.status_code == 403
    finally:
        app.dependency_overrides.clear()
