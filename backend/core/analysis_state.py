"""
Shared AI Safety Degraded State (`ANALYSIS_DEGRADED`)
======================================================
Persists the global ANALYSIS_DEGRADED fail-safe flag in Redis when available,
with an in-process fallback so scan/case intake endpoints never default to SAFE
when all AI providers are unreachable.
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

ANALYSIS_DEGRADED_REDIS_KEY = "dr:safety:analysis_degraded"
_local_analysis_degraded: bool = False


async def set_analysis_degraded(active: bool, reason: Optional[str] = None) -> None:
    global _local_analysis_degraded
    _local_analysis_degraded = bool(active)
    try:
        from infrastructure.event_bus.redis_streams import event_bus

        client = await event_bus._get_redis()
        if client is not None:
            if active:
                await client.set(ANALYSIS_DEGRADED_REDIS_KEY, reason or "1", ex=3600)
            else:
                await client.delete(ANALYSIS_DEGRADED_REDIS_KEY)
    except Exception as exc:
        logger.debug("Redis unavailable while setting ANALYSIS_DEGRADED: %s", exc)


async def is_analysis_degraded() -> bool:
    try:
        from infrastructure.event_bus.redis_streams import event_bus

        client = await event_bus._get_redis()
        if client is not None:
            val = await client.get(ANALYSIS_DEGRADED_REDIS_KEY)
            if val is not None:
                return True
    except Exception as exc:
        logger.debug("Redis unavailable while reading ANALYSIS_DEGRADED: %s", exc)
    return _local_analysis_degraded
