"""
Standalone Guardian HMAC-SHA256 Service Authentication
====================================================
Handles both:
  1. Signing outbound requests to Digital Rakshak's `/v1/internal/guardian/*` bridge.
  2. Verifying inbound signed requests from Digital Rakshak's Admin BFF proxy.
     (Fail-closed if secrets are unconfigured or Redis nonce verification fails.)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
from typing import Dict, Optional, Tuple

import redis.asyncio as aioredis
from fastapi import Header, HTTPException, Request, status

from guardian_app.config import guardian_settings

logger = logging.getLogger(__name__)

MAX_TIMESTAMP_SKEW_SECONDS = 60
NONCE_TTL_SECONDS = 120
MIN_NONCE_LEN = 16


def parse_service_secrets(raw_secrets: Optional[str]) -> Dict[str, str]:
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


def sign_service_request(
    *,
    method: str,
    path: str,
    body_bytes: bytes = b"",
    key_id: Optional[str] = None,
    secret: Optional[str] = None,
    timestamp: Optional[str] = None,
    nonce: Optional[str] = None,
) -> Dict[str, str]:
    secrets_map = parse_service_secrets(guardian_settings.GUARDIAN_SERVICE_SECRETS)
    kid = key_id or guardian_settings.GUARDIAN_SERVICE_KEY_ID
    sec = secret or secrets_map.get(kid, "")
    if not sec or len(sec) < 16:
        raise RuntimeError("GUARDIAN_SERVICE_SECRETS is missing or invalid for signing.")

    ts = timestamp or str(int(time.time()))
    nc = nonce or secrets.token_hex(16)
    msg = canonical_signing_string(method, path, ts, nc, body_bytes).encode("utf-8")
    sig = hmac.new(sec.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return {
        "X-Guardian-Key-Id": kid,
        "X-Guardian-Timestamp": ts,
        "X-Guardian-Nonce": nc,
        "X-Guardian-Signature": sig,
    }


async def _get_redis_client():
    redis_url = getattr(guardian_settings, "GUARDIAN_REDIS_URL", None)
    if not redis_url:
        return None
    client = aioredis.from_url(
        redis_url,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=1.0,
        socket_timeout=1.0,
    )
    await client.ping()
    return client


async def verify_inbound_service_hmac(
    request: Request,
    x_guardian_key_id: Optional[str] = Header(None, alias="X-Guardian-Key-Id"),
    x_guardian_timestamp: Optional[str] = Header(None, alias="X-Guardian-Timestamp"),
    x_guardian_nonce: Optional[str] = Header(None, alias="X-Guardian-Nonce"),
    x_guardian_signature: Optional[str] = Header(None, alias="X-Guardian-Signature"),
) -> Tuple[str, str]:
    secrets_map = parse_service_secrets(guardian_settings.GUARDIAN_SERVICE_SECRETS)
    if not secrets_map:
        logger.error("GUARDIAN_SERVICE_SECRETS not configured; failing closed.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Guardian service authentication is not configured.",
        )

    if not all([x_guardian_key_id, x_guardian_timestamp, x_guardian_nonce, x_guardian_signature]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Guardian HMAC authentication headers.",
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
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid timestamp header.")

    if abs(int(time.time()) - ts_val) > MAX_TIMESTAMP_SKEW_SECONDS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Timestamp outside permitted window.")

    if not x_guardian_nonce or len(x_guardian_nonce.strip()) < MIN_NONCE_LEN:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid nonce header.")

    body = await request.body()
    msg = canonical_signing_string(
        request.method, request.url.path, str(ts_val), x_guardian_nonce.strip(), body
    ).encode("utf-8")
    expected_sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    if not hmac.compare_digest(x_guardian_signature or "", expected_sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid HMAC signature.")

    # Fail-closed Redis nonce replay check
    redis_client = None
    try:
        redis_client = await _get_redis_client()
        if redis_client is None:
            raise RuntimeError("Redis unavailable")
        nonce_key = f"guardian:inbound_nonce:{x_guardian_key_id}:{x_guardian_nonce.strip()}"
        is_fresh = await redis_client.set(nonce_key, "1", ex=NONCE_TTL_SECONDS, nx=True)
        if not is_fresh:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Replayed nonce rejected.")
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Redis unavailable for Guardian nonce check; failing closed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Replay protection unavailable (Redis required); failing closed.",
        )
    finally:
        if redis_client is not None:
            try:
                await redis_client.aclose()
            except Exception:
                pass

    return x_guardian_key_id, x_guardian_nonce.strip()
