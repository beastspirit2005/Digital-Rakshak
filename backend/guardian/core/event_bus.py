"""
Guardian Event Bus
==================
Redis Streams publisher and local event dispatcher for Rakshak Guardian.
Publishes typed `GuardianEventEnvelope` events to stream `dr:guardian:events`.

Gracefully falls back to an in-memory ring-buffer when Redis is unavailable,
ensuring that Guardian Core remains operational even in serverless or local
development environments where Redis is not provisioned.
"""

import collections
import json
import logging
import time
from typing import Any, Callable, Coroutine, Dict, List, Optional

from guardian.schemas.events import GuardianEventEnvelope

logger = logging.getLogger(__name__)

GUARDIAN_STREAM_NAME = "dr:guardian:events"
GUARDIAN_CONSUMER_GROUP = "guardian_subscribers"


class GuardianEventBus:
    """
    Dedicated Event Bus for Rakshak Guardian.
    Publishes all system envelopes and dispatches to registered local listeners.
    """

    def __init__(self, in_memory_maxlen: int = 1000) -> None:
        self._redis: Optional[Any] = None
        self._connected: bool = False
        self._last_connect_attempt: float = 0.0
        self._connect_cooldown: float = 30.0
        self._logger = logging.getLogger("guardian.core.event_bus")
        self._memory_buffer: collections.deque = collections.deque(maxlen=in_memory_maxlen)
        self._subscribers: List[Callable[[GuardianEventEnvelope], Coroutine[Any, Any, None]]] = []

    async def _get_redis(self) -> Optional[Any]:
        """Lazy-initializes async Redis client from backend settings."""
        if self._connected and self._redis:
            return self._redis

        now = time.monotonic()
        if now - self._last_connect_attempt < self._connect_cooldown:
            return None

        self._last_connect_attempt = now
        try:
            from core.config import settings
            import redis.asyncio as aioredis

            redis_url = getattr(settings, "REDIS_URL", None)
            if not redis_url:
                self._connected = False
                return None

            self._redis = aioredis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0
            )
            await self._redis.ping()
            self._connected = True
            self._logger.info("GuardianEventBus: Connected to Redis Streams.")
            return self._redis
        except Exception as exc:
            self._connected = False
            self._redis = None
            self._logger.debug(f"GuardianEventBus: Redis unavailable ({exc}). Using in-memory bus.")
            return None

    def subscribe(self, callback: Callable[[GuardianEventEnvelope], Coroutine[Any, Any, None]]) -> None:
        """Register a local async subscriber for all emitted events."""
        self._subscribers.append(callback)

    async def publish(self, event: GuardianEventEnvelope) -> bool:
        """
        Publishes a GuardianEventEnvelope to Redis Streams and local subscribers.
        Always retains the event in the in-memory ring-buffer.
        """
        # 1. Retain in local memory buffer
        self._memory_buffer.append(event)

        # 2. Dispatch to local subscribers concurrently
        for callback in self._subscribers:
            try:
                await callback(event)
            except Exception as sub_err:
                self._logger.warning(f"Subscriber error on event {event.event_id}: {sub_err}")

        # 3. Publish to Redis Streams if connected
        redis_client = await self._get_redis()
        if redis_client:
            try:
                event_data = {
                    "event_id": event.event_id,
                    "correlation_id": event.correlation_id,
                    "incident_id": event.incident_id or "",
                    "engine_name": event.engine_name,
                    "event_type": event.event_type,
                    "severity": event.severity,
                    "autonomy_level": event.autonomy_level,
                    "timestamp": event.timestamp,
                    "payload": json.dumps(event.payload),
                }
                await redis_client.xadd(
                    GUARDIAN_STREAM_NAME,
                    event_data,
                    maxlen=50000,
                    approximate=True
                )
                return True
            except Exception as exc:
                self._connected = False
                self._logger.warning(f"Failed to publish to Redis stream: {exc}")
                return False

        return True

    def get_recent_events(self, limit: int = 50) -> List[GuardianEventEnvelope]:
        """Returns the most recent events from the in-memory buffer."""
        items = list(self._memory_buffer)
        return items[-limit:]
