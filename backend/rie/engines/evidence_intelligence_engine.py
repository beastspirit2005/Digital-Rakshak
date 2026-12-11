import hashlib
import os
import re
import time
import uuid
from typing import Any, Dict, List, Optional
from shared.contracts.engine import IEngine
from rie.runtime_registry import RuntimeRegistry


def _detect_magic_mime(header: bytes) -> Optional[str]:
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"%PDF-"):
        return "application/pdf"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE":
        return "audio/wav"
    if header.startswith(b"ID3") or header[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return "audio/mpeg"
    if header.startswith(b"MZ") or header.startswith(b"\x7fELF"):
        return "application/x-executable"
    lowered = header.lstrip().lower()
    if lowered.startswith(b"<!doctype html") or lowered.startswith(b"<html") or b"<script" in lowered:
        return "text/html"
    return None


def _inspect_file_forensics(
    file_path: str,
    *,
    claimed_mime: Optional[str],
    recorded_sha256: Optional[str],
) -> Dict[str, Any]:
    """Safely computes file SHA-256, checks magic bytes vs claimed MIME, and extracts passive metadata."""
    h = hashlib.sha256()
    total_size = 0
    header = b""
    tail_sample = b""
    with open(file_path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            if not header:
                header = chunk[:128]
            tail_sample = (tail_sample + chunk)[-65536:]
            h.update(chunk)
            total_size += len(chunk)

    computed_sha = h.hexdigest()
    detected_mime = _detect_magic_mime(header)
    checks: List[str] = [f"file_size:{total_size}"]
    tamper_detected = False
    mime_spoofed = False

    if detected_mime:
        checks.append(f"magic_mime:{detected_mime}")
        claimed = (claimed_mime or "").lower()
        if claimed and claimed != "application/octet-stream":
            if detected_mime == "application/x-executable" or (
                (claimed.startswith("image/") or claimed == "application/pdf")
                and detected_mime != claimed
            ):
                mime_spoofed = True
                checks.append(f"mime_spoofing_detected:{claimed}->{detected_mime}")

    sha_content_verified: Optional[bool] = None
    if recorded_sha256 is not None:
        sha_content_verified = computed_sha.lower() == str(recorded_sha256).lower()
        if sha_content_verified:
            checks.append("sha256_content_verified")
        else:
            tamper_detected = True
            checks.append("sha256_content_mismatch")

    pdf_suspicious_markers: List[str] = []
    if detected_mime == "application/pdf":
        for marker in (b"/JavaScript", b"/JS", b"/Launch", b"/OpenAction"):
            if marker in tail_sample or marker in header:
                pdf_suspicious_markers.append(marker.decode("ascii"))
        if pdf_suspicious_markers:
            checks.append(f"pdf_active_content:{','.join(pdf_suspicious_markers)}")

    image_meta: Dict[str, Any] = {}
    if detected_mime in ("image/png", "image/jpeg"):
        try:
            from PIL import Image

            with Image.open(file_path) as img:
                image_meta = {
                    "width": img.width,
                    "height": img.height,
                    "format": img.format,
                    "mode": img.mode,
                    "has_exif": bool(img.getexif()),
                }
                checks.append(f"image_dims:{img.width}x{img.height}")
        except Exception:
            pass

    return {
        "file_size_bytes": total_size,
        "computed_sha256": computed_sha,
        "detected_mime": detected_mime,
        "mime_spoofed": mime_spoofed,
        "sha_content_verified": sha_content_verified,
        "tamper_detected": tamper_detected,
        "pdf_active_markers": pdf_suspicious_markers,
        "image_meta": image_meta,
        "checks": checks,
    }


class EvidenceIntelligenceEngine(IEngine):
    def __init__(self, registry: RuntimeRegistry):
        self._registry = registry

    @property
    def engine_name(self) -> str:
        return "EvidenceIntelligenceEngine"

    async def analyze(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        t0 = time.monotonic()
        evidence = payload.get("evidence")
        if not evidence:
            raise ValueError(f"{self.engine_name} requires 'evidence' in payload.")

        checks: List[str] = []
        raw_data = getattr(evidence, "raw_data", None) if not isinstance(evidence, dict) else evidence.get("raw_data")
        content_type = getattr(evidence, "content_type", None) if not isinstance(evidence, dict) else evidence.get("content_type")
        meta = dict((getattr(evidence, "metadata", None) if not isinstance(evidence, dict) else evidence.get("metadata")) or {})
        task_type = str(payload.get("task_type") or meta.get("task_type") or "evidence_verification")

        is_valid = bool(raw_data)
        checks.append("non_empty_payload" if is_valid else "missing_raw_data")

        if content_type:
            checks.append(f"mime:{content_type}")

        sha256_val = meta.get("sha256")
        sha_format_ok: Optional[bool] = None
        if sha256_val is not None:
            sha_format_ok = bool(re.fullmatch(r"[0-9a-fA-F]{64}", str(sha256_val)))
            is_valid = is_valid and sha_format_ok
            checks.append("sha256_format_valid" if sha_format_ok else "sha256_format_invalid")

        file_forensics: Optional[Dict[str, Any]] = None
        file_path = meta.get("file_path")
        if isinstance(file_path, str) and os.path.isfile(file_path):
            try:
                file_forensics = _inspect_file_forensics(
                    file_path,
                    claimed_mime=content_type,
                    recorded_sha256=sha256_val,
                )
                checks.extend(file_forensics["checks"])
                if file_forensics["tamper_detected"] or file_forensics["mime_spoofed"]:
                    is_valid = False
            except Exception as exc:
                checks.append(f"file_inspection_error:{exc}")

        financial_correlation_summary: Optional[str] = None
        if task_type == "financial_evidence_correlation" and raw_data:
            from domain.services.transaction_extractor import extract_transaction_intelligence

            extracted = extract_transaction_intelligence(str(raw_data))
            entities = meta.get("extracted_entities") or {}
            checks.append("financial_correlation_executed")
            matched_items: List[str] = []
            if extracted.transaction_reference:
                matched_items.append(f"UTR={extracted.transaction_reference}")
            if extracted.beneficiary_vpa or entities.get("upi_ids"):
                matched_items.append(f"VPA={extracted.beneficiary_vpa or entities.get('upi_ids', ['?'])[0]}")
            if extracted.amount:
                matched_items.append(f"Amount=INR {extracted.amount}")
            financial_correlation_summary = (
                f"Correlated financial indicators ({', '.join(matched_items)})"
                if matched_items
                else "No structured financial identifiers found inside submitted evidence payload."
            )

        if task_type == "chain_of_custody_validation":
            custody_actor = meta.get("user_id")
            checks.append("custody_actor_present" if custody_actor and custody_actor != "unknown" else "custody_actor_missing")
            checks.append("statutory_admissibility_requires_officer_certification")

        db_session = payload.get("db_session")
        case_id = payload.get("case_id")
        chain_result = None
        if db_session is not None and case_id:
            try:
                from domain.services.evidence_integrity_service import EvidenceIntegrityService
                case_uuid = uuid.UUID(str(case_id))
                chain_result = await EvidenceIntegrityService.verify_chain_integrity(db_session, case_uuid)
                is_valid = is_valid and bool(chain_result.get("chain_integrity", False))
                checks.append(f"chain:{chain_result.get('verification_status')}")
            except Exception:
                checks.append("chain_verification_skipped")

        sha_verified_flag = bool(
            (file_forensics and file_forensics.get("sha_content_verified") is True)
            or (
                file_forensics is None
                and sha_format_ok is True
                and bool(meta.get("sha256_verified", True))
            )
        )
        if file_forensics and (file_forensics.get("tamper_detected") or file_forensics.get("mime_spoofed")):
            sha_verified_flag = False

        score = 0.92 if (is_valid and sha_verified_flag) else (0.88 if is_valid else 0.15)
        return {
            "validation_score": score,
            "is_valid": is_valid,
            "checks": checks,
            "chain_verification": chain_result,
            "financial_correlation_summary": financial_correlation_summary,
            "execution_time_ms": int((time.monotonic() - t0) * 1000),
            "metadata": {
                "engine": self.engine_name,
                "task_type": task_type,
                "runtimes_used": [],
                "sha256": sha256_val or (file_forensics["computed_sha256"] if file_forensics else None),
                "sha256_verified": sha_verified_flag,
                "file_forensics": file_forensics,
            },
        }
