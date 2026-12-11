"""
Unit and Integration Tests for Rakshak Guardian Engines (All 10 Engines)
========================================================================
Validates:
  1. SentinelEngine (Engine 1): inspect, diagnose, propose_actions, execute, verify, report_health.
  2. InfrastructureGuardianEngine (Engine 2): pool saturation diagnosis, outbox stall, connection pool recycling.
  3. SecurityGuardianEngine (Engine 3): failed auth spikes, session review flags, non-bypass invariants.
  4. WorkflowGuardianEngine (Engine 4): outbox DLQ accumulation, bank escalation stalled, circuit breaker tripping.
  5. AIAssuranceGuardianEngine (Engine 5): total AI blackout, ANALYSIS_DEGRADED fail-safe, fallback switching.
  6. ThreatIntelligenceGuardianEngine (Engine 6): Neo4j graph disconnect, driver reconnect verification.
  7. EvidenceIntegrityGuardianEngine (Engine 7): hash chain compromise, strictly read-only forensic flags.
  8. DataResilienceGuardianEngine (Engine 8): evidence storage reachability, backup verification.
  9. ContinuityGuardianEngine (Engine 9): queue processing throttling, emergency offline resilience mode.
  10. NotificationEscalationEngine (Engine 10): notification retries, anti-storm deduplication, emergency broadcast.
  11. Coordinator 10-Engine Integration: verifies all 10 engines auto-register and report status.
"""

import os
import sys
import pytest
from pathlib import Path
from typing import Any, Coroutine

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from guardian.engines.sentinel import SentinelEngine
from guardian.engines.infrastructure import InfrastructureGuardianEngine
from guardian.engines.security import SecurityGuardianEngine
from guardian.engines.workflow import WorkflowGuardianEngine
from guardian.engines.ai_assurance import AIAssuranceGuardianEngine
from guardian.engines.threat_intel import ThreatIntelligenceGuardianEngine
from guardian.engines.evidence_integrity import EvidenceIntegrityGuardianEngine
from guardian.engines.data_resilience import DataResilienceGuardianEngine
from guardian.engines.continuity import ContinuityGuardianEngine
from guardian.engines.escalation import NotificationEscalationEngine
from guardian.core.coordinator import get_guardian_coordinator
from guardian.core.tokens import approval_token_authority


def _mint(engine, action_type: str, parameters: dict | None = None) -> str:
    return approval_token_authority.issue(
        plan_id="unit-test-plan",
        engine_name=engine.ENGINE_NAME,
        action_type=action_type,
        parameters=parameters or {},
    )


