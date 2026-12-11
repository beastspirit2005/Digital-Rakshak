"""Engine 1 — Sentinel Platform Observation Engine (HTTP Telemetry Bridge)."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

from guardian_app.clients.platform_client import platform_client
from guardian_app.core.engine_base import GuardianEngineBase
from guardian_app.db.models.recovery import RiskLevel

logger = logging.getLogger(__name__)


class SentinelEngine(GuardianEngineBase):
    ENGINE_NAME = "sentinel"
    ENGINE_VERSION = "2.0.0"
    DESCRIPTION = "Continuous Infrastructure Health and Telemetry Observation Engine (HTTP Bridge)"

    async def inspect(self) -> Dict[str, Any]:
        telemetry: Dict[str, Any] = {"subsystems": {}, "metrics": {}, "error_message": None}
        try:
            snap = await platform_client.fetch_platform_telemetry()
            pg = snap.get("postgres", {})
            rd = snap.get("redis", {})
            neo = snap.get("neo4j", {})
            outbox = snap.get("outbox", {})
            telemetry["subsystems"] = {
                "postgres": pg,
                "redis": rd,
                "neo4j": neo,
                "outbox": outbox,
            }
            if isinstance(pg.get("latency_ms"), (int, float)):
                telemetry["metrics"]["postgres_latency_ms"] = float(pg["latency_ms"])
            if isinstance(pg.get("checked_out"), (int, float)):
                telemetry["metrics"]["postgres_pool_checked_out"] = float(pg["checked_out"])
            if isinstance(rd.get("latency_ms"), (int, float)):
                telemetry["metrics"]["redis_latency_ms"] = float(rd["latency_ms"])
            if isinstance(neo.get("latency_ms"), (int, float)):
                telemetry["metrics"]["neo4j_latency_ms"] = float(neo["latency_ms"])
            if isinstance(outbox.get("expired_leases"), (int, float)):
                telemetry["metrics"]["outbox_expired_leases"] = float(outbox["expired_leases"])
        except Exception as exc:
            telemetry["subsystems"]["platform_bridge"] = {"status": "DOWN", "error": str(exc)}
            telemetry["error_message"] = f"Platform telemetry bridge unreachable: {exc}"
        return telemetry

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        subsystems = telemetry.get("subsystems", {})
        bridge = subsystems.get("platform_bridge", {})
        if bridge.get("status") == "DOWN":
            return {
                "anomaly_type": "PLATFORM_BRIDGE_UNREACHABLE",
                "confidence": 0.95,
                "affected_subsystems": ["api_gateway"],
                "suggested_severity": "P1",
                "hypothesis": f"Digital Rakshak telemetry bridge unreachable: {bridge.get('error')}",
                "supporting_metrics": bridge,
            }
        pg = subsystems.get("postgres", {})
        if pg.get("status") == "DOWN":
            return {
                "anomaly_type": "DATABASE_UNAVAILABLE",
                "confidence": 1.0,
                "affected_subsystems": ["postgres"],
                "suggested_severity": "P0",
                "hypothesis": "PostgreSQL database reported DOWN by platform telemetry",
                "supporting_metrics": pg,
            }
        if pg.get("pool_size", 0) > 0 and (pg.get("checked_out", 0) / pg["pool_size"]) >= 0.85:
            return {
                "anomaly_type": "POOL_EXHAUSTION",
                "confidence": 0.90,
                "affected_subsystems": ["postgres"],
                "suggested_severity": "P1",
                "hypothesis": "Database connection pool saturation >=85%",
                "supporting_metrics": pg,
            }
        outbox = subsystems.get("outbox", {})
        if outbox.get("expired_leases", 0) > 0:
            return {
                "anomaly_type": "OUTBOX_LEASE_EXPIRED",
                "confidence": 0.85,
                "affected_subsystems": ["outbox"],
                "suggested_severity": "P2",
                "hypothesis": f"Found {outbox['expired_leases']} expired leases in transactional outbox",
                "supporting_metrics": outbox,
            }
        return None

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        anomaly = diagnosis.get("anomaly_type")
        if anomaly == "OUTBOX_LEASE_EXPIRED":
            return [{
                "action_type": "REQUEUE_STUCK_OUTBOX_EVENTS",
                "risk_level": RiskLevel.LOW.value,
                "description": "Requeue expired outbox leases via certified platform bridge",
                "parameters": {"target_subsystem": "outbox"},
            }]
        return []

    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        action_type, parameters = self._authorize_execution(action, approval_token)
        return {"success": False, "action_type": action_type, "parameters": parameters, "error": "Remote actions disabled at L0"}

    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        action_type, _ = self._unpack_action_result(action_result)
        snap = await self.inspect()
        if action_type == "REQUEUE_STUCK_OUTBOX_EVENTS":
            expired = snap.get("subsystems", {}).get("outbox", {}).get("expired_leases", -1)
            return {"passed": expired == 0, "reason": f"Expired outbox leases: {expired}"}
        return {"passed": False, "reason": f"No verification strategy for {action_type}"}

    async def report_health(self) -> Dict[str, Any]:
        return {"status": "HEALTHY", "engine": self.ENGINE_NAME, "version": self.ENGINE_VERSION, "checked_at": time.time()}
