"""Standalone Guardian Background Daemon (`python -m guardian_app.daemon`)."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from guardian_app.config import guardian_settings
from guardian_app.core.coordinator import GuardianCoordinator, get_guardian_coordinator
from guardian_app.db.session import AsyncSessionLocal

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("guardian_app.daemon")


class GuardianDaemon:
    def __init__(self, coordinator: Optional[GuardianCoordinator] = None) -> None:
        self.coordinator = coordinator or get_guardian_coordinator()
        self._is_running = False

    async def run_single_cycle(self) -> None:
        async with AsyncSessionLocal() as session:
            snapshot = await self.coordinator.run_observation_cycle(session)
            logger.info(
                "Observation cycle finished: overall=%s active_incidents=%d",
                snapshot.overall_status,
                snapshot.active_incident_count,
            )

    async def start(self, interval_seconds: Optional[int] = None) -> None:
        interval = interval_seconds or guardian_settings.GUARDIAN_OBSERVATION_INTERVAL_SECONDS
        self._is_running = True
        logger.info("Starting standalone Rakshak Guardian daemon (interval=%ss, certified=%s)", interval, guardian_settings.GUARDIAN_CERTIFIED)
        while self._is_running:
            try:
                await self.run_single_cycle()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("Observation cycle error: %s", exc, exc_info=True)
            await asyncio.sleep(interval)


if __name__ == "__main__":
    asyncio.run(GuardianDaemon().start())
