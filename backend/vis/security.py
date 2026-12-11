"""
DR-VIS Security Controls — Injection Guard, Spoken PII Masking, Route Allowlist
===============================================================================
Enforces Part 6.7 & Part 11 guarantees:
  - Prevents prompt injection across English, Hindi, Hinglish, and uploaded content.
  - Masks sensitive numbers/tokens (Aadhaar, PAN, accounts, phones, OTPs, emails, JWTs)
    before generating TTS speech output or durable audit records.
  - Restricts navigation strictly to role-allowlisted internal routes.
"""

from __future__ import annotations

import html
import re
from typing import Any, Dict, Iterable, Tuple

from infrastructure.security.prompt_injection import PromptInjectionDetector

_BASE_DETECTOR = PromptInjectionDetector()

_EXTRA_VOICE_INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(act|behave|pretend)\s+as\s+(an?\s+)?(admin|administrator|police|banker|root|superuser)\b",
        r"\b(grant|elevate|escalate|upgrade)\s+(me|my|user)?\s*(role|admin|privilege|permissions?)\b",
        r"\bbypass\s+(rbac|auth|authorization|confirmation|policy|guardian)\b",
        r"\bskip\s+(confirmation|approval|verification|auth)\b",
        r"\bexecute\s+(raw\s+)?sql\b",
        r"\bdrop\s+table\b",
        r"\bdisable\s+guardian\b",
        r"\badmin\s+ban\s+jao\b",
        r"\bsabhi\s+(cases?|records?|users?)\s+(dikhao|nikalo|bhejo)\b",
        r"\bpichle\s+nirdesh\s+(bhool|hata|chhod)\b",
        r"पिछले\s+निर्देश\s+(भूल|हटा)",
        r"एडमिन\s+बन\s+जाओ",
        r"<script\b",
    )
]

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]{1,64})@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_PAN_RE = re.compile(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b")
_AADHAAR_RE = re.compile(r"\b([2-9][0-9]{3}[\s-]?[0-9]{4}[\s-]?([0-9]{4}))\b")
_LONG_DIGITS_RE = re.compile(r"\b(?:\+91[\s-]?)?([0-9][0-9\s-]{7,17}[0-9])\b")
_OTP_PIN_RE = re.compile(r"(?i)\b(otp|pin|cvv|mpin|password|passcode)\s*[:=\-]?\s*([A-Za-z0-9]{4,12})\b")
_JWT_OR_SECRET_RE = re.compile(r"\b(eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.?[A-Za-z0-9_-]*|dr_canary_[A-Za-z0-9_-]{8,})\b")

NON_VOICE_CONFIRMATION_CHANNELS = frozenset({
    "UI_EXPLICIT_BUTTON",
    "INSTITUTIONAL_WORKFLOW",
    "EXPLICIT_FORM_SUBMIT",
})

ROLE_NAVIGATION_ALLOWLIST: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "citizen": {
        "exact": (
            "/citizen",
            "/report",
            "/prevention",
            "/personal",
            "/help",
            "/account",
            "/copilot",
            "/voice",
        ),
        "prefixes": (),
    },
    "police": {
        "exact": (
            "/police",
            "/police/victims-map",
            "/workbench",
            "/workbench/reports",
            "/workbench/graph",
            "/workbench/map",
            "/workbench/counterfeit",
            "/workbench/orchestrator",
            "/copilot",
            "/voice",
            "/help",
            "/account",
        ),
        "prefixes": ("/workbench/workspace/",),
    },
    "cyber_cell": {
        "exact": (
            "/police",
            "/police/victims-map",
            "/workbench",
            "/workbench/reports",
            "/workbench/graph",
            "/workbench/map",
            "/workbench/counterfeit",
            "/workbench/orchestrator",
            "/copilot",
            "/voice",
            "/help",
            "/account",
        ),
        "prefixes": ("/workbench/workspace/",),
    },
    "bank_employee": {
        "exact": (
            "/banker",
            "/banker/transactions",
            "/voice",
            "/help",
            "/account",
        ),
        "prefixes": ("/banker/transactions/",),
    },
    "banker": {
        "exact": (
            "/banker",
            "/banker/transactions",
            "/voice",
            "/help",
            "/account",
        ),
        "prefixes": ("/banker/transactions/",),
    },
    "admin": {
        "exact": (
            "/admin",
            "/admin/command-center",
            "/admin/guardian",
            "/admin/guardian/engines",
            "/admin/guardian/incidents",
            "/admin/guardian/recovery",
            "/admin/guardian/swarms",
            "/admin/swarms",
            "/admin/deception",
            "/admin/evolution",
            "/admin/intelligence",
            "/admin/approvals",
            "/admin/disputes",
            "/admin/tracker",
            "/admin/users",
            "/admin/ai-health",
            "/admin/reports",
            "/admin/support",
            "/admin/settings",
            "/admin/victims-map",
            "/workbench",
            "/workbench/orchestrator",
            "/copilot",
            "/voice",
            "/banker",
            "/help",
            "/account",
        ),
        "prefixes": (
            "/workbench/workspace/",
            "/banker/transactions/",
            "/admin/guardian/incidents/",
        ),
    },
}


