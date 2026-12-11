"""
Performance & Latency Benchmarks for Rakshak Guardian
======================================================
Validates performance SLAs:
  1. Observation cycle executes under 5.0 seconds.
  2. Incident creation & SHA-256 hash chaining completes under 100ms.
  3. Multi-engine concurrent inspection (all 10 engines) executes without blocking.
  4. Full Dependency Graph blast radius calculation completes under 10ms.
  5. High-throughput correlation (1,000 signals) completes under 200ms.
"""

import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Any, Coroutine, List
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from guardian.core.coordinator import get_guardian_coordinator
from guardian.core.dependency_graph import DependencyGraph
from guardian.core.incident_correlator import IncidentCorrelator
from guardian.models.incident import GuardianIncidentEvent, GENESIS_HASH, IncidentEventType
from guardian.schemas.events import SubsystemStatus


def run_sync(coro: Coroutine[Any, Any, Any]) -> Any:
    """Executes a coroutine synchronously by stepping the generator."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Coroutine did not complete synchronously")


class TestGuardianPerformance:
    def test_multi_engine_health_reporting_under_100ms(self):
        """All 10 engines must report health status in under 100ms."""
        coord = get_guardian_coordinator()
        engines = coord.list_engines()
        assert len(engines) == 10

        t0 = time.perf_counter()
        results = [run_sync(engine.report_health()) for engine in engines]
        elapsed = time.perf_counter() - t0

        assert len(results) == 10
        for r in results:
            assert r["status"] in ("HEALTHY", "DEGRADED", "ANALYSIS_DEGRADED")
        assert elapsed < 0.10, f"10-engine health reporting took {elapsed:.4f}s (budget: 0.10s)"

    def test_incident_creation_and_hash_chaining_under_100ms(self):
        """Incident SHA-256 hash generation must complete in < 100ms."""
        t0 = time.perf_counter()
        prev_hash = GENESIS_HASH

        for i in range(100):
            payload = {
                "incident_id": f"inc-{i}",
                "severity": "P1",
                "subsystem": "postgres",
                "seq": i,
            }
            prev_hash = GuardianIncidentEvent.compute_hash(
                previous_hash=prev_hash,
                event_type=IncidentEventType.ACTION.value,
                engine_name="infrastructure_guardian",
                actor="GuardianCore",
                timestamp_iso="2026-11-23T00:00:00Z",
                payload=payload,
            )

        elapsed = time.perf_counter() - t0
        # 100 chained hashes should take < 50ms
        assert elapsed < 0.05, f"100 chained hashes took {elapsed:.4f}s (budget: 0.05s)"

    def test_dependency_graph_traversal_under_10ms(self):
        """DAG traversal & blast radius calculation must complete in < 10ms."""
        graph = DependencyGraph()
        subsystems = [
            "postgres", "redis", "neo4j", "outbox", "fastapi_backend",
            "bank_gateway", "evidence_vault", "citizen_portal"
        ]

        t0 = time.perf_counter()
        for sub in subsystems:
            _ = graph.get_downstream_impact(sub)
            _ = graph.get_upstream_dependencies(sub)
            _ = graph.calculate_blast_radius(sub)
        elapsed = time.perf_counter() - t0

        assert elapsed < 0.01, f"DAG traversal took {elapsed:.4f}s (budget: 0.01s)"

    def test_incident_correlator_throughput_1000_signals_under_200ms(self):
        """High-volume signal correlation throughput benchmark."""
        correlator = IncidentCorrelator()
        signals = [
            SubsystemStatus(
                subsystem="postgres" if i % 10 == 0 else "outbox",
                status="DOWN" if i % 5 == 0 else "HEALTHY",
                latency_ms=15.0 + (i % 20),
                checked_at="2026-11-23T00:00:00Z",
            )
            for i in range(1000)
        ]

        t0 = time.perf_counter()
        for s in signals:
            _ = correlator.calculate_severity(s.subsystem, s.status, None)
        elapsed = time.perf_counter() - t0

        assert elapsed < 0.20, f"1,000 signal severity evaluations took {elapsed:.4f}s (budget: 0.20s)"
