"""
Platform Telemetry & Bridge Client
===================================
HTTP-only boundary between standalone Guardian and Digital Rakshak.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx

from guardian_app.clients.auth import sign_service_request
from guardian_app.config import guardian_settings

logger = logging.getLogger(__name__)


class PlatformTelemetryClient:
    """Async signed HTTP client fetching minimal telemetry from Digital Rakshak."""

    def __init__(self, base_url: Optional[str] = None, timeout: float = 5.0) -> None:
        self.base_url = (base_url or guardian_settings.PLATFORM_BASE_URL).rstrip("/")
        self.timeout = timeout

    async def fetch_platform_telemetry(self) -> Dict[str, Any]:
        """
        Calls `GET {PLATFORM_BASE_URL}/internal/guardian/telemetry/platform`
        with HMAC-SHA256 + timestamp + nonce signature.
        """
        full_url = f"{self.base_url}/internal/guardian/telemetry/platform"
        parsed_path = urlparse(full_url).path
        headers = sign_service_request(method="GET", path=parsed_path, body_bytes=b"")

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(full_url, headers=headers)
            resp.raise_for_status()
            return resp.json()

    async def fetch_swarm_telemetry(self) -> Dict[str, Any]:
        """
        Calls `GET {PLATFORM_BASE_URL}/internal/guardian/telemetry/swarms`
        with HMAC-SHA256 + timestamp + nonce signature.
        """
        full_url = f"{self.base_url}/internal/guardian/telemetry/swarms"
        parsed_path = urlparse(full_url).path
        headers = sign_service_request(method="GET", path=parsed_path, body_bytes=b"")

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(full_url, headers=headers)
            resp.raise_for_status()
            return resp.json()

    async def fetch_evolution_telemetry(self) -> Dict[str, Any]:
        """
        Calls `GET {PLATFORM_BASE_URL}/internal/guardian/telemetry/evolution`
        with HMAC-SHA256 + timestamp + nonce signature.
        """
        full_url = f"{self.base_url}/internal/guardian/telemetry/evolution"
        parsed_path = urlparse(full_url).path
        headers = sign_service_request(method="GET", path=parsed_path, body_bytes=b"")

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(full_url, headers=headers)
            resp.raise_for_status()
            return resp.json()

    async def invoke_bridge_action(
        self, action_type: str, plan_id: str, parameters: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Invokes `/internal/guardian/actions/{action_type}`.
        Note: Digital Rakshak rejects this with 403 ACTION_ENDPOINT_DISABLED_AT_L0 while uncertified.
        """
        import json

        full_url = f"{self.base_url}/internal/guardian/actions/{action_type}"
        parsed_path = urlparse(full_url).path
        body_bytes = json.dumps(
            {"plan_id": plan_id, "parameters": parameters or {}},
            separators=(",", ":"),
        ).encode("utf-8")
        headers = sign_service_request(method="POST", path=parsed_path, body_bytes=body_bytes)
        headers["Content-Type"] = "application/json"

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(full_url, content=body_bytes, headers=headers)
            resp.raise_for_status()
            return resp.json()


platform_client = PlatformTelemetryClient()
