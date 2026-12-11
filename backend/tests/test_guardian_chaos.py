"""
Unit & Integration Tests for Rakshak Guardian Chaos Validation Lab
==================================================================
Validates:
  1. Safety controls: Chaos cannot be executed when disabled.
  2. Failure injection for all 7 platform failure modes:
     - PostgreSQL pool exhaustion
     - Redis stream timeout
     - Background worker crash
     - AI provider total blackout (Groq + Ollama)
     - Cryptographic evidence hash corruption
     - Authentication brute-force spike
     - Transactional Outbox DLQ accumulation
  3. Proper detection by responsible Guardian domain engines.
  4. Context manager auto-revert guarantees.
"""

import os
import sys
from pathlib import Path
from typing import Any, Coroutine
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from guardian.testing.chaos import ChaosHarness
from guardian.engines.sentinel import SentinelEngine
from guardian.engines.infrastructure import InfrastructureGuardianEngine
from guardian.engines.security import SecurityGuardianEngine
from guardian.engines.workflow import WorkflowGuardianEngine
from guardian.engines.ai_assurance import AIAssuranceGuardianEngine
from guardian.engines.evidence_integrity import EvidenceIntegrityGuardianEngine


def run_sync(coro: Coroutine[Any, Any, Any]) -> Any:
    """Executes a coroutine synchronously by stepping the generator."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Coroutine did not complete synchronously")


class TestChaosHarness:
    def test_chaos_disabled_by_default_rejects_injection(self):
        chaos = ChaosHarness(enabled=False)
        with pytest.raises(PermissionError, match="Chaos injection is disabled"):
            chaos.simulate_db_connection_failure()

    def test_simulate_db_connection_failure_detected_by_sentinel(self):
        chaos = ChaosHarness(enabled=True)
        sentinel = SentinelEngine()

        with chaos.inject("DB_CONNECTION_FAILURE") as sim:
            diag = run_sync(sentinel.diagnose(sim["telemetry"]))
            assert diag is not None
            assert diag["anomaly_type"] == "DATABASE_UNAVAILABLE"
            assert diag["suggested_severity"] == "P0"

            proposals = run_sync(sentinel.propose_actions(diag))
            assert any(p["action_type"] == "REINITIALISE_CONNECTION_POOL" for p in proposals)

        # Confirm auto-revert
        assert len(chaos.get_active_injections()) == 0

    def test_simulate_redis_timeout_detected_by_sentinel(self):
        chaos = ChaosHarness(enabled=True)
        sentinel = SentinelEngine()

        with chaos.inject("REDIS_TIMEOUT") as sim:
            diag = run_sync(sentinel.diagnose(sim["telemetry"]))
            assert diag is not None
            assert diag["anomaly_type"] == "REDIS_UNAVAILABLE"
            assert diag["suggested_severity"] in ("P0", "P1")

            proposals = run_sync(sentinel.propose_actions(diag))
            assert any(p["action_type"] == "RECONNECT_REDIS" for p in proposals)

    def test_simulate_worker_crash_detected_by_infrastructure_guardian(self):
        chaos = ChaosHarness(enabled=True)
        infra = InfrastructureGuardianEngine()

        with chaos.inject("WORKER_CRASH", worker_name="outbox_worker") as sim:
            diag = run_sync(infra.diagnose(sim["telemetry"]))
            assert diag is not None
            assert diag["anomaly_type"] == "OUTBOX_WORKER_HEARTBEAT_STALLED"
            assert diag["suggested_severity"] == "P2"

            proposals = run_sync(infra.propose_actions(diag))
            assert any(p["action_type"] == "RESTART_WORKER_PROCESS" for p in proposals)
            assert any(p["action_type"] == "REQUEUE_STUCK_OUTBOX_EVENTS" for p in proposals)

    def test_simulate_ai_blackout_trips_analysis_degraded(self):
        chaos = ChaosHarness(enabled=True)
        ai_engine = AIAssuranceGuardianEngine()

        with chaos.inject("AI_PROVIDER_OUTAGE") as sim:
            diag = run_sync(ai_engine.diagnose(sim["telemetry"]))
            assert diag is not None
            assert diag["anomaly_type"] == "ALL_AI_PROVIDERS_UNAVAILABLE"
            assert diag["suggested_severity"] == "P1"

            proposals = run_sync(ai_engine.propose_actions(diag))
            assert any(p["action_type"] == "ACTIVATE_ANALYSIS_DEGRADED" for p in proposals)

            # Execute activation of degraded state
            from guardian.core.tokens import approval_token_authority
            tok1 = approval_token_authority.issue(
                plan_id="chaos-plan-1",
                engine_name=ai_engine.ENGINE_NAME,
                action_type="ACTIVATE_ANALYSIS_DEGRADED",
                parameters={},
            )
            res = run_sync(ai_engine.execute({"action_type": "ACTIVATE_ANALYSIS_DEGRADED", "parameters": {}}, tok1))
            assert res["success"] is True
            assert res["analysis_degraded"] is True

            # Verify health report reflects DEGRADED state
            health = run_sync(ai_engine.report_health())
            assert health["status"] == "DEGRADED"
            assert health["analysis_degraded"] is True

            # Clean recovery
            tok2 = approval_token_authority.issue(
                plan_id="chaos-plan-2",
                engine_name=ai_engine.ENGINE_NAME,
                action_type="DEACTIVATE_ANALYSIS_DEGRADED",
                parameters={},
            )
            deact = run_sync(ai_engine.execute({"action_type": "DEACTIVATE_ANALYSIS_DEGRADED", "parameters": {}}, tok2))
            assert deact["success"] is True

    def test_simulate_evidence_hash_corruption_triggers_forensic_flag_only(self):
        chaos = ChaosHarness(enabled=True)
        evidence_engine = EvidenceIntegrityGuardianEngine()

        with chaos.inject("EVIDENCE_HASH_CORRUPTION", tampered_count=2) as sim:
            diag = run_sync(evidence_engine.diagnose(sim["telemetry"]))
            assert diag is not None
            assert diag["anomaly_type"] == "EVIDENCE_HASH_CHAIN_COMPROMISED"
            assert diag["suggested_severity"] == "P0"

            proposals = run_sync(evidence_engine.propose_actions(diag))
            assert len(proposals) == 1
            assert proposals[0]["action_type"] == "FLAG_EVIDENCE_CHAIN_FOR_REVIEW"

            # Execute forensic flag and assert non-bypass invariant
            from guardian.core.tokens import approval_token_authority
            tok = approval_token_authority.issue(
                plan_id="chaos-plan-3",
                engine_name=evidence_engine.ENGINE_NAME,
                action_type=proposals[0]["action_type"],
                parameters={},
            )
            exec_res = run_sync(evidence_engine.execute({"action_type": proposals[0]["action_type"], "parameters": {}}, tok))
            assert exec_res["success"] is True
            assert exec_res["invariants_maintained"] == "EVIDENCE_WAS_NOT_MODIFIED"

    def test_simulate_brute_force_triggers_security_guardian(self):
        chaos = ChaosHarness(enabled=True)
        sec = SecurityGuardianEngine()

        with chaos.inject("BRUTE_FORCE_ATTACK", failed_attempts=30) as sim:
            diag = run_sync(sec.diagnose(sim["telemetry"]))
            assert diag is not None
            assert diag["anomaly_type"] == "AUTHENTICATION_BRUTE_FORCE_SPIKE"
            assert diag["suggested_severity"] == "P1"

            proposals = run_sync(sec.propose_actions(diag))
            assert any(p["action_type"] == "FLAG_SESSION_FOR_REVIEW" for p in proposals)

    def test_simulate_outbox_backlog_triggers_workflow_guardian(self):
        chaos = ChaosHarness(enabled=True)
        wf = WorkflowGuardianEngine()

        with chaos.inject("OUTBOX_BACKLOG", dlq_count=20) as sim:
            diag = run_sync(wf.diagnose(sim["telemetry"]))
            assert diag is not None
            assert diag["anomaly_type"] == "OUTBOX_DLQ_ACCUMULATION"
            assert diag["suggested_severity"] == "P1"

            proposals = run_sync(wf.propose_actions(diag))
            assert any(p["action_type"] == "REQUEUE_STUCK_OUTBOX_EVENTS" for p in proposals)

    def test_revert_all_cleans_up_multiple_injections(self):
        chaos = ChaosHarness(enabled=True)
        sim1 = chaos.simulate_db_connection_failure()
        sim2 = chaos.simulate_redis_timeout()
        sim3 = chaos.simulate_brute_force_attack()

        assert len(chaos.get_active_injections()) == 3
        count = chaos.revert_all()
        assert count == 3
        assert len(chaos.get_active_injections()) == 0
