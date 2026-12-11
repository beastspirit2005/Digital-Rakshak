"""
Unit and Integration Tests for Rakshak Guardian Core (Phase 1)
==============================================================
Validates:
  1. PolicyAuthority: L0–L3 autonomy levels, forbidden actions, cooldowns, approval gates.
  2. DependencyGraph: blast radius calculations, upstream and downstream traversal.
  3. IncidentCorrelator: severity mapping, cascade grouping, duplicate suppression.
  4. Cryptographic Hash Chaining: SHA-256 chain immutability and tamper detection.
  5. GuardianEngineBase & Lifecycle Contract: concrete implementation and coordinator registry.
"""

import hashlib
import json
import os
import sys
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from unittest.mock import patch
from guardian.config import guardian_settings
from guardian.core.policy import (
    PolicyAuthority,
    PolicyDecision,
    FORBIDDEN_ACTIONS,
    L2_ALLOWLIST,
    ALWAYS_REQUIRE_APPROVAL,
)
from guardian.core.dependency_graph import DependencyGraph
from guardian.core.incident_correlator import IncidentCorrelator, CorrelatedIncidentCandidate
from guardian.core.engine_base import GuardianEngineBase
from guardian.core.coordinator import GuardianCoordinator
from guardian.models.incident import (
    GuardianIncident,
    GuardianIncidentEvent,
    GENESIS_HASH,
    IncidentSeverity,
    IncidentStatus,
)
from guardian.schemas.events import SubsystemStatus


# ── 1. PolicyAuthority Tests ──────────────────────────────────────────────────

class TestPolicyAuthority:
    def setup_method(self):
        self.policy = PolicyAuthority()
        self._cert_patch = patch.object(guardian_settings, "GUARDIAN_CERTIFIED", True)
        self._cert_patch.start()

    def teardown_method(self):
        self._cert_patch.stop()

    def test_l0_blocks_all_actions(self):
        decision = self.policy.evaluate_proposal(
            engine_name="infrastructure_guardian",
            action_type="REINITIALISE_CONNECTION_POOL",
            risk_level="LOW",
            autonomy_level="L0",
            affected_subsystems=["postgres"],
        )
        assert decision.permitted is False
        assert "L0" in decision.reason

    def test_l1_always_requires_human_approval(self):
        decision = self.policy.evaluate_proposal(
            engine_name="infrastructure_guardian",
            action_type="REINITIALISE_CONNECTION_POOL",
            risk_level="LOW",
            autonomy_level="L1",
            affected_subsystems=["postgres"],
        )
        assert decision.permitted is False
        assert decision.requires_approval is True

    def test_l2_permits_allowlisted_low_risk_action(self):
        decision = self.policy.evaluate_proposal(
            engine_name="infrastructure_guardian",
            action_type="REINITIALISE_CONNECTION_POOL",
            risk_level="LOW",
            autonomy_level="L2",
            affected_subsystems=["postgres"],
        )
        assert decision.permitted is True
        assert decision.requires_approval is False

    def test_l2_requires_approval_for_high_risk_action(self):
        decision = self.policy.evaluate_proposal(
            engine_name="infrastructure_guardian",
            action_type="DATABASE_CONNECTION_FAILOVER",
            risk_level="HIGH",
            autonomy_level="L2",
            affected_subsystems=["postgres"],
        )
        assert decision.permitted is True
        assert decision.requires_approval is True

    def test_forbidden_actions_are_blocked_regardless_of_autonomy(self):
        for action in FORBIDDEN_ACTIONS:
            decision = self.policy.evaluate_proposal(
                engine_name="security_guardian",
                action_type=action,
                risk_level="LOW",
                autonomy_level="L3",
                affected_subsystems=["auth"],
            )
            assert decision.permitted is False
            assert decision.reason == "FORBIDDEN"
            assert "categorically forbidden" in (decision.block_reason or "")

    def test_cooldown_enforcement(self):
        # First execution should be permitted
        decision1 = self.policy.evaluate_proposal(
            engine_name="infrastructure_guardian",
            action_type="REINITIALISE_CONNECTION_POOL",
            risk_level="LOW",
            autonomy_level="L2",
            affected_subsystems=["postgres"],
        )
        assert decision1.permitted is True

        # Record execution in tracker
        self.policy.record_execution("infrastructure_guardian", "REINITIALISE_CONNECTION_POOL", "postgres")

        # Immediate second attempt must be blocked by cooldown
        decision2 = self.policy.evaluate_proposal(
            engine_name="infrastructure_guardian",
            action_type="REINITIALISE_CONNECTION_POOL",
            risk_level="LOW",
            autonomy_level="L2",
            affected_subsystems=["postgres"],
        )
        assert decision2.permitted is False
        assert "Cooldown active" in decision2.reason


# ── 2. DependencyGraph Tests ──────────────────────────────────────────────────

class TestDependencyGraph:
    def setup_method(self):
        self.graph = DependencyGraph()

    def test_postgres_downstream_impact(self):
        downstream = self.graph.get_downstream_impact("postgres")
        assert "outbox" in downstream
        assert "auth" in downstream
        assert "bank_gateway" in downstream
        assert "evidence_vault" in downstream
        assert "police_workbench" in downstream

    def test_bank_gateway_upstream_dependencies(self):
        upstream = self.graph.get_upstream_dependencies("bank_gateway")
        assert "postgres" in upstream
        assert "redis" in upstream
        assert "outbox" in upstream

    def test_blast_radius_calculation(self):
        pg_radius = self.graph.calculate_blast_radius("postgres")
        assert pg_radius >= 5

        email_radius = self.graph.calculate_blast_radius("email_smtp")
        assert email_radius == 0

    def test_criticality(self):
        assert self.graph.is_critical("postgres") is True
        assert self.graph.is_critical("redis") is True
        assert self.graph.is_critical("email_smtp") is False


