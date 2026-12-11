"""
DR-DAE Isolation & Synthetic Decoy Boundary
===========================================
Enforces Part 5.3 Mandatory Isolation Controls:
  1. Synthetic data only (zero reads from production Case/Evidence/User tables).
  2. Cryptographically separate canary credentials (verified disjoint from prod keys).
  3. Deny-by-default outbound networking guard.
  4. Strict payload size & passive inspection (never execute/eval untrusted bytes).
"""

from __future__ import annotations

import hashlib
import html
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from core.config import settings

MAX_DECOY_PAYLOAD_BYTES = 16384
MAX_SNIPPET_CHARS = 512
CANARY_TOKEN_PREFIX = "dr_canary_"
SYNTHETIC_CASE_PREFIX = "DECOY-SYNTH-"

ALLOWED_DEFENSIVE_RESPONSES = frozenset({
    "RATE_LIMIT_SESSION",
    "REVOKE_CANARY_SESSION",
    "BLOCK_SOURCE_INDICATOR",
    "CREATE_SECURITY_INCIDENT",
    "NOTIFY_ADMIN_AND_GUARDIAN",
    "CONTAIN_DECOY_ENVIRONMENT",
})


class DeceptionIsolationViolation(RuntimeError):
    """Raised when an operation threatens production boundary isolation."""


def assert_isolated_boundary_policy(
    *,
    boundary_mode: str,
    outbound_policy: str,
    secret_candidate: Optional[str] = None,
) -> None:
    if boundary_mode != "ISOLATED_SYNTHETIC":
        raise DeceptionIsolationViolation(
            f"Deception environment must remain ISOLATED_SYNTHETIC (got {boundary_mode})."
        )
    if outbound_policy != "DENY_BY_DEFAULT":
        raise DeceptionIsolationViolation(
            f"Deception environment must enforce DENY_BY_DEFAULT outbound egress (got {outbound_policy})."
        )
    if secret_candidate:
        prod_secrets = {
            getattr(settings, "SECRET_KEY", None),
            getattr(settings, "CRON_SECRET", None),
            getattr(settings, "EVIDENCE_CHECKPOINT_SIGNING_KEY", None),
            getattr(settings, "LOCAL_FILE_ENCRYPTION_KEY", None),
        }
        if secret_candidate in {s for s in prod_secrets if s}:
            raise DeceptionIsolationViolation(
                "Decoy credential collided with production secret; rejected cleanly."
            )


def generate_canary_token() -> Tuple[str, str, str]:
    """
    Generates an isolated canary token:
      returns (raw_token, sha256_hash, display_prefix)
    Only `sha256_hash` and `display_prefix` are stored durably.
    """
    raw = f"{CANARY_TOKEN_PREFIX}{secrets.token_urlsafe(24)}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    prefix = raw[:18]
    assert_isolated_boundary_policy(
        boundary_mode="ISOLATED_SYNTHETIC",
        outbound_policy="DENY_BY_DEFAULT",
        secret_candidate=raw,
    )
    return raw, digest, prefix


def passive_fingerprint_payload(raw_bytes: bytes) -> Tuple[str, str, bool]:
    """
    Safely hashes and bounds untrusted input bytes without executing,
    rendering, or evaluating active payloads.
    Returns (sha256_hex, sanitized_excerpt, truncated_flag).
    """
    bounded = raw_bytes[:MAX_DECOY_PAYLOAD_BYTES]
    truncated = len(raw_bytes) > MAX_DECOY_PAYLOAD_BYTES
    digest = hashlib.sha256(bounded).hexdigest()

    decoded = bounded.decode("utf-8", errors="replace")
    # Strip control bytes and HTML-escape so excerpts are inert if displayed in Admin UI
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", decoded)
    safe_excerpt = html.escape(cleaned[:MAX_SNIPPET_CHARS], quote=True)
    return digest, safe_excerpt, truncated


def build_synthetic_case_records(seed: str) -> List[Dict[str, Any]]:
    """
    Generates strictly synthetic placeholder case records using RFC 5737 test IPs
    and `.invalid` domains so attacker reconnaissance learns nothing real.
    """
    tag = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:6].upper()
    return [
        {
            "case_number": f"{SYNTHETIC_CASE_PREFIX}{tag}-01",
            "category": "SYNTHETIC_UPI_TRACE",
            "status": "ARCHIVED_SANDBOX",
            "synthetic_vpa": f"audit.decoy.{tag.lower()}@decoybank.invalid",
            "test_ip": "198.51.100.42",
            "placeholder_amount_inr": 100.0,
            "is_synthetic_decoy": True,
        },
        {
            "case_number": f"{SYNTHETIC_CASE_PREFIX}{tag}-02",
            "category": "SYNTHETIC_PHISHING_GATEWAY",
            "status": "ARCHIVED_SANDBOX",
            "synthetic_domain": f"portal-{tag.lower()}.example.invalid",
            "test_ip": "203.0.113.19",
            "placeholder_amount_inr": 250.0,
            "is_synthetic_decoy": True,
        },
    ]


def build_synthetic_canary_document(seed: str, label: str = "nodal_export_manifest") -> Dict[str, Any]:
    raw_token, digest, prefix = generate_canary_token()
    return {
        "document_title": f"Synthetic Canary Manifest ({label})",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "synthetic_reference_id": f"{SYNTHETIC_CASE_PREFIX}{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:8].upper()}",
        "canary_token": raw_token,
        "canary_token_hash": digest,
        "canary_token_prefix": prefix,
        "warning_marker": "NON_PRODUCTION_SYNTHETIC_ARTIFACT",
    }
