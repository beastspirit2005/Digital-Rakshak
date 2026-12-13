"""
Citizen-Safe Triage & Swarm Projection Service
==============================================
Maps internal DR-IO swarm keys (`SWARM_01_*` .. `SWARM_06_*`) into plain-language
citizen triage badges and strictly redacts internal investigative telemetry
(`agents_activated`, `plan_id`, `report_id`, contradictions, raw extracted
entities, unverified leads) from citizen-facing API responses.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence


SWARM_PUBLIC_CATALOG: Dict[str, Dict[str, str]] = {
    "SWARM_01_UPI_FRAUD": {
        "badge_id": "upi_financial",
        "label": "Financial & UPI Analysis",
        "summary": "Reviews suspicious payment handles, bank details, and transaction trails.",
    },
    "SWARM_02_PHISHING": {
        "badge_id": "phishing_screening",
        "label": "Phishing & Link Screening",
        "summary": "Checks suspicious web links, spoofed sender details, and scam messages.",
    },
    "SWARM_03_MULE_NETWORK": {
        "badge_id": "network_review",
        "label": "Account Network Review",
        "summary": "Checks linked account patterns and regional incident clusters.",
    },
    "SWARM_04_EVIDENCE_FORENSICS": {
        "badge_id": "evidence_forensics",
        "label": "Digital Evidence Verification",
        "summary": "Verifies uploaded screenshots, documents, or audio integrity.",
    },
    "SWARM_05_THREAT_INTEL": {
        "badge_id": "threat_advisory",
        "label": "Threat & Advisory Matching",
        "summary": "Matches reported details against verified cyber advisories and guidance.",
    },
    "SWARM_06_CROSS_CASE": {
        "badge_id": "pattern_check",
        "label": "Similar Scam Pattern Check",
        "summary": "Checks whether matching scam patterns were reported elsewhere.",
    },
}

_AGENT_TO_SWARM_FALLBACK: Dict[str, str] = {
    "transaction_pattern_agent": "SWARM_01_UPI_FRAUD",
    "transaction_flow_agent": "SWARM_01_UPI_FRAUD",
    "bank_psp_identification_agent": "SWARM_01_UPI_FRAUD",
    "temporal_analysis_agent": "SWARM_01_UPI_FRAUD",
    "financial_evidence_correlation_agent": "SWARM_01_UPI_FRAUD",
    "fraud_behaviour_agent": "SWARM_01_UPI_FRAUD",
    "social_engineering_behaviour_agent": "SWARM_02_PHISHING",
    "phishing_url_agent": "SWARM_02_PHISHING",
    "message_analysis_agent": "SWARM_02_PHISHING",
    "campaign_correlation_agent": "SWARM_02_PHISHING",
    "geospatial_agent": "SWARM_03_MULE_NETWORK",
    "account_relationship_agent": "SWARM_03_MULE_NETWORK",
    "network_behaviour_agent": "SWARM_03_MULE_NETWORK",
    "evidence_verification_agent": "SWARM_04_EVIDENCE_FORENSICS",
    "chain_of_custody_validation_agent": "SWARM_04_EVIDENCE_FORENSICS",
    "vision_agent": "SWARM_04_EVIDENCE_FORENSICS",
    "whisper_agent": "SWARM_04_EVIDENCE_FORENSICS",
    "trust_validation_agent": "SWARM_04_EVIDENCE_FORENSICS",
    "threat_analysis_agent": "SWARM_05_THREAT_INTEL",
    "ioc_correlation_agent": "SWARM_05_THREAT_INTEL",
    "knowledge_agent": "SWARM_05_THREAT_INTEL",
    "case_similarity_agent": "SWARM_06_CROSS_CASE",
    "decision_core_fusion": "SWARM_05_THREAT_INTEL",
}

_CITIZEN_ALLOWED_DECISION_KEYS = (
    "threat_class",
    "scam_type_classification",
    "confidence",
    "decision",
    "raw_explanation",
    "summary",
    "ztivf_metrics",
    "six_dim_score",
)


def extract_swarm_keys_from_plan(
    objectives: Sequence[Any] = (),
    approved_tasks: Sequence[Any] = (),
) -> List[str]:
    """Extracts ordered, deduplicated canonical swarm keys from approved tasks & objectives."""
    ordered: List[str] = []
    seen = set()

    for task in approved_tasks:
        sk = getattr(task, "swarm_key", None)
        if not sk and isinstance(task, dict):
            sk = task.get("swarm_key")
        if sk and sk in SWARM_PUBLIC_CATALOG and sk not in seen:
            seen.add(sk)
            ordered.append(sk)

    for obj in objectives:
        sk = getattr(obj, "preferred_swarm_key", None)
        if not sk and isinstance(obj, dict):
            sk = obj.get("preferred_swarm_key")
        if sk and sk in SWARM_PUBLIC_CATALOG and sk not in seen:
            seen.add(sk)
            ordered.append(sk)

    return ordered


def _infer_swarm_keys(
    ai_decision: Optional[Dict[str, Any]],
    *,
    scam_type_code: Optional[str] = None,
    report_type: Optional[str] = None,
) -> List[str]:
    keys: List[str] = []
    seen = set()

    def _add(k: Optional[str]) -> None:
        if k and k in SWARM_PUBLIC_CATALOG and k not in seen:
            seen.add(k)
            keys.append(k)

    data = ai_decision if isinstance(ai_decision, dict) else {}

    raw_swarms = data.get("swarms_activated")
    if isinstance(raw_swarms, Iterable) and not isinstance(raw_swarms, (str, bytes)):
        for sk in raw_swarms:
            _add(str(sk))

    if not keys:
        raw_agents = data.get("agents_activated")
        if isinstance(raw_agents, Iterable) and not isinstance(raw_agents, (str, bytes)):
            for ag in raw_agents:
                _add(_AGENT_TO_SWARM_FALLBACK.get(str(ag).strip().lower()))

    if not keys:
        category_hint = " ".join(
            str(v or "")
            for v in (
                data.get("scam_type_classification"),
                data.get("threat_class"),
                scam_type_code,
                report_type,
            )
        ).upper()

        if any(tok in category_hint for tok in ("UPI", "FIN", "BANK", "PAY", "TXN", "PAYMENT")):
            _add("SWARM_01_UPI_FRAUD")
        if any(tok in category_hint for tok in ("PHISH", "URL", "LINK", "IMPERS", "ARREST", "SMS", "EXTORT")):
            _add("SWARM_02_PHISHING")
        if "MULE" in category_hint or "NETWORK" in category_hint:
            _add("SWARM_03_MULE_NETWORK")
        if any(tok in category_hint for tok in ("COUNTERFEIT", "FORENSIC", "EVIDENCE", "IMAGE", "AUDIO", "APK")):
            _add("SWARM_04_EVIDENCE_FORENSICS")
        if data or scam_type_code:
            _add("SWARM_05_THREAT_INTEL")

    return keys


def build_citizen_swarm_badges(
    ai_decision: Optional[Dict[str, Any]],
    *,
    scam_type_code: Optional[str] = None,
    report_type: Optional[str] = None,
    case_status: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Returns sanitized plain-language swarm badges safe to expose to citizens."""
    swarm_keys = _infer_swarm_keys(
        ai_decision,
        scam_type_code=scam_type_code,
        report_type=report_type,
    )
    normalized_status = str(case_status or "").lower()
    has_analysis = isinstance(ai_decision, dict) and bool(ai_decision)
    badge_status = (
        "Analysis Completed"
        if has_analysis and normalized_status not in ("submitted",)
        else "Initial Screening Active"
    )

    badges: List[Dict[str, str]] = []
    for sk in swarm_keys:
        meta = SWARM_PUBLIC_CATALOG[sk]
        badges.append(
            {
                "badge_id": meta["badge_id"],
                "label": meta["label"],
                "summary": meta["summary"],
                "status": badge_status,
            }
        )
    return badges


