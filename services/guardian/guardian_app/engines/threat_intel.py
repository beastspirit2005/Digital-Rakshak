"""Engine 6 — Threat Intelligence Guardian Engine."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from guardian_app.clients.platform_client import platform_client
from guardian_app.core.engine_base import GuardianEngineBase
from guardian_app.db.models.recovery import RiskLevel


class ThreatIntelligenceGuardianEngine(GuardianEngineBase):
    ENGINE_NAME = "threat_intelligence_guardian"
    ENGINE_VERSION = "2.0.0"
    DESCRIPTION = "Supervises Neo4j Attack DNA graph availability via HTTP telemetry bridge"

    async def inspect(self) -> Dict[str, Any]:
        telemetry: Dict[str, Any] = {"subsystem": "threat_intelligence", "graph": {"status": "UNKNOWN"}, "metrics": {}, "error_message": None}
        try:
            snap = await platform_client.fetch_platform_telemetry()
            telemetry["graph"] = snap.get("neo4j", {"status": "UNKNOWN"})
        except Exception as exc:
            telemetry["error_message"] = str(exc)
        return telemetry

    async def diagnose(self, telemetry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        graph = telemetry.get("graph", {})
        if graph.get("status") == "DOWN":
            return {
                "anomaly_type": "NEO4J_GRAPH_DISCONNECTED",
                "confidence": 0.95,
                "affected_subsystems": ["neo4j", "attack_dna"],
                "suggested_severity": "P2",
                "hypothesis": "Neo4j graph database disconnected",
                "supporting_metrics": graph,
            }
        return None

    async def propose_actions(self, diagnosis: Dict[str, Any]) -> List[Dict[str, Any]]:
        if diagnosis.get("anomaly_type") == "NEO4J_GRAPH_DISCONNECTED":
            return [{
                "action_type": "RECONNECT_NEO4J",
                "risk_level": RiskLevel.LOW.value,
                "description": "Re-establish Neo4j connection via certified bridge",
                "parameters": {"target_subsystem": "neo4j"},
            }]
        return []

    async def execute(self, action: Dict[str, Any], approval_token: str) -> Dict[str, Any]:
        action_type, parameters = self._authorize_execution(action, approval_token)
        return {"success": False, "action_type": action_type, "parameters": parameters, "error": "Remote actions disabled at L0"}

    async def verify(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        snap = await self.inspect()
        passed = snap.get("graph", {}).get("status") in {"HEALTHY", "UNCONFIGURED"}
        return {"passed": passed, "reason": f"Neo4j status: {snap.get('graph', {}).get('status')}"}

    async def report_health(self) -> Dict[str, Any]:
        return {"status": "HEALTHY", "engine": self.ENGINE_NAME, "version": self.ENGINE_VERSION, "checked_at": time.time()}