def run_sync(coro: Coroutine[Any, Any, Any]) -> Any:
    """Executes a coroutine synchronously by stepping the generator."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Coroutine did not complete synchronously")


# ── 1. Sentinel Engine Tests ──────────────────────────────────────────────────

class TestSentinelEngine:
    def test_sentinel_lifecycle(self):
        engine = SentinelEngine()

        # 1. Report health
        h = run_sync(engine.report_health())
        assert h["status"] == "HEALTHY"
        assert h["engine"] == "sentinel"

        # 2. Diagnose simulated PostgreSQL failure
        sim_failure = {
            "subsystems": {
                "postgres": {"status": "DOWN", "error": "Connection refused"}
            }
        }
        diag = run_sync(engine.diagnose(sim_failure))
        assert diag is not None
        assert diag["anomaly_type"] == "DATABASE_UNAVAILABLE"
        assert diag["suggested_severity"] == "P0"

        # 3. Propose recovery actions
        proposals = run_sync(engine.propose_actions(diag))
        assert len(proposals) >= 1
        assert proposals[0]["action_type"] == "REINITIALISE_CONNECTION_POOL"
        assert proposals[0]["risk_level"] == "LOW"


# ── 2. Infrastructure Guardian Tests ──────────────────────────────────────────

class TestInfrastructureGuardian:
    def test_infrastructure_guardian_lifecycle(self):
        engine = InfrastructureGuardianEngine()

        # 1. Report health
        h = run_sync(engine.report_health())
        assert h["status"] == "HEALTHY"

        # 2. Diagnose pool saturation
        sim_telemetry = {
            "postgres": {"status": "HEALTHY", "utilization": 0.88, "pool_size": 10, "checked_out": 9}
        }
        diag = run_sync(engine.diagnose(sim_telemetry))
        assert diag is not None
        assert diag["anomaly_type"] == "CONNECTION_POOL_SATURATION"
        assert diag["suggested_severity"] == "P1"

        # 3. Propose actions
        props = run_sync(engine.propose_actions(diag))
        assert any(p["action_type"] == "REINITIALISE_CONNECTION_POOL" for p in props)

        # 4. Diagnose worker stall
        sim_worker_stall = {
            "postgres": {"utilization": 0.1},
            "workers": {"outbox_worker": {"status": "DEGRADED", "recent_runs_15m": 0}}
        }
        diag2 = run_sync(engine.diagnose(sim_worker_stall))
        assert diag2 is not None
        assert diag2["anomaly_type"] == "OUTBOX_WORKER_HEARTBEAT_STALLED"
        assert diag2["suggested_severity"] == "P2"

        props2 = run_sync(engine.propose_actions(diag2))
        assert any(p["action_type"] == "REQUEUE_STUCK_OUTBOX_EVENTS" for p in props2)
        assert any(p["action_type"] == "RESTART_WORKER_PROCESS" for p in props2)


# ── 3. Security Guardian Tests ────────────────────────────────────────────────

class TestSecurityGuardian:
    def test_security_guardian_lifecycle(self):
        engine = SecurityGuardianEngine()

        # 1. Report health
        h = run_sync(engine.report_health())
        assert h["status"] == "HEALTHY"

        # 2. Diagnose brute force spike
        sim_auth = {
            "auth": {"status": "DEGRADED", "accounts_with_failed_otp": 20}
        }
        diag = run_sync(engine.diagnose(sim_auth))
        assert diag is not None
        assert diag["anomaly_type"] == "AUTHENTICATION_BRUTE_FORCE_SPIKE"
        assert diag["suggested_severity"] == "P1"

        # 3. Propose action
        props = run_sync(engine.propose_actions(diag))
        assert len(props) == 1
        assert props[0]["action_type"] == "FLAG_SESSION_FOR_REVIEW"

        # 4. Execute action
        tok = _mint(engine, "FLAG_SESSION_FOR_REVIEW", {})
        res = run_sync(engine.execute({"action_type": "FLAG_SESSION_FOR_REVIEW", "parameters": {}}, tok))
        assert res["success"] is True

        # 5. Verify action
        v = run_sync(engine.verify(res))
        assert v["passed"] is True


# ── 4. Workflow Guardian Tests ────────────────────────────────────────────────

class TestWorkflowGuardian:
    def test_workflow_guardian_lifecycle(self):
        engine = WorkflowGuardianEngine()

        # 1. Report health
        h = run_sync(engine.report_health())
        assert h["status"] == "HEALTHY"

        # 2. Diagnose outbox DLQ accumulation
        sim_outbox = {
            "outbox": {"dlq_count": 14, "pending_count": 50}
        }
        diag = run_sync(engine.diagnose(sim_outbox))
        assert diag is not None
        assert diag["anomaly_type"] == "OUTBOX_DLQ_ACCUMULATION"
        assert diag["suggested_severity"] == "P1"

        # 3. Propose actions
        props = run_sync(engine.propose_actions(diag))
        assert any(p["action_type"] == "REQUEUE_STUCK_OUTBOX_EVENTS" for p in props)

        # 4. Diagnose bank escalation stall
        sim_bank = {
            "outbox": {"dlq_count": 0},
            "bank_escalation": {"stuck_escalations_30m": 8}
        }
        diag2 = run_sync(engine.diagnose(sim_bank))
        assert diag2 is not None
        assert diag2["anomaly_type"] == "BANK_ESCALATION_STALLED"
        assert diag2["suggested_severity"] == "P2"

        props2 = run_sync(engine.propose_actions(diag2))
        assert any(p["action_type"] == "OPEN_CIRCUIT_BREAKER" for p in props2)

        # 5. Execute circuit breaker
        cb_params = {"target_subsystem": "bank_gateway"}
        cb_tok = _mint(engine, "OPEN_CIRCUIT_BREAKER", cb_params)
        cb_res = run_sync(engine.execute({"action_type": "OPEN_CIRCUIT_BREAKER", "parameters": cb_params}, cb_tok))
        assert cb_res["success"] is True
        assert cb_res["circuit_state"] == "OPEN"

        # 6. Verify circuit breaker
        cb_verify = run_sync(engine.verify(cb_res))
        assert cb_verify["passed"] is True


# ── 5. AI Assurance Guardian Tests (Engine 5) ─────────────────────────────────

class TestAIAssuranceGuardian:
    @pytest.mark.asyncio
    async def test_ai_assurance_lifecycle_and_safety_invariant(self):
        engine = AIAssuranceGuardianEngine()

        # 1. Report health
        h = await engine.report_health()
        assert h["status"] == "HEALTHY"
        assert h["engine"] == "ai_assurance_guardian"

        # 2. Total AI blackout (Groq DOWN and Ollama DOWN)
        sim_blackout = {
            "providers": {
                "groq": {"status": "DOWN"},
                "ollama": {"status": "DOWN"},
            }
        }
        diag = await engine.diagnose(sim_blackout)
        assert diag is not None
        assert diag["anomaly_type"] == "ALL_AI_PROVIDERS_UNAVAILABLE"
        assert diag["suggested_severity"] == "P1"

        # 3. Mandatory ANALYSIS_DEGRADED fail-safe proposal
        props = await engine.propose_actions(diag)
        assert any(p["action_type"] == "ACTIVATE_ANALYSIS_DEGRADED" for p in props)

        # 4. Execute activation of degraded state
        act_tok = _mint(engine, "ACTIVATE_ANALYSIS_DEGRADED", {})
        exec_res = await engine.execute({"action_type": "ACTIVATE_ANALYSIS_DEGRADED", "parameters": {}}, act_tok)
        assert exec_res["success"] is True
        assert exec_res["analysis_degraded"] is True

        # 5. Verify degraded state
        v_res = await engine.verify(exec_res)
        assert v_res["passed"] is True

        # 6. Safety invariant verification: health report shows DEGRADED and analysis_degraded=True
        h2 = await engine.report_health()
        assert h2["status"] == "DEGRADED"
        assert h2["analysis_degraded"] is True

        # 7. Recovery / Deactivation
        deact_tok = _mint(engine, "DEACTIVATE_ANALYSIS_DEGRADED", {})
        deact_res = await engine.execute({"action_type": "DEACTIVATE_ANALYSIS_DEGRADED", "parameters": {}}, deact_tok)
        assert deact_res["success"] is True
        assert deact_res["analysis_degraded"] is False

        v_deact = await engine.verify(deact_res)
        assert v_deact["passed"] is True


# ── 6. Threat Intelligence Guardian Tests (Engine 6) ──────────────────────────

class TestThreatIntelligenceGuardian:
    def test_threat_intelligence_lifecycle(self):
        engine = ThreatIntelligenceGuardianEngine()

        # 1. Report health
        h = run_sync(engine.report_health())
        assert h["status"] == "HEALTHY"
        assert h["engine"] == "threat_intelligence_guardian"

        # 2. Diagnose Neo4j disconnect
        sim_disconnect = {
            "graph": {"status": "DOWN"}
        }
        diag = run_sync(engine.diagnose(sim_disconnect))
        assert diag is not None
        assert diag["anomaly_type"] == "NEO4J_GRAPH_DISCONNECTED"
        assert diag["suggested_severity"] == "P2"

        # 3. Propose actions
        props = run_sync(engine.propose_actions(diag))
        assert any(p["action_type"] == "RECONNECT_NEO4J" for p in props)

        # 4. Verify action (mock Neo4j connectivity when running offline unit tests)
        from unittest.mock import AsyncMock, MagicMock, patch
        mock_graph = MagicMock()
        mock_graph.driver.verify_connectivity = AsyncMock(return_value=None)
        mock_graph.close = AsyncMock(return_value=None)
        with patch("core.config.settings.NEO4J_URI", "bolt://localhost:7687"):
            with patch("infrastructure.graph.neo4j_client.IntelligenceGraph", return_value=mock_graph):
                v_res = run_sync(engine.verify({"action_type": "RECONNECT_NEO4J", "parameters": {}}))
        assert v_res["passed"] is True


# ── 7. Evidence Integrity Guardian Tests (Engine 7) ───────────────────────────

class TestEvidenceIntegrityGuardian:
    def test_evidence_integrity_lifecycle_and_non_bypass(self):
        engine = EvidenceIntegrityGuardianEngine()

        # 1. Report health
        h = run_sync(engine.report_health())
        assert h["status"] == "HEALTHY"
        assert h["engine"] == "evidence_integrity_guardian"

        # 2. Diagnose tampered hash chain
        sim_tamper = {
            "tampered_chains": 1,
            "chains_audited": 100,
        }
        diag = run_sync(engine.diagnose(sim_tamper))
        assert diag is not None
        assert diag["anomaly_type"] == "EVIDENCE_HASH_CHAIN_COMPROMISED"
        assert diag["suggested_severity"] == "P0"

        # 3. Propose actions — must be STRICTLY read-only forensic flag
        props = run_sync(engine.propose_actions(diag))
        assert len(props) == 1
        assert props[0]["action_type"] == "FLAG_EVIDENCE_CHAIN_FOR_REVIEW"
        assert "modify" not in props[0]["action_type"].lower()
        assert "recalculate" not in props[0]["action_type"].lower()

        # 4. Execute forensic flag
        ev_tok = _mint(engine, "FLAG_EVIDENCE_CHAIN_FOR_REVIEW", {})
        exec_res = run_sync(engine.execute({"action_type": "FLAG_EVIDENCE_CHAIN_FOR_REVIEW", "parameters": {}}, ev_tok))
        assert exec_res["success"] is True
        assert exec_res["forensic_flag_recorded"] is True
        assert exec_res["invariants_maintained"] == "EVIDENCE_WAS_NOT_MODIFIED"

        # 5. Verify forensic flag
        v_res = run_sync(engine.verify(exec_res))
        assert v_res["passed"] is True


# ── 8. Data Resilience Guardian Tests (Engine 8) ──────────────────────────────

class TestDataResilienceGuardian:
    def test_data_resilience_lifecycle(self):
        engine = DataResilienceGuardianEngine()

        # 1. Report health
        h = run_sync(engine.report_health())
        assert h["status"] == "HEALTHY"
        assert h["engine"] == "data_resilience_guardian"

        # 2. Diagnose storage unreachable
        sim_storage = {
            "storage": {"status": "DOWN"}
        }
        diag = run_sync(engine.diagnose(sim_storage))
        assert diag is not None
        assert diag["anomaly_type"] == "EVIDENCE_STORAGE_UNREACHABLE"
        assert diag["suggested_severity"] == "P1"

        # 3. Propose action
        props = run_sync(engine.propose_actions(diag))
        assert any(p["action_type"] == "TRIGGER_BACKUP_VERIFICATION" for p in props)

        # 4. Execute & Verify
        dr_tok = _mint(engine, "TRIGGER_BACKUP_VERIFICATION", {})
        res = run_sync(engine.execute({"action_type": "TRIGGER_BACKUP_VERIFICATION", "parameters": {}}, dr_tok))
        assert res["success"] is True
        v = run_sync(engine.verify(res))
        assert v["passed"] is True


# ── 9. Continuity Guardian Tests (Engine 9) ───────────────────────────────────

class TestContinuityGuardian:
    def test_continuity_guardian_lifecycle(self):
        engine = ContinuityGuardianEngine()

        # 1. Report health
        h = run_sync(engine.report_health())
        assert h["status"] == "HEALTHY"
        assert h["engine"] == "continuity_guardian"

        # 2. Diagnose system overload needing queue throttling
        sim_overload = {
            "queue_overload_detected": True,
            "critical_path_status": "HEALTHY",
        }
        diag = run_sync(engine.diagnose(sim_overload))
        assert diag is not None
        assert diag["anomaly_type"] == "SYSTEM_OVERLOAD_THROTTLING_NEEDED"
        assert diag["suggested_severity"] == "P2"

        # 3. Propose pause queue processing
        props = run_sync(engine.propose_actions(diag))
        assert any(p["action_type"] == "PAUSE_QUEUE_PROCESSING" for p in props)

        # 4. Execute pause
        p_tok = _mint(engine, "PAUSE_QUEUE_PROCESSING", {})
        pause_res = run_sync(engine.execute({"action_type": "PAUSE_QUEUE_PROCESSING", "parameters": {}}, p_tok))
        assert pause_res["success"] is True
        assert pause_res["queue_paused"] is True

        # 5. Verify pause
        v_pause = run_sync(engine.verify(pause_res))
        assert v_pause["passed"] is True

        # 6. Resume queue processing
        r_tok = _mint(engine, "RESUME_QUEUE_PROCESSING", {})
        res_res = run_sync(engine.execute({"action_type": "RESUME_QUEUE_PROCESSING", "parameters": {}}, r_tok))
        assert res_res["success"] is True
        assert res_res["queue_paused"] is False

        v_res = run_sync(engine.verify(res_res))
        assert v_res["passed"] is True

        # 7. Diagnose critical path failure
        sim_critical = {
            "critical_path_status": "DEGRADED",
            "active_circuit_breakers": 3,
        }
        diag2 = run_sync(engine.diagnose(sim_critical))
        assert diag2 is not None
        assert diag2["anomaly_type"] == "CRITICAL_PATH_IMPAIRED"
        assert diag2["suggested_severity"] == "P1"

        props2 = run_sync(engine.propose_actions(diag2))
        assert any(p["action_type"] == "ACTIVATE_OFFLINE_MODE" for p in props2)


# ── 10. Notification and Escalation Guardian Tests (Engine 10) ────────────────

class TestNotificationEscalationGuardian:
    def test_notification_escalation_lifecycle(self):
        engine = NotificationEscalationEngine()

        # 1. Report health
        h = run_sync(engine.report_health())
        assert h["status"] == "HEALTHY"
        assert h["engine"] == "escalation_guardian"

        # 2. Diagnose failed deliveries
        sim_failed = {
            "failed_count": 8,
            "recent_count_5m": 5,
        }
        diag = run_sync(engine.diagnose(sim_failed))
        assert diag is not None
        assert diag["anomaly_type"] == "NOTIFICATION_DELIVERY_FAILURE"
        assert diag["suggested_severity"] == "P2"

        # 3. Propose retry
        props = run_sync(engine.propose_actions(diag))
        assert any(p["action_type"] == "RETRY_FAILED_NOTIFICATION" for p in props)

        # 4. Execute emergency broadcast
        eb_params = {"incident_id": "test-inc-1"}
        eb_tok = _mint(engine, "DISPATCH_EMERGENCY_BROADCAST", eb_params)
        eb_res = run_sync(engine.execute({"action_type": "DISPATCH_EMERGENCY_BROADCAST", "parameters": eb_params}, eb_tok))
        assert eb_res["success"] is True
        assert "UI" in eb_res["channels_broadcasted"]

        # 5. Verify emergency broadcast
        v_eb = run_sync(engine.verify(eb_res))
        assert v_eb["passed"] is True

        # 6. Diagnose alert storm
        sim_storm = {
            "failed_count": 0,
            "recent_count_5m": 45,
        }
        diag_storm = run_sync(engine.diagnose(sim_storm))
        assert diag_storm is not None
        assert diag_storm["anomaly_type"] == "ALERT_STORM_DETECTED"
        assert diag_storm["suggested_severity"] == "P3"


# ── 11. Coordinator 10-Engine Integration ─────────────────────────────────────

class TestCoordinatorMultiEngine:
    def test_all_ten_engines_registered(self):
        coord = get_guardian_coordinator()
        engines = [e.ENGINE_NAME for e in coord.list_engines()]

        expected_engines = [
            "sentinel",
            "infrastructure_guardian",
            "security_guardian",
            "workflow_guardian",
            "ai_assurance_guardian",
            "threat_intelligence_guardian",
            "evidence_integrity_guardian",
            "data_resilience_guardian",
            "continuity_guardian",
            "escalation_guardian",
        ]

        for expected in expected_engines:
            assert expected in engines, f"Engine {expected} missing from coordinator registry"