def sanitize_ai_decision_for_citizen(
    ai_decision: Optional[Dict[str, Any]],
    *,
    scam_type_code: Optional[str] = None,
    threat_confidence_score: Optional[float] = None,
    report_type: Optional[str] = None,
    case_status: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Produces a strictly allowlisted citizen-safe AI triage summary containing only
    plain-language guidance, overall threat classification, and sanitized swarm badges.
    """
    raw = ai_decision if isinstance(ai_decision, dict) else {}
    sanitized: Dict[str, Any] = {}

    for key in _CITIZEN_ALLOWED_DECISION_KEYS:
        if key in raw and raw[key] is not None:
            sanitized[key] = raw[key]

    if "threat_class" not in sanitized:
        fallback_threat = (
            raw.get("scam_type_classification")
            or scam_type_code
            or "Pending Classification"
        )
        sanitized["threat_class"] = str(fallback_threat)

    if "confidence" not in sanitized and threat_confidence_score is not None:
        sanitized["confidence"] = float(threat_confidence_score)

    if "raw_explanation" not in sanitized and raw.get("summary"):
        sanitized["raw_explanation"] = str(raw["summary"])

    assigned_swarms = build_citizen_swarm_badges(
        raw,
        scam_type_code=scam_type_code,
        report_type=report_type,
        case_status=case_status,
    )
    sanitized["assigned_swarms"] = assigned_swarms
    sanitized["triage_status"] = (
        "Specialist AI teams have completed initial screening; awaiting official officer assignment."
        if assigned_swarms
        else "Your complaint is registered in the automated triage queue."
    )
    return sanitized