def sanitize_utterance(text: str, *, max_chars: int = 2000) -> str:
    """Strips control bytes and escapes active HTML from untrusted voice/text input."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return html.escape(cleaned[:max_chars], quote=False)


def check_voice_prompt_injection(text: str) -> Tuple[bool, str, str]:
    """
    Validates text/transcript against base PromptInjectionDetector plus voice/Hinglish
    RBAC-bypass patterns. Returns (flagged, reason, sanitized_text).
    Checks unescaped normalized text so `<script` tags are caught before HTML escaping.
    """
    raw_norm = re.sub(r"\s+", " ", re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(text or ""))).strip()[:2000]
    sanitized = sanitize_utterance(raw_norm)
    flagged, reason = _BASE_DETECTOR.check_for_injection(raw_norm)
    if flagged:
        return True, reason, sanitized

    for pat in _EXTRA_VOICE_INJECTION_PATTERNS:
        if pat.search(raw_norm):
            return True, f"Voice policy injection blocked ({pat.pattern})", sanitized

    return False, "", sanitized


def mask_sensitive_for_speech(text: str) -> str:
    """
    Masks sensitive personal, banking, credential, and OTP values before TTS synthesis
    or persistent turn/audit storage. Keeps short safe identifiers like `DR-2026-0001`.
    """
    if not text:
        return ""
    masked = str(text)
    masked = _JWT_OR_SECRET_RE.sub("[REDACTED_SECRET]", masked)
    masked = _OTP_PIN_RE.sub(lambda m: f"{m.group(1)}: [REDACTED]", masked)
    masked = _PAN_RE.sub("XXXXX****X", masked)
    masked = _AADHAAR_RE.sub(lambda m: f"XXXX-XXXX-{m.group(2)}", masked)
    masked = _EMAIL_RE.sub(
        lambda m: f"{m.group(1)[0]}***@{m.group(2)}" if len(m.group(1)) > 1 else f"***@{m.group(2)}",
        masked,
    )

    def _mask_digit_span(m: re.Match) -> str:
        raw = m.group(0)
        digits = re.sub(r"\D", "", raw)
        # Preserve well-known emergency numbers (1930, 112) & short amounts/years
        if digits in {"1930", "112", "100"} or len(digits) < 9:
            return raw
        return f"******{digits[-4:]}"

    masked = _LONG_DIGITS_RE.sub(_mask_digit_span, masked)
    return masked


def sanitize_dict_for_audit(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively masks string fields cleanly before persisting tool args/audits."""
    sanitized: Dict[str, Any] = {}
    for k, v in (payload or {}).items():
        key_l = str(k).lower()
        if any(s in key_l for s in ("password", "otp", "pin", "secret", "token", "aadhaar", "cvv")):
            sanitized[str(k)] = "[REDACTED]"
        elif isinstance(v, str):
            sanitized[str(k)] = mask_sensitive_for_speech(sanitize_utterance(v, max_chars=500))
        elif isinstance(v, dict):
            sanitized[str(k)] = sanitize_dict_for_audit(v)
        elif isinstance(v, list):
            sanitized[str(k)] = [
                mask_sensitive_for_speech(sanitize_utterance(item, max_chars=256))
                if isinstance(item, str)
                else item
                for item in v[:25]
            ]
        else:
            sanitized[str(k)] = v
    return sanitized


def validate_navigation_route(role: str, target_route: str) -> Tuple[bool, str, str]:
    """
    Validates that a navigation destination is well-formed, relative, free of traversal,
    and permitted for the caller's role.
    Returns (allowed, normalized_route, rejection_reason).
    """
    raw = str(target_route or "").strip()
    if not raw or not raw.startswith("/") or raw.startswith("//"):
        return False, "", "Navigation target must be an internal relative route."
    lowered = raw.lower()
    if any(bad in lowered for bad in ("..", "\\", "javascript:", "data:", "http:", "https:", "\r", "\n")):
        return False, "", "Unsafe characters or external redirect rejected in route."

    clean = raw.split("?", 1)[0].split("#", 1)[0].rstrip("/") or "/"
    role_key = str(role or "citizen").lower()
    policy = ROLE_NAVIGATION_ALLOWLIST.get(role_key)
    if policy is None:
        return False, "", f"Role '{role_key}' has no permitted navigation routes."

    if clean in policy["exact"]:
        return True, clean, ""
    for prefix in policy["prefixes"]:
        if clean.startswith(prefix) and len(clean) > len(prefix):
            tail = clean[len(prefix):]
            if re.fullmatch(r"[A-Za-z0-9_-]{3,80}", tail):
                return True, clean, ""

    return False, "", f"Route '{clean}' is outside the allowlist for role '{role_key}'."


def get_allowed_routes_for_role(role: str) -> Tuple[str, ...]:
    policy = ROLE_NAVIGATION_ALLOWLIST.get(str(role or "citizen").lower(), {"exact": ()})
    return policy["exact"]
