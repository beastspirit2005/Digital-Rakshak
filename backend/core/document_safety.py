"""
Document & Upload Safety Validator (Phase 11 Hardening)
======================================================
Guards evidence vault and scanner endpoints against:
  1. Path-traversal and null-byte filenames or dangerous double extensions (e.g. `.pdf.exe`).
  2. Disguised executables pretending to be images/documents (`MZ` PE, `\x7fELF`, Mach-O, shebang, PHP).
  3. Embedded active script/HTML/SVG polyglot payloads (`<script`, `<svg`, `onload=`, `onerror=`).
  4. Weaponized PDF action tags (`/JavaScript`, `/JS`, `/OpenAction`, `/Launch`, `/RichMedia`).
  5. Mismatched image / PDF magic headers.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, Optional

BLOCKED_DOUBLE_EXTENSIONS = frozenset({
    ".exe", ".bat", ".cmd", ".sh", ".ps1", ".vbs", ".dll",
    ".scr", ".pif", ".com", ".msi", ".php", ".jsp", ".asp", ".cgi",
    ".svg", ".html", ".htm", ".xhtml", ".hta", ".wsf", ".reg", ".inf",
    ".py", ".rb", ".jar", ".js", ".mjs",
})

_EXECUTABLE_SIGNATURES = (
    (b"MZ", "Windows PE/COFF executable header"),
    (b"\x7fELF", "Linux ELF executable header"),
    (b"\xca\xfe\xba\xbe", "Mach-O universal binary header"),
    (b"\xcf\xfa\xed\xfe", "Mach-O 64-bit binary header"),
    (b"#!", "Unix script shebang header"),
    (b"<?php", "Embedded PHP script tag"),
)

_ACTIVE_SCRIPT_PATTERN = re.compile(
    rb"<\s*(script|svg|iframe|object|embed)\b|on(load|error|click|mouseover)\s*=|javascript\s*:",
    re.IGNORECASE,
)

_DANGEROUS_PDF_ACTIONS = re.compile(
    rb"/(JavaScript|JS|OpenAction|Launch|SubmitForm|ImportData|RichMedia|EmbeddedFile)\b",
    re.IGNORECASE,
)

_IMAGE_MAGIC_MAP = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".webp": (b"RIFF",),
}


class MaliciousDocumentError(ValueError):
    """Raised when an uploaded document exhibits executable, polyglot, or active-exploit markers."""


def validate_uploaded_document_safety(
    *,
    filename: str,
    content_type: Optional[str],
    header_bytes: bytes,
) -> Dict[str, Any]:
    """
    Validates filename hygiene, magic bytes, polyglot scripts, and active PDF exploit markers.
    Raises `MaliciousDocumentError` cleanly on unsafe content; never executes or deserializes bytes.
    """
    raw_name = (filename or "").strip()
    if not raw_name or "\x00" in raw_name or ".." in raw_name or "/" in raw_name or "\\" in raw_name:
        raise MaliciousDocumentError("Unsafe filename: path traversal characters or null bytes rejected.")

    base = os.path.basename(raw_name.lower())
    parts = [p for p in base.split(".") if p]
    for idx in range(1, len(parts)):
        ext_candidate = f".{parts[idx]}"
        if ext_candidate in BLOCKED_DOUBLE_EXTENSIONS:
            raise MaliciousDocumentError(
                f"Blocked dangerous file or double extension '{ext_candidate}' in '{raw_name}'."
            )

    _, ext = os.path.splitext(base)
    head = bytes(header_bytes or b"")
    stripped = head.lstrip()

    for magic, desc in _EXECUTABLE_SIGNATURES:
        if stripped.startswith(magic):
            raise MaliciousDocumentError(f"Malicious payload blocked: {desc} disguised as '{raw_name}'.")

    if _ACTIVE_SCRIPT_PATTERN.search(head[:65536]):
        raise MaliciousDocumentError(
            f"Active HTML/SVG or script polyglot detected inside uploaded document '{raw_name}'."
        )

    if ext == ".pdf" or (content_type or "").lower() == "application/pdf":
        if not stripped.startswith(b"%PDF-"):
            raise MaliciousDocumentError(f"Corrupted or spoofed PDF header in '{raw_name}'.")
        if _DANGEROUS_PDF_ACTIONS.search(head):
            raise MaliciousDocumentError(
                f"Active PDF exploit action (/JavaScript, /Launch, /OpenAction) blocked in '{raw_name}'."
            )

    if ext in _IMAGE_MAGIC_MAP:
        valid_prefixes = _IMAGE_MAGIC_MAP[ext]
        if not any(head.startswith(pref) for pref in valid_prefixes):
            raise MaliciousDocumentError(
                f"Magic-byte signature mismatch for image extension '{ext}' in '{raw_name}'."
            )

    return {"safe": True, "filename": base, "ext": ext}
