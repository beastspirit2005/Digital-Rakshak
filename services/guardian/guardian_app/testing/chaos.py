"""Controlled Failure Injection Chaos Harness (non-production only)."""

from __future__ import annotations

import os
import time
import uuid
from typing import Any, Dict, Optional

from guardian_app.config import guardian_settings


class ChaosHarness:
    def __init__(self, enabled: Optional[bool] = None) -> None:
        is_prod = os.getenv("VERCEL") == "1" or guardian_settings.ENVIRONMENT.lower() == "production"
        self._enabled = False if is_prod else (enabled if enabled is not None else guardian_settings.GUARDIAN_CHAOS_ENABLED)
        self._active_injections: Dict[str, Dict[str, Any]] = {}

    def _ensure_enabled(self) -> None:
        if os.getenv("VERCEL") == "1" or guardian_settings.ENVIRONMENT.lower() == "production":
            raise PermissionError("Chaos injection is strictly forbidden in production environments.")
        if not self._enabled:
            raise PermissionError("Chaos injection is disabled.")

    def simulate_db_connection_failure(self, subsystem: str = "postgres") -> Dict[str, Any]:
        self._ensure_enabled()
        sim_id = str(uuid.uuid4())
        data = {
            "id": sim_id,
            "type": "DB_CONNECTION_FAILURE",
            "subsystem": subsystem,
            "telemetry": {"subsystems": {subsystem: {"status": "DOWN", "error": "Simulated DB outage"}}},
            "created_at": time.time(),
        }
        self._active_injections[sim_id] = data
        return data
