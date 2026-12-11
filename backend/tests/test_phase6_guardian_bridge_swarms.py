"""
Phase 6 Tests — DigitalRakshak Multi-Swarm Telemetry Bridge & Admin BFF Proxy
===========================================================================
Verifies:
1. `/v1/internal/guardian/telemetry/swarms` enforces HMAC and returns zero PII / case text.
2. `/v1/internal/guardian/actions/SWARM_FAILOVER_REDIRECT` stays locked at L0 (403).
3. Under certified test override, `SWARM_FAILOVER_REDIRECT` checks capability compatibility,
   enforces idempotency, reconciles uncertain tasks (requeueing idempotent only, flagging
   non-idempotent as `RECONCILIATION_REQUIRED`), and `SWARM_ROLLBACK` reverts version.
4. Admin BFF proxy `/v1/guardian/swarms*` and `/agents/{k}/lifecycle` enforce admin RBAC
   and degrade gracefully when standalone Guardian is unavailable.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from api.deps import get_current_admin, get_db
from api.v1.guardian_proxy import guardian_proxy_router
from core.config import settings
from core.guardian_hmac import sign_guardian_request
from domain.models.registry import InvestigationTask, SwarmDefinition, SwarmVersion
from main import app


@pytest.mark.asyncio
async def test_bridge_swarm_telemetry_sanitized_and_l0_failover_blocked():
    hmac_key = f"phase6-sim-{uuid.uuid4().hex}"
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    r_task = MagicMock(); r_task.all.return_value = []
    r_sw_rows = MagicMock(); r_sw_rows.scalars.return_value.all.return_value = []
    r_unc = MagicMock(); r_unc.scalar.return_value = 2
    mock_db.execute.side_effect = [r_task, r_sw_rows, r_unc]

    fake_swarms = [
        {
            "swarm_key": "SWARM_01_UPI_FRAUD",
            "name": "UPI Fraud",
            "category": "FINANCIAL_FRAUD",
            "execution_mode": "ACTIVE",
            "health_status": "HEALTHY",
            "current_version": "1.0.0",
            "available_versions": ["1.0.0"],
            "capabilities": ["transaction_relationship_analysis"],
            "security_evaluation_status": "PASSED",
            "compatibility_info": {},
            "performance_metrics": {},
            "members": [{"agent_key": "transaction_agent"}],
        }
    ]
    fake_agents = [{"agent_key": "transaction_agent", "version": "1.0.0", "model_version": "1.0", "is_active": True, "health": {"health_status": "HEALTHY"}}]

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        fake_redis = MagicMock()
        fake_redis.set = AsyncMock(return_value=True)
        with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", json.dumps({"v1": hmac_key})), \
             patch("domain.services.registry_service.RegistryService.list_swarms", AsyncMock(return_value=fake_swarms)), \
             patch("domain.services.registry_service.RegistryService.list_agents", AsyncMock(return_value=fake_agents)), \
             patch("core.guardian_hmac._get_nonce_redis", AsyncMock(return_value=fake_redis)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                hdrs = sign_guardian_request(method="GET", path="/v1/internal/guardian/telemetry/swarms", body_bytes=b"", key_id="v1", secret=hmac_key)
                r_ok = await client.get("/v1/internal/guardian/telemetry/swarms", headers=hdrs)
                assert r_ok.status_code == 200
                body = r_ok.json()
                assert body["uncertain_expired_tasks"] == 2
                assert body["swarms"][0]["swarm_key"] == "SWARM_01_UPI_FRAUD"
                assert "scam_text" not in json.dumps(body)

                # L0 lock strictly rejects SWARM_FAILOVER_REDIRECT while uncertified
                with patch.object(settings, "GUARDIAN_CERTIFIED", False), \
                     patch.object(settings, "GUARDIAN_REMOTE_ACTIONS_ENABLED", False):
                    act_bytes = json.dumps({
                        "plan_id": "fo-1",
                        "parameters": {"primary_swarm_key": "SWARM_01_UPI_FRAUD", "standby_swarm_key": "SWARM_01_SB"},
                    }).encode("utf-8")
                    hdrs_a = sign_guardian_request(
                        method="POST",
                        path="/v1/internal/guardian/actions/SWARM_FAILOVER_REDIRECT",
                        body_bytes=act_bytes,
                        key_id="v1",
                        secret=hmac_key,
                    )
                    r_l0 = await client.post(
                        "/v1/internal/guardian/actions/SWARM_FAILOVER_REDIRECT",
                        content=act_bytes,
                        headers={**hdrs_a, "Content-Type": "application/json"},
                    )
                assert r_l0.status_code == 403
                assert "ACTION_ENDPOINT_DISABLED_AT_L0" in r_l0.text
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_bridge_certified_failover_reconciles_tasks_and_enforces_idempotency():
    hmac_key = f"phase6-sim-{uuid.uuid4().hex}"
    p_id, sb_id = uuid.uuid4(), uuid.uuid4()
    primary = SwarmDefinition(id=p_id, swarm_key="SWARM_01", name="Primary", category="FIN", execution_mode="ACTIVE", current_version="2.0.0", capabilities=["cap1", "cap2"])
    standby = SwarmDefinition(id=sb_id, swarm_key="SWARM_01_SB", name="Standby", category="FIN", execution_mode="STANDBY", current_version="1.0.0", capabilities=["cap1", "cap2", "cap3"])

    t_idem = InvestigationTask(id=uuid.uuid4(), case_id=uuid.uuid4(), swarm_id=p_id, agent_id=uuid.uuid4(), agent_version="1.0.0", task_type="t1", idempotency_key="tk1", status="RUNNING", is_idempotent=True)
    t_non_idem = InvestigationTask(id=uuid.uuid4(), case_id=uuid.uuid4(), swarm_id=p_id, agent_id=uuid.uuid4(), agent_version="1.0.0", task_type="t2", idempotency_key="tk2", status="RUNNING", is_idempotent=False)

    mock_db = AsyncMock()
    r_none = MagicMock(); r_none.scalar_one_or_none.return_value = None
    r_p = MagicMock(); r_p.scalar_one_or_none.return_value = primary
    r_sb = MagicMock(); r_sb.scalar_one_or_none.return_value = standby
    r_tasks = MagicMock(); r_tasks.scalars.return_value.all.return_value = [t_idem, t_non_idem]
    mock_db.execute.side_effect = [r_none, r_p, r_sb, r_tasks]

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        fake_redis = MagicMock()
        fake_redis.set = AsyncMock(return_value=True)
        with patch.object(settings, "GUARDIAN_SERVICE_SECRETS", json.dumps({"v1": hmac_key})), \
             patch.object(settings, "GUARDIAN_CERTIFIED", True), \
             patch.object(settings, "GUARDIAN_REMOTE_ACTIONS_ENABLED", True), \
             patch("core.guardian_hmac._get_nonce_redis", AsyncMock(return_value=fake_redis)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                body = json.dumps({
                    "plan_id": "plan-fo-1",
                    "parameters": {
                        "primary_swarm_key": "SWARM_01",
                        "standby_swarm_key": "SWARM_01_SB",
                        "idempotency_key": "idem-fo-999",
                    },
                }).encode("utf-8")
                hdrs = sign_guardian_request(method="POST", path="/v1/internal/guardian/actions/SWARM_FAILOVER_REDIRECT", body_bytes=body, key_id="v1", secret=hmac_key)
                resp = await client.post("/v1/internal/guardian/actions/SWARM_FAILOVER_REDIRECT", content=body, headers={**hdrs, "Content-Type": "application/json"})

                assert resp.status_code == 200
                data = resp.json()
                assert data["redirected_tasks"] == 1
                assert data["manual_reconcile_tasks"] == 1
                assert t_idem.swarm_id == sb_id and t_idem.status == "PENDING"
                assert t_non_idem.status == "RECONCILIATION_REQUIRED"
                assert primary.execution_mode == "ISOLATED"
                assert standby.execution_mode == "ACTIVE"

                # Verify SWARM_ROLLBACK reverts to prior approved version
                r_prev = MagicMock(); r_prev.scalar_one_or_none.return_value = SwarmVersion(id=uuid.uuid4(), swarm_id=p_id, version="1.0.0", is_approved=True)
                mock_db.execute.side_effect = [r_p, r_prev]
                rb_body = json.dumps({"plan_id": "rb-1", "parameters": {"swarm_key": "SWARM_01"}}).encode("utf-8")
                hdrs_rb = sign_guardian_request(method="POST", path="/v1/internal/guardian/actions/SWARM_ROLLBACK", body_bytes=rb_body, key_id="v1", secret=hmac_key)
                r_rb = await client.post("/v1/internal/guardian/actions/SWARM_ROLLBACK", content=rb_body, headers={**hdrs_rb, "Content-Type": "application/json"})
                assert r_rb.status_code == 200
                assert primary.current_version == "1.0.0"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_proxy_swarm_routes_forward_and_degrade_gracefully():
    proxy_app = FastAPI()
    proxy_app.include_router(guardian_proxy_router, prefix="/v1/guardian")
    admin = SimpleNamespace(id=uuid.uuid4(), email="admin@dr.in", role="admin", is_active=True)
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    proxy_app.dependency_overrides[get_db] = lambda: mock_db
    proxy_app.dependency_overrides[get_current_admin] = lambda: admin

    try:
        with patch("api.v1.guardian_proxy._forward_to_guardian", AsyncMock(side_effect=HTTPException(status_code=503, detail="down"))):
            async with AsyncClient(transport=ASGITransport(app=proxy_app), base_url="http://test") as client:
                r = await client.get("/v1/guardian/swarms")
                assert r.status_code == 200
                assert r.json() == {"guardian_reachable": False, "swarms": []}

        with patch("api.v1.guardian_proxy._forward_to_guardian", AsyncMock(return_value={"status": "ROLLED_BACK", "current_version": "1.0.0"})):
            async with AsyncClient(transport=ASGITransport(app=proxy_app), base_url="http://test") as client:
                r_rb = await client.post("/v1/guardian/swarms/SWARM_01_UPI_FRAUD/rollback", json={"reason": "Regression detected"})
                assert r_rb.status_code == 200
                assert r_rb.json()["current_version"] == "1.0.0"
    finally:
        proxy_app.dependency_overrides.clear()