# ── 3. IncidentCorrelator Tests ───────────────────────────────────────────────

class TestIncidentCorrelator:
    def setup_method(self):
        self.correlator = IncidentCorrelator()

    def test_calculate_severity_tier0(self):
        sev_down = self.correlator.calculate_severity("postgres", "DOWN")
        assert sev_down == IncidentSeverity.P0.value

        sev_deg = self.correlator.calculate_severity("postgres", "DEGRADED")
        assert sev_deg == IncidentSeverity.P1.value

    def test_calculate_severity_tier1(self):
        sev_down = self.correlator.calculate_severity("outbox", "DOWN")
        assert sev_down == IncidentSeverity.P1.value

        sev_deg = self.correlator.calculate_severity("outbox", "DEGRADED")
        assert sev_deg == IncidentSeverity.P2.value

    def test_cascade_suppression(self):
        signals = [
            SubsystemStatus(subsystem="postgres", status="DOWN", error_message="Connection refused"),
            SubsystemStatus(subsystem="outbox", status="DOWN", error_message="DB connection error"),
        ]
        candidates = self.correlator.correlate(signals, active_incidents=[])
        # Only one candidate should be created (for root cause postgres), grouping outbox
        assert len(candidates) == 1
        assert "postgres" in candidates[0].affected_subsystems
        assert "outbox" in candidates[0].affected_subsystems
        assert candidates[0].severity == "P0"

    def test_deduplication_against_active_incident(self):
        fake_incident = GuardianIncident(
            title="Postgres Failure",
            severity="P0",
            status=IncidentStatus.DETECTED.value,
            affected_subsystems=["postgres"],
        )
        fake_incident.id = "00000000-0000-0000-0000-000000000001"

        signals = [
            SubsystemStatus(subsystem="postgres", status="DOWN", error_message="Timeout"),
        ]
        candidates = self.correlator.correlate(signals, active_incidents=[fake_incident])
        assert len(candidates) == 1
        assert candidates[0].existing_incident_id == "00000000-0000-0000-0000-000000000001"


# ── 4. Cryptographic Hash Chain Tests ─────────────────────────────────────────

class TestIncidentHashChain:
    def test_hash_chain_computation(self):
        # Genesis event
        now1 = "2026-11-23T00:00:00Z"
        payload1 = {"signal": "db_timeout"}
        hash1 = GuardianIncidentEvent.compute_hash(
            previous_hash=GENESIS_HASH,
            event_type="SIGNAL",
            engine_name="Sentinel",
            actor="Sentinel",
            timestamp_iso=now1,
            payload=payload1,
        )
        assert len(hash1) == 64
        assert hash1 != GENESIS_HASH

        # Second event linked to hash1
        now2 = "2026-11-23T00:00:10Z"
        payload2 = {"diagnosis": "POOL_EXHAUSTION"}
        hash2 = GuardianIncidentEvent.compute_hash(
            previous_hash=hash1,
            event_type="DIAGNOSIS",
            engine_name="Sentinel",
            actor="Sentinel",
            timestamp_iso=now2,
            payload=payload2,
        )
        assert len(hash2) == 64
        assert hash2 != hash1

    def test_tamper_detection_in_hash_chain(self):
        now = "2026-11-23T00:00:00Z"
        legit_payload = {"status": "recovering"}
        legit_hash = GuardianIncidentEvent.compute_hash(
            previous_hash=GENESIS_HASH,
            event_type="ACTION",
            engine_name="Sentinel",
            actor="Sentinel",
            timestamp_iso=now,
            payload=legit_payload,
        )

        # Altering payload alters resulting hash
        tampered_payload = {"status": "tampered_value"}
        tampered_hash = GuardianIncidentEvent.compute_hash(
            previous_hash=GENESIS_HASH,
            event_type="ACTION",
            engine_name="Sentinel",
            actor="Sentinel",
            timestamp_iso=now,
            payload=tampered_payload,
        )
        assert legit_hash != tampered_hash


# ── 5. Concrete Guardian Engine Contract Tests ────────────────────────────────

class MockSentinelEngine(GuardianEngineBase):
    ENGINE_NAME = "mock_sentinel"
    ENGINE_VERSION = "1.0.0"
    DESCRIPTION = "Mock Sentinel for unit tests"

    async def inspect(self) -> Dict[str, Any]:
        return {"subsystem": "test_db", "status": "HEALTHY", "metrics": {"latency_ms": 12.0}}

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return None

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        return []

    async def execute(self, action_type: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        return {"success": True}

    async def verify(self, action_type: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        return {"passed": True}

    async def report_health(self) -> Dict[str, Any]:
        return {"status": "HEALTHY", "latency_ms": 1.2}


class TestGuardianEngineContract:
    def test_engine_registration(self):
        coordinator = GuardianCoordinator()
        engine = MockSentinelEngine()

        coordinator.register_engine(engine)
        assert coordinator.get_engine("mock_sentinel") is engine
        assert len(coordinator.list_engines()) == 1

        coordinator.deregister_engine("mock_sentinel")
        assert coordinator.get_engine("mock_sentinel") is None
        assert len(coordinator.list_engines()) == 0

    def test_invalid_engine_registration_rejected(self):
        coordinator = GuardianCoordinator()
        with pytest.raises(TypeError):
            coordinator.register_engine("NotAnEngine")  # type: ignore
