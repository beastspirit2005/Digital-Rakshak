"""
Rakshak Guardian Chaos & Failure Injection Harness
==================================================
Simulates controlled, deterministic platform failures to validate Guardian's:
  - Telemetry anomaly detection (Sentinel & Domain Guardians)
  - Root-cause correlation and cascade grouping (Incident Correlator)
  - Policy enforcement and autonomy gates (Policy Authority)
  - Recovery action execution and verification (Guardian Core)

Safety Controls:
  - Hard-locked by default: Requires GUARDIAN_CHAOS_ENABLED=true or enabled=True flag.
  - Automatically reversible: Context manager pattern restores baseline state on exit.
  - Non-destructive: Injects synthetic telemetry and bounded simulated errors;
    never permanently corrupts database records or deletes evidence files.
"""

import contextlib
import logging
import os
import time
import uuid
from typing import Any, Dict, Generator, List, Optional

from guardian.config import guardian_settings

logger = logging.getLogger(__name__)


class ChaosHarness:
    """
    Controlled failure injection engine for the Guardian Validation Lab.
    """

    def __init__(self, enabled: Optional[bool] = None) -> None:
        is_prod = os.getenv("VERCEL") == "1" or os.getenv("ENVIRONMENT", "").lower() == "production"
        if is_prod:
            self._enabled = False
        elif enabled is not None:
            self._enabled = enabled
        else:
            self._enabled = guardian_settings.GUARDIAN_CHAOS_ENABLED
        self._active_injections: Dict[str, Dict[str, Any]] = {}

    def _ensure_enabled(self) -> None:
        is_prod = os.getenv("VERCEL") == "1" or os.getenv("ENVIRONMENT", "").lower() == "production"
        if is_prod:
            raise PermissionError("Chaos injection is strictly forbidden in production environments.")
        if not self._enabled:
            raise PermissionError(
                "Chaos injection is disabled. "
                "Enable it explicitly with enabled=True or set GUARDIAN_CHAOS_ENABLED=true in non-prod."
            )

    # ── 1. PostgreSQL Connection Pool Failure ──────────────────────────────────

    def simulate_db_connection_failure(self, subsystem: str = "postgres") -> Dict[str, Any]:
        """Simulates complete database pool exhaustion or network partition."""
        self._ensure_enabled()
        sim_id = str(uuid.uuid4())
        data = {
            "id": sim_id,
            "type": "DB_CONNECTION_FAILURE",
            "subsystem": subsystem,
            "telemetry": {
                "subsystems": {
                    subsystem: {
                        "status": "DOWN",
                        "error": "OperationalError: connection pool exhausted (active=20/20, waiters=15)",
                        "latency_ms": 5000.0,
                    }
                }
            },
            "created_at": time.time(),
        }
        self._active_injections[sim_id] = data
        logger.warning(f"[CHAOS] Injected DB connection failure: {sim_id}")
        return data

    # ── 2. Redis Latency & Timeout ────────────────────────────────────────────

    def simulate_redis_timeout(self, subsystem: str = "redis") -> Dict[str, Any]:
        """Simulates Redis stream consumer group disconnection or high latency."""
        self._ensure_enabled()
        sim_id = str(uuid.uuid4())
        data = {
            "id": sim_id,
            "type": "REDIS_TIMEOUT",
            "subsystem": subsystem,
            "telemetry": {
                "subsystems": {
                    subsystem: {
                        "status": "DOWN",
                        "error": "TimeoutError: Redis stream command timed out after 30000ms",
                        "latency_ms": 30000.0,
                    }
                }
            },
            "created_at": time.time(),
        }
        self._active_injections[sim_id] = data
        logger.warning(f"[CHAOS] Injected Redis timeout: {sim_id}")
        return data

    # ── 3. Background Worker Crash ────────────────────────────────────────────

    def simulate_worker_crash(self, worker_name: str = "outbox_worker") -> Dict[str, Any]:
        """Simulates background worker crash and absence of recent heartbeats."""
        self._ensure_enabled()
        sim_id = str(uuid.uuid4())
        data = {
            "id": sim_id,
            "type": "WORKER_CRASH",
            "worker_name": worker_name,
            "telemetry": {
                "postgres": {"utilization": 0.15},
                "workers": {
                    worker_name: {
                        "status": "DEGRADED",
                        "recent_runs_15m": 0,
                        "last_heartbeat_seconds_ago": 600,
                    }
                },
            },
            "created_at": time.time(),
        }
        self._active_injections[sim_id] = data
        logger.warning(f"[CHAOS] Injected worker crash ({worker_name}): {sim_id}")
        return data

    # ── 4. AI Provider Outage (Groq & Local Models) ───────────────────────────

    def simulate_ai_provider_outage(self) -> Dict[str, Any]:
        """
        Simulates total AI blackout (cloud endpoints + local Ollama unreachable).
        Must force Guardian into the ANALYSIS_DEGRADED fail-safe state.
        """
        self._ensure_enabled()
        sim_id = str(uuid.uuid4())
        data = {
            "id": sim_id,
            "type": "AI_PROVIDER_OUTAGE",
            "subsystem": "ai_inference",
            "telemetry": {
                "providers": {
                    "groq": {"status": "DOWN", "error": "503 Service Unavailable: RateLimitExceeded"},
                    "ollama": {"status": "DOWN", "error": "Connection refused on port 11434"},
                }
            },
            "created_at": time.time(),
        }
        self._active_injections[sim_id] = data
        logger.warning(f"[CHAOS] Injected AI blackout: {sim_id}")
        return data

    # ── 5. Evidence Hash Chain Corruption Simulation ──────────────────────────

    def simulate_evidence_hash_corruption(self, tampered_count: int = 1) -> Dict[str, Any]:
        """
        Simulates cryptographic verification failure on an evidence hash chain.
        Validates read-only forensic flagging invariant.
        """
        self._ensure_enabled()
        sim_id = str(uuid.uuid4())
        data = {
            "id": sim_id,
            "type": "EVIDENCE_HASH_CORRUPTION",
            "subsystem": "evidence_vault",
            "telemetry": {
                "subsystem": "evidence_vault",
                "chains_audited": 100,
                "tampered_chains": tampered_count,
            },
            "created_at": time.time(),
        }
        self._active_injections[sim_id] = data
        logger.warning(f"[CHAOS] Injected evidence hash corruption: {sim_id}")
        return data

    # ── 6. Authentication Brute-Force Attack ──────────────────────────────────

    def simulate_brute_force_attack(self, failed_attempts: int = 25) -> Dict[str, Any]:
        """Simulates distributed failed OTP/login spike targeting authentication."""
        self._ensure_enabled()
        sim_id = str(uuid.uuid4())
        data = {
            "id": sim_id,
            "type": "BRUTE_FORCE_ATTACK",
            "subsystem": "auth",
            "telemetry": {
                "auth": {
                    "status": "DEGRADED",
                    "accounts_with_failed_otp": failed_attempts,
                    "target_subsystem": "auth",
                }
            },
            "created_at": time.time(),
        }
        self._active_injections[sim_id] = data
        logger.warning(f"[CHAOS] Injected brute-force attack simulation: {sim_id}")
        return data

    # ── 7. Outbox Dead-Letter Accumulation ─────────────────────────────────────

    def simulate_outbox_backlog(self, dlq_count: int = 15) -> Dict[str, Any]:
        """Simulates dead-letter queue spike in transactional outbox pipeline."""
        self._ensure_enabled()
        sim_id = str(uuid.uuid4())
        data = {
            "id": sim_id,
            "type": "OUTBOX_BACKLOG",
            "subsystem": "outbox",
            "telemetry": {
                "outbox": {
                    "status": "DEGRADED",
                    "dlq_count": dlq_count,
                    "pending_count": dlq_count * 4,
                }
            },
            "created_at": time.time(),
        }
        self._active_injections[sim_id] = data
        logger.warning(f"[CHAOS] Injected outbox backlog simulation: {sim_id}")
        return data

    # ── Reversion & Lifecycle Controls ────────────────────────────────────────

    def revert(self, simulation_id: str) -> bool:
        """Removes a simulated failure injection."""
        if simulation_id in self._active_injections:
            removed = self._active_injections.pop(simulation_id)
            logger.info(f"[CHAOS] Reverted simulation: {removed['type']} ({simulation_id})")
            return True
        return False

    def revert_all(self) -> int:
        """Removes all active failure simulations, returning system to baseline."""
        count = len(self._active_injections)
        self._active_injections.clear()
        logger.info(f"[CHAOS] Reverted all ({count}) active simulations.")
        return count

    def get_active_injections(self) -> List[Dict[str, Any]]:
        """Returns all currently active chaos simulations."""
        return list(self._active_injections.values())

    @contextlib.contextmanager
    def inject(self, simulation_type: str, **kwargs: Any) -> Generator[Dict[str, Any], None, None]:
        """
        Context manager that automatically reverts the injected simulation upon exit.
        Usage:
            with chaos.inject("AI_PROVIDER_OUTAGE") as sim:
                # Test Guardian response to sim['telemetry']
                ...
        """
        sim_func_map = {
            "DB_CONNECTION_FAILURE": self.simulate_db_connection_failure,
            "REDIS_TIMEOUT": self.simulate_redis_timeout,
            "WORKER_CRASH": self.simulate_worker_crash,
            "AI_PROVIDER_OUTAGE": self.simulate_ai_provider_outage,
            "EVIDENCE_HASH_CORRUPTION": self.simulate_evidence_hash_corruption,
            "BRUTE_FORCE_ATTACK": self.simulate_brute_force_attack,
            "OUTBOX_BACKLOG": self.simulate_outbox_backlog,
        }

        func = sim_func_map.get(simulation_type.upper())
        if not func:
            raise ValueError(f"Unknown simulation type: {simulation_type}. Valid: {list(sim_func_map.keys())}")

        sim = func(**kwargs)
        try:
            yield sim
        finally:
            self.revert(sim["id"])
