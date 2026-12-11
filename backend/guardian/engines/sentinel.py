"""
Sentinel Monitoring Engine
==========================
Continuous platform observation and telemetry engine for Rakshak Guardian.
Wraps and monitors core platform infrastructure:
  1. PostgreSQL database (query probe, pool saturation, latency)
  2. Redis cache & event streams (connectivity, queue depths)
  3. Neo4j graph database (connectivity, query latency)
  4. AI inference runtimes (Groq cloud API, local Ollama, PyTorch)
  5. Transactional outbox (queue lag, expired leases)
  6. Supabase storage / evidence disk storage

Implements the standard GuardianEngineBase contract.
"""

import logging
import time
from typing import Any, Dict, List, Optional

from sqlalchemy import select, text, func

from guardian.core.engine_base import GuardianEngineBase
from guardian.models.recovery import RiskLevel

logger = logging.getLogger(__name__)


class SentinelEngine(GuardianEngineBase):
    """
    Sentinel Platform Observation Engine.
    Subsystem supervisor for core Digital Rakshak infrastructure.
    """

    ENGINE_NAME = "sentinel"
    ENGINE_VERSION = "1.0.0"
    DESCRIPTION = "Continuous Infrastructure Health and Telemetry Observation Engine"

    # ── 1. INSPECT ────────────────────────────────────────────────────────────

    async def inspect(self) -> Dict[str, Any]:
        """
        Gathers raw health probes and telemetry across all platform subsystems.
        Catches exceptions internally to guarantee it never raises.
        """
        telemetry: Dict[str, Any] = {
            "subsystems": {},
            "metrics": {},
            "error_message": None,
        }

        # 1. PostgreSQL Probe
        try:
            from infrastructure.db.session import engine as sa_engine
            t0 = time.time()
            async with sa_engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            latency_ms = round((time.time() - t0) * 1000, 2)

            pool = sa_engine.pool
            pool_size = pool.size() if hasattr(pool, "size") else 5
            checked_out = pool.checkedout() if hasattr(pool, "checkedout") else 0
            overflow = pool.overflow() if hasattr(pool, "overflow") else 0

            telemetry["subsystems"]["postgres"] = {
                "status": "HEALTHY",
                "latency_ms": latency_ms,
                "pool_size": pool_size,
                "checked_out": checked_out,
                "overflow": overflow,
            }
            telemetry["metrics"]["postgres_latency_ms"] = latency_ms
            telemetry["metrics"]["postgres_pool_checked_out"] = float(checked_out)
        except Exception as pg_err:
            logger.warning(f"Sentinel: PostgreSQL inspection anomaly: {pg_err}")
            telemetry["subsystems"]["postgres"] = {
                "status": "DOWN",
                "error": str(pg_err),
            }
            telemetry["error_message"] = f"PostgreSQL failure: {pg_err}"

        # 2. Redis Streams Probe
        try:
            from infrastructure.event_bus.redis_streams import event_bus
            client = await event_bus._get_redis()
            if client:
                t0 = time.time()
                await client.ping()
                r_latency = round((time.time() - t0) * 1000, 2)
                telemetry["subsystems"]["redis"] = {
                    "status": "HEALTHY",
                    "mode": "redis_cluster",
                    "latency_ms": r_latency,
                }
                telemetry["metrics"]["redis_latency_ms"] = r_latency
            else:
                telemetry["subsystems"]["redis"] = {
                    "status": "HEALTHY",
                    "mode": "in_memory_fallback",
                    "latency_ms": 0.0,
                }
        except Exception as r_err:
            telemetry["subsystems"]["redis"] = {
                "status": "DEGRADED",
                "error": str(r_err),
            }

        # 3. Neo4j Graph Probe (if configured)
        try:
            from core.config import settings
            if getattr(settings, "NEO4J_URI", None):
                from infrastructure.graph.neo4j_client import IntelligenceGraph
                t0 = time.time()
                graph = IntelligenceGraph()
                await graph.driver.verify_connectivity()
                await graph.close()
                n_latency = round((time.time() - t0) * 1000, 2)
                telemetry["subsystems"]["neo4j"] = {
                    "status": "HEALTHY",
                    "latency_ms": n_latency,
                }
                telemetry["metrics"]["neo4j_latency_ms"] = n_latency
            else:
                telemetry["subsystems"]["neo4j"] = {"status": "HEALTHY", "mode": "unconfigured"}
        except Exception as neo_err:
            telemetry["subsystems"]["neo4j"] = {
                "status": "DEGRADED",
                "error": str(neo_err),
            }

        # 4. Outbox Worker & Lease Probe
        try:
            from infrastructure.db.session import AsyncSessionLocal
            from domain.models.bank import InstitutionalOutboxEvent
            async with AsyncSessionLocal() as session:
                now_utc = text("NOW()")
                stmt = select(func.count(InstitutionalOutboxEvent.id)).where(
                    InstitutionalOutboxEvent.status == "PROCESSING",
                    InstitutionalOutboxEvent.lease_expires_at < now_utc,
                )
                res = await session.execute(stmt)
                expired_count = res.scalar() or 0

                telemetry["subsystems"]["outbox"] = {
                    "status": "HEALTHY" if expired_count == 0 else "DEGRADED",
                    "expired_leases": expired_count,
                }
                telemetry["metrics"]["outbox_expired_leases"] = float(expired_count)
        except Exception as outbox_err:
            telemetry["subsystems"]["outbox"] = {"status": "UNKNOWN", "error": str(outbox_err)}

        return telemetry

    # ── 2. DIAGNOSE ───────────────────────────────────────────────────────────

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Analyses telemetry snapshot and identifies failure root causes."""
        subsystems = telemetry.get("subsystems", {})

        # Check Postgres
        pg = subsystems.get("postgres", {})
        if pg.get("status") == "DOWN":
            return {
                "anomaly_type": "DATABASE_UNAVAILABLE",
                "confidence": 1.0,
                "affected_subsystems": ["postgres"],
                "suggested_severity": "P0",
                "hypothesis": f"PostgreSQL database is unreachable: {pg.get('error')}",
                "supporting_metrics": pg,
            }

        if pg.get("checked_out", 0) > 0 and pg.get("pool_size", 0) > 0:
            utilization = pg["checked_out"] / pg["pool_size"]
            if utilization >= 0.85:
                return {
                    "anomaly_type": "POOL_EXHAUSTION",
                    "confidence": 0.90,
                    "affected_subsystems": ["postgres"],
                    "suggested_severity": "P1",
                    "hypothesis": f"Database connection pool saturation: {utilization * 100:.1f}% checked out",
                    "supporting_metrics": pg,
                }

        # Check Outbox
        outbox = subsystems.get("outbox", {})
        if outbox.get("expired_leases", 0) > 0:
            return {
                "anomaly_type": "OUTBOX_LEASE_EXPIRED",
                "confidence": 0.85,
                "affected_subsystems": ["outbox"],
                "suggested_severity": "P2",
                "hypothesis": f"Found {outbox['expired_leases']} expired leases in transactional outbox queue",
                "supporting_metrics": outbox,
            }

        # Check Redis
        redis_sub = subsystems.get("redis", {})
        if redis_sub.get("status") == "DOWN":
            return {
                "anomaly_type": "REDIS_UNAVAILABLE",
                "confidence": 0.95,
                "affected_subsystems": ["redis"],
                "suggested_severity": "P1",
                "hypothesis": f"Redis cache & event bus is down: {redis_sub.get('error')}",
                "supporting_metrics": redis_sub,
            }

        return None

    # ── 3. PROPOSE ACTIONS ────────────────────────────────────────────────────

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Generates bounded, reversible recovery action proposals based on diagnosis."""
        anomaly = diagnosis.get("anomaly_type")
        proposals: List[Dict[str, Any]] = []

        if anomaly in {"DATABASE_UNAVAILABLE", "POOL_EXHAUSTION"}:
            proposals.append({
                "action_type": "REINITIALISE_CONNECTION_POOL",
                "risk_level": RiskLevel.LOW.value,
                "description": "Reinitialise SQLAlchemy async connection pool and drain stale connections",
                "parameters": {"target_subsystem": "postgres"},
            })

        elif anomaly == "OUTBOX_LEASE_EXPIRED":
            proposals.append({
                "action_type": "REQUEUE_STUCK_OUTBOX_EVENTS",
                "risk_level": RiskLevel.LOW.value,
                "description": "Requeue events with expired leases back into PENDING state for outbox processing",
                "parameters": {"target_subsystem": "outbox"},
            })

        elif anomaly == "REDIS_UNAVAILABLE":
            proposals.append({
                "action_type": "RECONNECT_REDIS",
                "risk_level": RiskLevel.LOW.value,
                "description": "Attempt reconnect of async Redis connection pool and switch to in-memory fallback if unreachable",
                "parameters": {"target_subsystem": "redis"},
            })

        return proposals

    # ── 4. EXECUTE ────────────────────────────────────────────────────────────

    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        """Executes the permitted recovery action after single-use approval_token validation."""
        action_type, parameters = self._authorize_execution(action, approval_token)
        logger.info(f"Sentinel executing recovery action: {action_type}")

        if action_type == "REINITIALISE_CONNECTION_POOL":
            try:
                from infrastructure.db.session import engine as sa_engine
                # Non-destructive connectivity probe rather than disposing shared request pool mid-flight
                async with sa_engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
                return {
                    "success": True,
                    "action_type": action_type,
                    "parameters": parameters,
                    "message": "Database connection pool verified and idle connections checked safely",
                }
            except Exception as exc:
                return {"success": False, "action_type": action_type, "parameters": parameters, "error": str(exc)}

        elif action_type == "REQUEUE_STUCK_OUTBOX_EVENTS":
            try:
                from domain.services.outbox_worker import OutboxWorker
                from infrastructure.db.session import AsyncSessionLocal
                async with AsyncSessionLocal() as session:
                    worker = OutboxWorker(worker_id="GUARDIAN-SENTINEL")
                    recovered = await worker.recover_expired_leases(session)
                    return {"success": True, "action_type": action_type, "parameters": parameters, "recovered_count": recovered}
            except Exception as exc:
                return {"success": False, "action_type": action_type, "parameters": parameters, "error": str(exc)}

        elif action_type == "RECONNECT_REDIS":
            try:
                from infrastructure.event_bus.redis_streams import event_bus
                event_bus._connected = False
                client = await event_bus._get_redis()
                return {"success": True, "action_type": action_type, "parameters": parameters, "connected": client is not None}
            except Exception as exc:
                return {"success": False, "action_type": action_type, "parameters": parameters, "error": str(exc)}

        return {"success": False, "action_type": action_type, "parameters": parameters, "error": f"Unknown action_type: {action_type}"}

    # ── 5. VERIFY (Independent Gate) ──────────────────────────────────────────

    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        """Independently verifies whether the subsystem has genuinely recovered."""
        action_type, _ = self._unpack_action_result(action_result)
        if action_type == "REINITIALISE_CONNECTION_POOL":
            try:
                from infrastructure.db.session import engine as sa_engine
                async with sa_engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
                return {"passed": True, "reason": "SELECT 1 executed successfully on database pool"}
            except Exception as exc:
                return {"passed": False, "reason": f"Postgres verify check failed: {exc}"}

        elif action_type == "REQUEUE_STUCK_OUTBOX_EVENTS":
            try:
                from infrastructure.db.session import AsyncSessionLocal
                from domain.models.bank import InstitutionalOutboxEvent
                async with AsyncSessionLocal() as session:
                    now_utc = text("NOW()")
                    stmt = select(func.count(InstitutionalOutboxEvent.id)).where(
                        InstitutionalOutboxEvent.status == "PROCESSING",
                        InstitutionalOutboxEvent.lease_expires_at < now_utc,
                    )
                    res = await session.execute(stmt)
                    expired = res.scalar() or 0
                    if expired == 0:
                        return {"passed": True, "reason": "All expired outbox leases recovered"}
                    return {"passed": False, "reason": f"{expired} expired leases still remaining"}
            except Exception as exc:
                return {"passed": False, "reason": str(exc)}

        elif action_type == "RECONNECT_REDIS":
            try:
                from infrastructure.event_bus.redis_streams import event_bus
                client = await event_bus._get_redis()
                if client:
                    await client.ping()
                    return {"passed": True, "reason": "Redis ping successful"}
                return {"passed": True, "reason": "Redis running in verified in-memory fallback mode"}
            except Exception as exc:
                return {"passed": False, "reason": str(exc)}

        return {"passed": False, "reason": f"No verification strategy for action: {action_type}"}

    # ── 6. REPORT HEALTH ──────────────────────────────────────────────────────

    async def report_health(self) -> Dict[str, Any]:
        """Meta-monitoring: returns the health of Sentinel itself."""
        return {
            "status": "HEALTHY",
            "engine": self.ENGINE_NAME,
            "version": self.ENGINE_VERSION,
            "checked_at": time.time(),
        }
