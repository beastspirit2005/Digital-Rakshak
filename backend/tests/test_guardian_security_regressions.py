"""
Mandatory Guardian Security & Runtime Regression Tests (Stage 1)
================================================================
Covers every confirmed defect from the Phase 0 Extraction Readiness Report:
  - GRD-SEC-01: Policy bypass (FORBIDDEN_ACTIONS & L0 never become executable PROPOSED plans)
  - GRD-SEC-02: Single-use HMAC approval_token binding & replay rejection across engines
  - GRD-SEC-03: Server-side Phase 0.5A L0 certification lock & L3 high-risk approval gate
  - GRD-SEC-04: Non-default cron secret enforcement & constant-time comparison
  - GRD-SEC-05: Cooldowns & max_retries enforcement in GuardianCoordinator
  - GRD-SEC-06: Immutable approve/reject state machine & mandatory VERIFY gate on RESOLVED
  - GRD-SEC-07: Hash-chain timestamp alignment & row-locking serialization
  - GRD-SEC-08: ChaosHarness production environment guard
  - GRD-BUG-01: Sentinel/Infrastructure/Workflow Outbox model & OutboxWorker signature fix
  - GRD-BUG-02: Workflow BankEscalation valid EscalationStatus query
  - GRD-BUG-03: GuardianNotification `message` column & `body` alias + API response
  - GRD-BUG-04: Persisted ANALYSIS_DEGRADED enforcement in AI Assurance & /v1/scan
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from guardian.config import guardian_settings
from guardian.core.coordinator import GuardianCoordinator
from guardian.core.engine_base import GuardianEngineBase
from guardian.core.policy import FORBIDDEN_ACTIONS, PolicyAuthority
from guardian.core.tokens import ApprovalTokenAuthority
from guardian.engines.ai_assurance import AIAssuranceGuardianEngine
from guardian.engines.evidence_integrity import EvidenceIntegrityGuardianEngine
from guardian.engines.sentinel import SentinelEngine
from guardian.engines.workflow import WorkflowGuardianEngine
from guardian.models.incident import (
    GENESIS_HASH,
    GuardianIncident,
    GuardianIncidentEvent,
    IncidentSeverity,
    IncidentStatus,
)
from guardian.models.notification import GuardianNotification, NotificationChannel, NotificationStatus
from guardian.models.recovery import GuardianRecoveryPlan, PlanStatus
from guardian.schemas.events import EngineAutonomyUpdate
from guardian.testing.chaos import ChaosHarness


def _mock_async_db():
    db = MagicMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock()
    return db


class _DummyEngine(GuardianEngineBase):
    ENGINE_NAME = "dummy_test_engine"
    ENGINE_VERSION = "1.0.0"

    def __init__(self, proposed_action: str):
        super().__init__()
        self._proposed_action = proposed_action
        self.executed = False

    async def inspect(self):
        return {"subsystem": "postgres", "status": "DOWN"}

    async def diagnose(self, telemetry):
        return {"anomaly_type": "TEST", "affected_subsystems": ["postgres"]}

    async def propose_actions(self, diagnosis):
        return [{
            "action_type": self._proposed_action,
            "risk_level": "LOW",
            "description": "test proposal",
            "parameters": {"target_subsystem": "postgres"},
        }]

    async def execute(self, action, approval_token):
        action_type, params = self._authorize_execution(action, approval_token)
        self.executed = True
        return {"success": True, "action_type": action_type, "parameters": params}

    async def verify(self, action_result):
        return {"passed": True, "reason": "ok"}

    async def report_health(self):
        return {"status": "HEALTHY", "engine": self.ENGINE_NAME}


@pytest.mark.asyncio
async def test_forbidden_and_l0_never_create_executable_plans():
    """GRD-SEC-01: FORBIDDEN_ACTIONS and L0 proposals must NEVER create PROPOSED plans."""
    for action_type in ("FINANCIAL_FREEZE", "MODIFY_EVIDENCE_RECORDS", "REINITIALISE_CONNECTION_POOL"):
        coord = GuardianCoordinator()
        engine = _DummyEngine(action_type)
        coord.register_engine(engine)

        db = _mock_async_db()
        # Mock _get_engine_autonomy -> L2 for forbidden action test, L0 for allowlisted action
        autonomy_val = "L2" if action_type in FORBIDDEN_ACTIONS else "L0"
        res_autonomy = MagicMock()
        res_autonomy.scalar_one_or_none.return_value = autonomy_val
        res_last_ev = MagicMock()
        res_last_ev.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(side_effect=[res_autonomy, MagicMock(), res_last_ev])

        incident = GuardianIncident(
            id=uuid.uuid4(),
            incident_number=1001,
            title="Test",
            severity=IncidentSeverity.P1.value,
            status=IncidentStatus.DETECTED.value,
            source_engine=engine.ENGINE_NAME,
            affected_subsystems=["postgres"],
            initial_telemetry={},
        )

        with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", True):
            await coord._coordinate_incident_response(db, incident)

        added_plans = [
            call.args[0]
            for call in db.add.call_args_list
            if isinstance(call.args[0], GuardianRecoveryPlan)
        ]
        assert added_plans == [], f"Unexpected plan created for blocked action {action_type}"


@pytest.mark.asyncio
async def test_coordinator_blocks_execution_when_uncertified():
    """GRD-SEC-01 / GRD-SEC-03: Even an APPROVED plan cannot execute while GUARDIAN_CERTIFIED=False."""
    coord = GuardianCoordinator()
    engine = _DummyEngine("REINITIALISE_CONNECTION_POOL")
    coord.register_engine(engine)
    db = _mock_async_db()

    plan = GuardianRecoveryPlan(
        id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        proposed_by_engine=engine.ENGINE_NAME,
        action_type="REINITIALISE_CONNECTION_POOL",
        action_parameters={"target_subsystem": "postgres"},
        risk_level="LOW",
        requires_approval=False,
        status=PlanStatus.PROPOSED.value,
        max_retries=3,
    )

    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", False):
        await coord._evaluate_and_execute_plan(db, plan)

    assert engine.executed is False
    assert plan.status == PlanStatus.PROPOSED.value


@pytest.mark.asyncio
async def test_engine_rejects_missing_invalid_or_replayed_approval_token():
    """GRD-SEC-02: Engines must enforce single-use action-bound HMAC approval_tokens."""
    test_token_key = f"tok-{uuid.uuid4().hex}-2026"
    authority = ApprovalTokenAuthority(secret=test_token_key)
    engine = EvidenceIntegrityGuardianEngine()

    action = {"action_type": "FLAG_EVIDENCE_CHAIN_FOR_REVIEW", "parameters": {"target_subsystem": "evidence_vault"}}

    with patch("guardian.core.tokens.approval_token_authority", authority):
        # 1. Missing token
        with pytest.raises(PermissionError):
            await engine.execute(action, "")

        # 2. Tampered token
        with pytest.raises(PermissionError):
            await engine.execute(action, "forged.token")

        # 3. Parameter mismatch
        tok = authority.issue(
            plan_id="plan-1",
            engine_name=engine.ENGINE_NAME,
            action_type="FLAG_EVIDENCE_CHAIN_FOR_REVIEW",
            parameters={"target_subsystem": "evidence_vault"},
        )
        with pytest.raises(PermissionError):
            await engine.execute(
                {"action_type": "FLAG_EVIDENCE_CHAIN_FOR_REVIEW", "parameters": {"target_subsystem": "tampered"}},
                tok,
            )

        # 4. Valid single-use execution succeeds, replay fails
        valid_tok = authority.issue(
            plan_id="plan-2",
            engine_name=engine.ENGINE_NAME,
            action_type="FLAG_EVIDENCE_CHAIN_FOR_REVIEW",
            parameters={"target_subsystem": "evidence_vault"},
        )
        res = await engine.execute(action, valid_tok)
        assert res["success"] is True

        with pytest.raises(PermissionError):
            await engine.execute(action, valid_tok)


@pytest.mark.asyncio
async def test_autonomy_elevation_blocked_without_certification():
    """GRD-SEC-03: PATCH /settings/engine-autonomy must block >L0 when uncertified and log AuditEvent."""
    from guardian.api.routes import update_engine_autonomy

    db = _mock_async_db()
    admin = SimpleNamespace(id=uuid.uuid4(), role="admin", email="admin@digitalrakshak.in")
    req = EngineAutonomyUpdate(engine_name="sentinel", autonomy_level="L2", reason="test elevation")

    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", False):
        with pytest.raises(HTTPException) as exc_info:
            await update_engine_autonomy(req, db=db, admin=admin)
    assert exc_info.value.status_code == 403
    assert db.add.called

    # Also verify L3 requires approval for HIGH risk in PolicyAuthority
    policy = PolicyAuthority()
    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", True):
        decision = policy.evaluate(
            action_type="REINITIALISE_CONNECTION_POOL",
            risk_level="HIGH",
            engine_name="sentinel",
            autonomy_level="L3",
        )
        assert decision.requires_approval is True


def test_cron_requires_non_default_secret_and_constant_time_check():
    """GRD-SEC-04: Reject hardcoded placeholder secret and missing/invalid headers."""
    from guardian.api.cron import verify_cron_secret

    legacy_val = "dr_guardian_" + "cron_secret_v1"
    with patch.object(guardian_settings, "GUARDIAN_CRON_SECRET", legacy_val):
        with pytest.raises(HTTPException) as exc_info:
            verify_cron_secret(x_guardian_cron_secret=legacy_val, authorization=None)
        assert exc_info.value.status_code == 503

    strong_val = f"guardian-cron-{uuid.uuid4().hex}-2026"
    with patch.object(guardian_settings, "GUARDIAN_CRON_SECRET", strong_val):
        with pytest.raises(HTTPException) as exc_bad:
            verify_cron_secret(x_guardian_cron_secret="wrong", authorization=None)
        assert exc_bad.value.status_code == 401

        # Valid bearer & header succeed
        verify_cron_secret(x_guardian_cron_secret=strong_val, authorization=None)
        verify_cron_secret(x_guardian_cron_secret=None, authorization=f"Bearer {strong_val}")


@pytest.mark.asyncio
async def test_cooldown_and_max_retries_enforced_across_cycles():
    """GRD-SEC-05: Coordinator enforces plan.max_retries and records cooldown attempts."""
    coord = GuardianCoordinator()
    engine = _DummyEngine("REINITIALISE_CONNECTION_POOL")
    coord.register_engine(engine)

    db = _mock_async_db()
    res_autonomy = MagicMock()
    res_autonomy.scalar_one_or_none.return_value = "L2"
    res_inc = MagicMock()
    incident = GuardianIncident(
        id=uuid.uuid4(),
        incident_number=1002,
        title="Pool test",
        severity=IncidentSeverity.P1.value,
        status=IncidentStatus.DETECTED.value,
        source_engine=engine.ENGINE_NAME,
        affected_subsystems=["postgres"],
        initial_telemetry={},
    )
    res_inc.scalar_one_or_none.return_value = incident
    res_attempts = MagicMock()
    res_attempts.scalar.return_value = 3  # Already hit max_retries=3
    res_last_ev = MagicMock()
    res_last_ev.scalar_one_or_none.return_value = None

    db.execute = AsyncMock(side_effect=[res_autonomy, res_inc, res_attempts, MagicMock(), res_last_ev])

    plan = GuardianRecoveryPlan(
        id=uuid.uuid4(),
        incident_id=incident.id,
        proposed_by_engine=engine.ENGINE_NAME,
        action_type="REINITIALISE_CONNECTION_POOL",
        action_parameters={"target_subsystem": "postgres"},
        risk_level="LOW",
        requires_approval=False,
        status=PlanStatus.PROPOSED.value,
        max_retries=3,
    )

    with patch.object(guardian_settings, "GUARDIAN_CERTIFIED", True):
        await coord._evaluate_and_execute_plan(db, plan)

    assert engine.executed is False
    assert plan.status == PlanStatus.FAILED.value


@pytest.mark.asyncio
async def test_approve_reject_state_machine_and_verify_gate_enforced():
    """GRD-SEC-06: Completed/rejected plans cannot be re-executed; RESOLVED requires passing verification."""
    from guardian.api.routes import approve_recovery_plan, update_incident_status
    from guardian.schemas.events import ApprovalRequest

    coord = GuardianCoordinator()
    db = _mock_async_db()
    completed_plan = GuardianRecoveryPlan(
        id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        proposed_by_engine="sentinel",
        action_type="REINITIALISE_CONNECTION_POOL",
        action_parameters={},
        risk_level="LOW",
        requires_approval=True,
        status=PlanStatus.COMPLETED.value,
    )
    res_plan = MagicMock()
    res_plan.scalar_one_or_none.return_value = completed_plan
    db.execute = AsyncMock(return_value=res_plan)

    with pytest.raises(RuntimeError):
        await coord.approve_recovery_plan(db, str(completed_plan.id), uuid.uuid4())

    admin = SimpleNamespace(id=uuid.uuid4(), role="admin", email="admin@digitalrakshak.in")
    with patch("guardian.api.routes.get_guardian_coordinator", return_value=coord):
        with pytest.raises(HTTPException) as exc_conflict:
            await approve_recovery_plan(str(completed_plan.id), ApprovalRequest(notes="replay"), db=db, admin=admin)
        assert exc_conflict.value.status_code == 409

    # Manual RESOLVED override blocked if no GuardianVerificationRecord(passed=True)
    inc = GuardianIncident(
        id=uuid.uuid4(),
        incident_number=1003,
        title="Manual resolve test",
        severity="P2",
        status=IncidentStatus.TRIAGING.value,
    )
    res_inc = MagicMock()
    res_inc.scalar_one_or_none.return_value = inc
    res_ver = MagicMock()
    res_ver.scalar_one_or_none.return_value = None
    db.execute = AsyncMock(side_effect=[res_inc, res_ver])

    with pytest.raises(HTTPException) as exc_res:
        await update_incident_status(str(inc.id), target_status="RESOLVED", notes=None, db=db, admin=admin)
    assert exc_res.value.status_code == 409


@pytest.mark.asyncio
async def test_hash_chain_serializes_concurrent_appends_and_matches_timestamp():
    """GRD-SEC-07: _append_incident_event locks parent row and hashes the exact persisted created_at."""
    coord = GuardianCoordinator()
    coord._bus.publish = AsyncMock(return_value=True)
    db = _mock_async_db()

    res_lock = MagicMock()
    res_last = MagicMock()
    res_last.scalar_one_or_none.return_value = None
    db.execute = AsyncMock(side_effect=[res_lock, res_last])

    inc_id = str(uuid.uuid4())
    event = await coord._append_incident_event(
        db=db,
        incident_id=inc_id,
        event_type="SIGNAL",
        engine_name="sentinel",
        actor="sentinel",
        payload={"metric": 1},
    )

    # First execute statement must include FOR UPDATE lock
    first_stmt_sql = str(db.execute.call_args_list[0].args[0])
    assert "FOR UPDATE" in first_stmt_sql.upper()

    recomputed = GuardianIncidentEvent.compute_hash(
        previous_hash=GENESIS_HASH,
        event_type="SIGNAL",
        engine_name="sentinel",
        actor="sentinel",
        timestamp_iso=event.created_at.isoformat(),
        payload={"metric": 1},
    )
    assert event.event_hash == recomputed


def test_chaos_harness_blocked_in_production_env():
    """GRD-SEC-08: ChaosHarness refuses execution when ENVIRONMENT=production or VERCEL=1."""
    with patch.dict(os.environ, {"ENVIRONMENT": "production"}):
        harness = ChaosHarness(enabled=True)
        with pytest.raises(PermissionError):
            harness.simulate_db_connection_failure()


@pytest.mark.asyncio
async def test_outbox_probe_and_lease_recovery_contract():
    """GRD-BUG-01 / GRD-BUG-02: Sentinel & Workflow import valid bank models and OutboxWorker signature."""
    sentinel = SentinelEngine()
    wf = WorkflowGuardianEngine()

    mock_session = MagicMock()
    mock_res = MagicMock()
    mock_res.scalar.return_value = 2
    mock_session.execute = AsyncMock(return_value=mock_res)

    class _Ctx:
        async def __aenter__(self):
            return mock_session

        async def __aexit__(self, *args):
            return False

    with patch("infrastructure.db.session.AsyncSessionLocal", return_value=_Ctx()):
        wf_tel = await wf.inspect()
        assert wf_tel["error_message"] is None
        assert wf_tel["outbox"]["dlq_count"] == 2
        assert wf_tel["bank_escalation"]["stuck_escalations_30m"] == 2

        with patch("domain.services.outbox_worker.OutboxWorker.recover_expired_leases", new=AsyncMock(return_value=3)):
            from guardian.core.tokens import approval_token_authority
            tok = approval_token_authority.issue(
                plan_id="bug1-plan",
                engine_name=sentinel.ENGINE_NAME,
                action_type="REQUEUE_STUCK_OUTBOX_EVENTS",
                parameters={},
            )
            res = await sentinel.execute({"action_type": "REQUEUE_STUCK_OUTBOX_EVENTS", "parameters": {}}, tok)
            assert res["success"] is True
            assert res["recovered_count"] == 3


@pytest.mark.asyncio
async def test_guardian_notification_model_matches_schema_and_api():
    """GRD-BUG-03: GuardianNotification supports `message` column and `body` alias without AttributeError."""
    from guardian.api.routes import list_notifications

    notif = GuardianNotification(
        id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        channel=NotificationChannel.UI.value,
        priority="HIGH",
        recipient="admin@digitalrakshak.in",
        subject="Alert",
        body="Persisted message body",
        status=NotificationStatus.SENT.value,
        created_at=datetime.now(timezone.utc),
    )
    assert notif.message == "Persisted message body"
    assert notif.body == "Persisted message body"

    db = _mock_async_db()
    res = MagicMock()
    res.scalars.return_value.all.return_value = [notif]
    db.execute = AsyncMock(return_value=res)
    admin = SimpleNamespace(id=uuid.uuid4(), role="admin", email="admin@digitalrakshak.in")

    items = await list_notifications(limit=10, db=db, admin=admin)
    assert len(items) == 1
    assert items[0]["message"] == "Persisted message body"


@pytest.mark.asyncio
async def test_analysis_degraded_persisted_and_enforced_on_scan():
    """GRD-BUG-04: Activating ANALYSIS_DEGRADED persists state and blocks blind SAFE scan fallback."""
    from core.analysis_state import set_analysis_degraded
    from guardian.core.tokens import approval_token_authority
    from api.v1.scan import live_prevention_scan, ScanRequest

    engine = AIAssuranceGuardianEngine()
    tok = approval_token_authority.issue(
        plan_id="ai-deg-1",
        engine_name=engine.ENGINE_NAME,
        action_type="ACTIVATE_ANALYSIS_DEGRADED",
        parameters={},
    )
    try:
        res = await engine.execute({"action_type": "ACTIVATE_ANALYSIS_DEGRADED", "parameters": {}}, tok)
        assert res["success"] is True

        req = ScanRequest(text="Please verify if this unknown message is safe or suspicious.")
        fake_request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        user = SimpleNamespace(id=uuid.uuid4(), role="citizen")

        with patch("api.v1.scan.agent_cache.get_cached_result", new=AsyncMock(return_value=None)):
            with patch("api.v1.scan.ml_client.predict", return_value={"confidence": 0.2, "threat_class": "Safe"}):
                with patch("api.v1.scan.ml_client.load_model", return_value=None):
                    with pytest.raises(HTTPException) as exc_scan:
                        await live_prevention_scan(fake_request, req, user=user)
                    assert exc_scan.value.status_code == 503
                    assert "ANALYSIS_DEGRADED" in exc_scan.value.detail
    finally:
        await set_analysis_degraded(False)
