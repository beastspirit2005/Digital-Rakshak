"""
Guardian Service-to-Service HMAC-SHA256 Authentication
=======================================================
Implements fail-closed HMAC-SHA256 request signing and verification with:
  - Active key-id lookup & rotation support (`GUARDIAN_SERVICE_SECRETS`)
  - Timestamp window validation (+/- 60 seconds)
  - Fail-closed Redis nonce replay protection (rejects if Redis unavailable)
  - Constant-time signature verification (`hmac.compare_digest`)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from typing import Dict, Optional, Tuple

from fastapi import Header, HTTPException, Request, status

logger = logging.getLogger(__name__)

MAX_TIMESTAMP_SKEW_SECONDS = 60
NONCE_TTL_SECONDS = 120
MIN_NONCE_LEN = 16


def parse_service_secrets(raw_secrets: Optional[str]) -> Dict[str, str]:
    """
    Parses rotated service secrets from JSON (`{"v1": "...", "v2": "..."}`)
    or comma-separated `id:secret` pairs.
    """
    if not raw_secrets or not raw_secrets.strip():
        return {}
    raw = raw_secrets.strip()
    if raw.startswith("{"):
        parsed = json.loads(raw)
        return {str(k): str(v) for k, v in parsed.items() if k and v}
    secrets_map: Dict[str, str] = {}
    for item in raw.split(","):
        if ":" in item:
            k, v = item.split(":", 1)
            k, v = k.strip(), v.strip()
            if k and v:
                secrets_map[k] = v
    return secrets_map


def canonical_signing_string(
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    body_bytes: bytes,
) -> str:
    body_hash = hashlib.sha256(body_bytes or b"").hexdigest()
    return f"{method.upper()}\n{path}\n{timestamp}\n{nonce}\n{body_hash}"


def sign_guardian_request(
    *,
    method: str,
    path: str,
    body_bytes: bytes = b"",
    key_id: str,
    secret: str,
    timestamp: Optional[str] = None,
    nonce: Optional[str] = None,
) -> Dict[str, str]:
    """Signs an outbound request with HMAC-SHA256 headers."""
    ts = timestamp or str(int(time.time()))
    nc = nonce or secrets.token_hex(16)
    msg = canonical_signing_string(method, path, ts, nc, body_bytes).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return {
        "X-Guardian-Key-Id": key_id,
        "X-Guardian-Timestamp": ts,
        "X-Guardian-Nonce": nc,
        "X-Guardian-Signature": sig,
    }


async def _get_nonce_redis():
    from infrastructure.event_bus.redis_streams import event_bus

    # Force immediate connection attempt without silent 30s fallback bypass for security checks
    client = event_bus._redis if event_bus._connected else await event_bus._get_redis()
    return client


async def verify_guardian_hmac_request(
    request: Request,
    x_guardian_key_id: Optional[str] = Header(None, alias="X-Guardian-Key-Id"),
    x_guardian_timestamp: Optional[str] = Header(None, alias="X-Guardian-Timestamp"),
    x_guardian_nonce: Optional[str] = Header(None, alias="X-Guardian-Nonce"),
    x_guardian_signature: Optional[str] = Header(None, alias="X-Guardian-Signature"),
) -> Tuple[str, str]:
    """
    FastAPI dependency verifying signed Guardian service-to-service requests.
    Fails closed if secrets are unconfigured or Redis is unavailable for nonce check.
    """
    from core.config import settings

    secrets_map = parse_service_secrets(getattr(settings, "GUARDIAN_SERVICE_SECRETS", None))
    if not secrets_map:
        logger.error("GUARDIAN_SERVICE_SECRETS is not configured; failing closed.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Guardian service authentication is not configured.",
        )

    if not all([x_guardian_key_id, x_guardian_timestamp, x_guardian_nonce, x_guardian_signature]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing required Guardian HMAC authentication headers.",
        )

    secret = secrets_map.get(x_guardian_key_id or "")
    if not secret or len(secret) < 16:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unknown or invalid Guardian service key ID.",
        )

    try:
        ts_val = int(x_guardian_timestamp or "")
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid X-Guardian-Timestamp header.",
        )

    now = int(time.time())
    if abs(now - ts_val) > MAX_TIMESTAMP_SKEW_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Guardian request timestamp outside permitted window.",
        )

    if not x_guardian_nonce or len(x_guardian_nonce.strip()) < MIN_NONCE_LEN:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or too-short X-Guardian-Nonce.",
        )

    body = await request.body()
    # Use raw scope path or request.url.path consistently
    sign_path = request.url.path
    msg = canonical_signing_string(
        request.method, sign_path, str(ts_val), x_guardian_nonce.strip(), body
    ).encode("utf-8")
    expected_sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    if not hmac.compare_digest(x_guardian_signature or "", expected_sig):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Guardian HMAC signature.",
        )

    # Fail-closed Redis nonce replay check
    try:
        redis_client = await _get_nonce_redis()
        if redis_client is None:
            raise RuntimeError("Redis client unavailable")
        nonce_key = f"dr:guardian:nonce:{x_guardian_key_id}:{x_guardian_nonce.strip()}"
        is_fresh = await redis_client.set(nonce_key, "1", ex=NONCE_TTL_SECONDS, nx=True)
        if not is_fresh:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Replayed Guardian request nonce rejected.",
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Redis unavailable for Guardian nonce verification; failing closed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Replay protection unavailable (Redis required); request rejected.",
        )

    return x_guardian_key_id, x_guardian_nonce.strip()
