"""
Module A — DR-IO Case Understanding Engine
==========================================
Normalizes raw complaint text, case attributes, and linked Evidence Vault records
into a StructuredCaseContext with deterministic entity extraction and explicit
gap detection (`missing_information`).
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from raic.drio.schemas import EvidenceItemInput, StructuredCaseContext


_URL_RE = re.compile(r"https?://[^\s<>'\"()]+", re.IGNORECASE)
_UPI_RE = re.compile(r"\b[a-zA-Z0-9.\-_]{2,64}@[a-zA-Z]{2,32}\b")
_PHONE_RE = re.compile(r"(?:\+91[\-\s]?)?\b[6-9]\d{9}\b")
_UTR_RE = re.compile(r"\b(?:UTR|RRN|TXN|REF)[:\s#-]*([A-Za-z0-9]{8,24})\b", re.IGNORECASE)
_IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
_AMOUNT_RE = re.compile(
    r"(?:₹|Rs\.?|INR)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)

_COMMON_EMAIL_TLDS = {
    "gmail.com",
    "yahoo.com",
    "outlook.com",
    "hotmail.com",
    "icloud.com",
    "proton.me",
    "protonmail.com",
    "gov.in",
    "nic.in",
    "co.in",
    "com",
    "org",
    "net",
    "in",
}

_CATEGORY_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "UPI_FRAUD",
        (
            "upi",
            "gpay",
            "phonepe",
            "paytm",
            "bhim",
            "utr",
            "qr code",
            "collect request",
            "refund scam",
            "bank transfer",
            "imps",
            "neft",
            "debited",
            "transaction",
            "payment",
            "kyc",
        ),
    ),
    (
        "PHISHING",
        (
            "http://",
            "https://",
            "link",
            "phishing",
            "sms link",
            "apk",
            "spoof",
            "impersonat",
            "login",
            "otp",
            "verify account",
            "click here",
        ),
    ),
    (
        "MULE_NETWORK",
        (
            "mule",
            "layered",
            "multiple accounts",
            "benami",
            "shell account",
            "syndicate",
            "gang",
            "launder",
        ),
    ),
    (
        "DIGITAL_ARREST",
        (
            "digital arrest",
            "cbi",
            "ed ",
            "narcotics",
            "customs",
            "fedex",
            "trai",
            "warrant",
            "skype call",
            "video call",
            "police station",
        ),
    ),
)


def _guess_mime(file_path: Optional[str], existing: Optional[str]) -> str:
    if existing:
        return existing
    if not file_path:
        return "text/plain"
    ext = os.path.splitext(file_path)[1].lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        return f"image/{ext.lstrip('.')}"
    if ext in (".wav", ".mp3", ".ogg", ".m4a", ".flac"):
        return f"audio/{ext.lstrip('.')}"
    if ext == ".pdf":
        return "application/pdf"
    return "application/octet-stream"


def _classify_evidence_type(mime_type: str, fallback: str = "TEXT") -> str:
    mt = (mime_type or "").lower()
    if mt.startswith("image/"):
        return "IMAGE"
    if mt.startswith("audio/"):
        return "AUDIO"
    if mt == "application/pdf":
        return "DOCUMENT"
    return fallback or "TEXT"


class CaseUnderstandingEngine:
    """Extracts structured investigative context, entities, and missing-evidence gaps."""

    @staticmethod
    def extract_entities(text: str) -> Dict[str, List[str]]:
        if not text:
            return {
                "upi_ids": [],
                "urls": [],
                "phones": [],
                "utr_refs": [],
                "ifsc_codes": [],
                "amounts": [],
                "emails": [],
            }

        urls = sorted(set(_URL_RE.findall(text)))
        phones = sorted(set(re.sub(r"[\s\-]", "", p) for p in _PHONE_RE.findall(text)))
        utr_refs = sorted(set(_UTR_RE.findall(text)))
        ifsc_codes = sorted(set(_IFSC_RE.findall(text)))
        amounts = [m.replace(",", "") for m in _AMOUNT_RE.findall(text)]

        upi_ids: List[str] = []
        emails: List[str] = []
        for candidate in sorted(set(_UPI_RE.findall(text))):
            domain_part = candidate.split("@", 1)[1].lower()
            if "." in domain_part or domain_part in _COMMON_EMAIL_TLDS:
                emails.append(candidate)
            else:
                upi_ids.append(candidate)

        return {
            "upi_ids": upi_ids,
            "urls": urls,
            "phones": phones,
            "utr_refs": utr_refs,
            "ifsc_codes": ifsc_codes,
            "amounts": amounts,
            "emails": emails,
        }

    @staticmethod
    def classify_fraud_category(
        *,
        scam_type_code: Optional[str],
        narrative: str,
        entities: Dict[str, List[str]],
        estimated_loss_inr: Optional[float],
    ) -> Tuple[str, List[str]]:
        scores: Dict[str, int] = {
            "UPI_FRAUD": 0,
            "PHISHING": 0,
            "MULE_NETWORK": 0,
            "DIGITAL_ARREST": 0,
        }

        lowered = (narrative or "").lower()
        code = (scam_type_code or "").upper()

        if any(k in code for k in ("UPI", "FIN", "BANK", "PAY", "TXN", "CARD")):
            scores["UPI_FRAUD"] += 4
        if any(k in code for k in ("PHISH", "URL", "IMPERS", "SPOOF")):
            scores["PHISHING"] += 4
        if "MULE" in code:
            scores["MULE_NETWORK"] += 4
        if "ARREST" in code or "EXTORT" in code:
            scores["DIGITAL_ARREST"] += 4

        for category, keywords in _CATEGORY_KEYWORDS:
            for kw in keywords:
                if kw in lowered:
                    scores[category] += 2

        if entities.get("upi_ids") or entities.get("utr_refs") or (estimated_loss_inr and estimated_loss_inr > 0):
            scores["UPI_FRAUD"] += 3
        if entities.get("urls"):
            scores["PHISHING"] += 3

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        primary, top_score = ranked[0]
        if top_score == 0:
            primary = "GENERAL_CYBERCRIME"

        secondary = [cat for cat, sc in ranked[1:] if sc >= 2 and cat != primary]
        return primary, secondary

    def build_context(
        self,
        *,
        case: Any,
        evidence_records: Sequence[Any] = (),
        file_path: Optional[str] = None,
        extra_metadata: Optional[Dict[str, Any]] = None,
        narrative_override: Optional[str] = None,
    ) -> StructuredCaseContext:
        case_id = str(getattr(case, "id", ""))
        case_number = str(getattr(case, "case_number", case_id))
        narrative = str(
            narrative_override if narrative_override is not None else (getattr(case, "scam_text", None) or "")
        ).strip()
        scam_type_code = getattr(case, "scam_type_code", None)
        meta = dict(extra_metadata or {})

        est_loss = getattr(case, "estimated_loss_inr", None)
        if est_loss is None:
            est_loss = getattr(case, "estimated_amount", None)

        entities = self.extract_entities(narrative)
        if est_loss is None and entities["amounts"]:
            try:
                est_loss = float(entities["amounts"][0])
            except ValueError:
                est_loss = None

        fraud_category, secondary = self.classify_fraud_category(
            scam_type_code=scam_type_code,
            narrative=narrative,
            entities=entities,
            estimated_loss_inr=float(est_loss) if est_loss is not None else None,
        )

        available_evidence: List[EvidenceItemInput] = []
        seen_paths = set()

        for ev in evidence_records:
            ev_path = getattr(ev, "file_path", None)
            mime = _guess_mime(ev_path, getattr(ev, "mime_type", None))
            ev_type = str(getattr(ev, "evidence_type", None) or _classify_evidence_type(mime))
            sha = getattr(ev, "file_hash_sha256", None) or getattr(ev, "sha256", None)
            if ev_path:
                seen_paths.add(ev_path)
            available_evidence.append(
                EvidenceItemInput(
                    evidence_id=str(getattr(ev, "id", "")),
                    evidence_type=ev_type.upper(),
                    content_text=getattr(ev, "content_text", None),
                    file_path=ev_path,
                    mime_type=mime,
                    sha256=sha,
                    storage_location=getattr(ev, "storage_location", None),
                    integrity_status=getattr(ev, "integrity_status", None),
                    extracted_metadata=dict(getattr(ev, "extracted_metadata", None) or {}),
                )
            )

        if file_path and file_path not in seen_paths:
            mime = _guess_mime(file_path, None)
            available_evidence.append(
                EvidenceItemInput(
                    evidence_id=f"attachment:{os.path.basename(file_path)}",
                    evidence_type=_classify_evidence_type(mime),
                    file_path=file_path,
                    mime_type=mime,
                )
            )

        missing_info: List[str] = []
        if not narrative or len(narrative) < 20:
            missing_info.append("Detailed incident narrative is missing or too brief.")
        if not available_evidence:
            missing_info.append("No digital evidence files (screenshots, receipts, audio, logs) attached.")
        else:
            unhashed = [ev.evidence_id for ev in available_evidence if not ev.sha256]
            if unhashed:
                missing_info.append(f"SHA-256 cryptographic hash not yet recorded for evidence: {', '.join(unhashed[:5])}.")

        if fraud_category == "UPI_FRAUD":
            if not entities["utr_refs"]:
                missing_info.append("Transaction UTR/RRN reference number not found in complaint.")
            if not entities["upi_ids"] and not entities["ifsc_codes"]:
                missing_info.append("Suspect UPI VPA or beneficiary bank details missing.")
            if est_loss is None or float(est_loss) <= 0:
                missing_info.append("Estimated financial loss amount not confirmed.")
        elif fraud_category == "PHISHING" and not entities["urls"]:
            missing_info.append("Suspicious phishing URL or sender domain missing from narrative.")

        lat = getattr(case, "latitude", None) or meta.get("latitude")
        lng = getattr(case, "longitude", None) or meta.get("longitude")
        location_metadata = {
            "city": getattr(case, "city", None) or meta.get("city"),
            "state": getattr(case, "state", None) or meta.get("state"),
            "latitude": lat,
            "longitude": lng,
        }
        if lat is None or lng is None:
            missing_info.append("Precise geolocation coordinates missing; spatial risk telemetry unavailable.")

        scope = ["THREAT_CLASSIFICATION", "BEHAVIOURAL_ANALYSIS", "TRUST_VALIDATION"]
        if fraud_category in ("UPI_FRAUD", "MULE_NETWORK") or entities["upi_ids"] or entities["utr_refs"]:
            scope.extend(["TRANSACTION_ANALYSIS", "TIMELINE_RECONSTRUCTION"])
        if fraud_category == "PHISHING" or entities["urls"]:
            scope.append("PHISHING_URL_ANALYSIS")
        if available_evidence or narrative:
            scope.append("EVIDENCE_VERIFICATION")
        if any(ev.evidence_type == "IMAGE" and ev.file_path for ev in available_evidence):
            scope.append("VISION_FORENSICS")
        if any(ev.evidence_type == "AUDIO" and ev.file_path for ev in available_evidence):
            scope.append("VOICE_TRANSCRIPTION")
        if lat is not None and lng is not None:
            scope.append("GEOSPATIAL_ANALYSIS")
        if entities["urls"] or entities["upi_ids"] or entities["phones"]:
            scope.append("CAMPAIGN_CORRELATION")

        synthesized_txn = None
        if fraud_category in ("UPI_FRAUD", "MULE_NETWORK") or est_loss or entities["upi_ids"] or entities["utr_refs"]:
            synthesized_txn = {
                "transaction_id": entities["utr_refs"][0] if entities["utr_refs"] else f"CASE-{case_number}",
                "amount": float(est_loss or 0.0),
                "account_id": str(getattr(case, "victim_phone", None) or getattr(case, "submitted_by", None) or f"victim:{case_id}"),
                "beneficiary_id": entities["upi_ids"][0] if entities["upi_ids"] else "unknown-beneficiary",
                "channel": "UPI" if ("upi" in narrative.lower() or entities["upi_ids"]) else "BANK_TRANSFER",
                "narrative_excerpt": narrative[:250],
                "synthesized_from_complaint": True,
            }

        return StructuredCaseContext(
            case_id=case_id,
            case_number=case_number,
            fraud_category=fraud_category,
            secondary_categories=secondary,
            narrative=narrative,
            extracted_entities=entities,
            available_evidence=available_evidence,
            missing_information=missing_info,
            investigation_scope=list(dict.fromkeys(scope)),
            location_metadata=location_metadata,
            estimated_loss_inr=float(est_loss) if est_loss is not None else None,
            synthesized_transaction=synthesized_txn,
            raw_metadata={
                "scam_type_code": scam_type_code,
                "user_role": meta.get("user_role", "citizen"),
                "user_id": str(getattr(case, "submitted_by", None) or meta.get("user_id") or "unknown"),
                "is_burst_attack": bool(meta.get("is_burst_attack", False)),
                "file_path": file_path,
            },
        )
