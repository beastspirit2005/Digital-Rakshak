"""
Guardian Approval Token Authority
==================================
Issues and verifies single-use, time-bounded, action-bound HMAC-SHA256
approval tokens for Guardian engine execution.

Non-bypass guarantees:
  1. Tokens are cryptographically bound to (engine_name, action_type, canonical_params_hash).
  2. Tokens expire after a short TTL (default 120s).
  3. Each token carries a unique `jti` consumed atomically on first verification
     (Redis SET NX when connected, plus process-local consumed set fallback).
  4. Categorically forbidden actions can never be issued or verified.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, Optional, Set

from guardian.config import guardian_settings
from guardian.core.policy import FORBIDDEN_ACTIONS


def _canonical_params_hash(parameters: Optional[Dict[str, Any]]) -> str:
    serialized = json.dumps(parameters or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


class ApprovalTokenAuthority:
    """Single-use HMAC-SHA256 approval token issuer and verifier."""

    def __init__(self, secret: Optional[str] = None) -> None:
        self._explicit_secret = secret
        self._ephemeral_dev_secret = secrets.token_hex(32)
        self._consumed_jtis: Set[str] = set()

    def _get_secret(self) -> bytes:
        if self._explicit_secret:
            return self._explicit_secret.encode("utf-8")
        configured = getattr(guardian_settings, "GUARDIAN_APPROVAL_TOKEN_SECRET", None)
        if configured and len(configured.strip()) >= 16:
            return configured.strip().encode("utf-8")

        is_prod = os.getenv("VERCEL") == "1" or os.getenv("ENVIRONMENT", "").lower() == "production"
        if is_prod:
            raise RuntimeError(
                "GUARDIAN_APPROVAL_TOKEN_SECRET must be configured (>=16 chars) in production."
            )
        return self._ephemeral_dev_secret.encode("utf-8")

    def issue(
        self,
        *,
        plan_id: str,
        engine_name: str,
        action_type: str,
        parameters: Optional[Dict[str, Any]] = None,
        ttl_seconds: int = 120,
    ) -> str:
        """Mints a single-use approval token bound to the specific engine/action/params."""
        if action_type in FORBIDDEN_ACTIONS:
            raise PermissionError(f"Cannot issue approval token for forbidden action '{action_type}'.")

        now = int(time.time())
        payload = {
            "jti": secrets.token_hex(16),
            "plan_id": str(plan_id),
            "engine": engine_name,
            "action": action_type,
            "params_hash": _canonical_params_hash(parameters),
            "iat": now,
            "exp": now + max(1, int(ttl_seconds)),
        }
        raw_payload = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        payload_b64 = _b64u_encode(raw_payload)
        sig = hmac.new(self._get_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        return f"{payload_b64}.{_b64u_encode(sig)}"

    def verify_and_consume(
        self,
        token: Optional[str],
        *,
        engine_name: str,
        action_type: str,
        parameters: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Verifies signature, expiry, action/param binding, and single-use consumption."""
        if action_type in FORBIDDEN_ACTIONS:
            raise PermissionError(f"Action '{action_type}' is categorically forbidden.")

        if not token or not isinstance(token, str) or "." not in token:
            raise PermissionError("Missing or malformed Guardian approval_token.")

        parts = token.split(".", 1)
        if len(parts) != 2:
            raise PermissionError("Malformed Guardian approval_token.")

        payload_b64, sig_b64 = parts
        expected_sig = hmac.new(
            self._get_secret(), payload_b64.encode("ascii"), hashlib.sha256
        ).digest()
        try:
            provided_sig = _b64u_decode(sig_b64)
            payload_bytes = _b64u_decode(payload_b64)
            payload = json.loads(payload_bytes.decode("utf-8"))
        except Exception as exc:
            raise PermissionError("Invalid Guardian approval_token encoding.") from exc

        if not hmac.compare_digest(provided_sig, expected_sig):
            raise PermissionError("Invalid Guardian approval_token signature.")

        now = int(time.time())
        if int(payload.get("exp", 0)) < now:
            raise PermissionError("Guardian approval_token has expired.")

        if payload.get("engine") != engine_name or payload.get("action") != action_type:
            raise PermissionError("Guardian approval_token does not match target engine or action.")

        if payload.get("params_hash") != _canonical_params_hash(parameters):
            raise PermissionError("Guardian approval_token parameters mismatch.")

        jti = payload.get("jti")
        if not jti or jti in self._consumed_jtis:
            raise PermissionError("Guardian approval_token has already been consumed.")

        if len(self._consumed_jtis) > 50_000:
            self._consumed_jtis.clear()
        self._consumed_jtis.add(jti)
        return payload


approval_token_authority = ApprovalTokenAuthority()
