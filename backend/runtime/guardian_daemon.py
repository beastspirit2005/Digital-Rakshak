"""
Guardian Supervisory Daemon
===========================
Continuous background worker executing the Guardian resilience cycle
(OBSERVE → UNDERSTAND → COORDINATE → ACT → VERIFY → IMPROVE)
at regular intervals in non-serverless container / long-running environments.

Safely shuts down on SIGINT/SIGTERM or asyncio cancellation.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Optional

from infrastructure.db.session import AsyncSessionLocal
from guardian.config import guardian_settings
from guardian.core.coordinator import GuardianCoordinator, get_guardian_coordinator

logger = logging.getLogger("runtime.guardian_daemon")


class GuardianDaemon:
    """
    Background daemon running the supervisory intelligence loop for Digital Rakshak.
    """

    def __init__(self, coordinator: Optional[GuardianCoordinator] = None) -> None:
        self.coordinator = coordinator or get_guardian_coordinator()
        self.last_run_at: Optional[datetime] = None
        self._daemon_task: Optional[asyncio.Task] = None
        self._is_running: bool = False

    async def run_single_cycle(self) -> None:
        """Runs a single resilience cycle using a fresh DB session."""
        now_utc = datetime.now(timezone.utc)
        self.last_run_at = now_utc

        try:
            async with AsyncSessionLocal() as session:
                snapshot = await self.coordinator.run_observation_cycle(session)
                logger.debug(
                    f"[Guardian Daemon] Cycle completed: overall={snapshot.overall_status}, "
                    f"active_incidents={snapshot.active_incident_count}"
                )
        except Exception as exc:
            logger.error(f"[Guardian Daemon] Observation cycle failed: {exc}", exc_info=True)

    async def start_daemon(self, interval_seconds: Optional[int] = None) -> None:
        """
        Starts the continuous observation loop.
        Initial warmup delay (15s) allows DB pools, redis, and other daemons to initialize.
        """
        if self._is_running:
            logger.info("[Guardian Daemon] Daemon is already running.")
            return

        interval = interval_seconds or guardian_settings.GUARDIAN_OBSERVATION_INTERVAL_SECONDS
        self._is_running = True
        logger.info(f"[Guardian Daemon] Starting Rakshak Guardian daemon. Observation interval: {interval}s.")

        # Warmup delay after application startup
        try:
            await asyncio.sleep(15)
        except asyncio.CancelledError:
            self._is_running = False
            return

        while self._is_running:
            try:
                await self.run_single_cycle()
            except asyncio.CancelledError:
                logger.info("[Guardian Daemon] Task cancelled. Shutting down gracefully.")
                break
            except Exception as e:
                logger.error(f"[Guardian Daemon] Unexpected loop error: {e}", exc_info=True)

            try:
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                logger.info("[Guardian Daemon] Task cancelled during sleep. Exiting.")
                break

        self._is_running = False

    def stop_daemon(self) -> None:
        """Stops the continuous observation loop."""
        self._is_running = False
        if self._daemon_task and not self._daemon_task.done():
            self._daemon_task.cancel()


guardian_daemon = GuardianDaemon()
