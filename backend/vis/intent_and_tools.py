"""
DR-VIS Intent Recognition & Role-Aware Typed Narrow Tool Catalog (Phases 8 & 9)
=============================================================================
Enforces deterministic server-side permission checks against both `VOICE_TOOL_CATALOG`
and the caller's resolved `RoleAssistantProfile.approved_tools`.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Optional, Tuple

import httpx

from core.config import settings
from vis.profiles import resolve_profile_for_role
from vis.security import validate_navigation_route

_CASE_NUMBER_RE = re.compile(r"\b((?:DR|AR|CASE)-[A-Z0-9-]{3,32})\b", re.IGNORECASE)
_INR_AMOUNT_RE = re.compile(r"(?:rs\.?|inr|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", re.IGNORECASE)


@dataclass(frozen=True)
class VoiceToolSpec:
    name: str
    action_type: str
    allowed_roles: FrozenSet[str]
    requires_confirmation: bool
    description: str


ALL_AUTHENTICATED_ROLES: FrozenSet[str] = frozenset({
    "citizen",
    "police",
    "cyber_cell",
    "bank_employee",
    "banker",
    "admin",
})
POLICE_AND_ADMIN_ROLES: FrozenSet[str] = frozenset({"police", "cyber_cell", "admin"})
BANK_AND_ADMIN_ROLES: FrozenSet[str] = frozenset({"bank_employee", "banker", "admin"})

VOICE_TOOL_CATALOG: Dict[str, VoiceToolSpec] = {
    "explain_cyber_fraud": VoiceToolSpec(
        name="explain_cyber_fraud",
        action_type="EXPLAIN_GUIDANCE",
        allowed_roles=ALL_AUTHENTICATED_ROLES,
        requires_confirmation=False,
        description="Explain cyber fraud categories, immediate 1930 helpline steps, and next steps.",
    ),
    "explain_evidence_submission": VoiceToolSpec(
        name="explain_evidence_submission",
        action_type="EXPLAIN_EVIDENCE",
        allowed_roles=frozenset({"citizen", "police", "cyber_cell", "admin"}),
        requires_confirmation=False,
        description="Explain how to organize and preserve screenshots, UTRs, URLs, and statements cleanly.",
    ),
    "guide_complaint_workflow": VoiceToolSpec(
        name="guide_complaint_workflow",
        action_type="GUIDE_COMPLAINT",
        allowed_roles=frozenset({"citizen"}),
        requires_confirmation=False,
        description="Walk a citizen step-by-step through required complaint fields and validation.",
    ),
    "navigate_platform": VoiceToolSpec(
        name="navigate_platform",
        action_type="NAVIGATE",
        allowed_roles=ALL_AUTHENTICATED_ROLES,
        requires_confirmation=False,
        description="Navigate to an allowlisted internal platform route permitted for the caller's role.",
    ),
    "get_my_complaint_status": VoiceToolSpec(
        name="get_my_complaint_status",
        action_type="GET_OWN_CASES",
        allowed_roles=ALL_AUTHENTICATED_ROLES,
        requires_confirmation=False,
        description="Retrieve summary status for complaints submitted by the authenticated user.",
    ),
    "get_my_assigned_cases": VoiceToolSpec(
        name="get_my_assigned_cases",
        action_type="GET_ASSIGNED_CASES",
        allowed_roles=POLICE_AND_ADMIN_ROLES,
        requires_confirmation=False,
        description="Retrieve summary list of cases assigned to or submitted by the investigator.",
    ),
    "get_authorized_case_summary": VoiceToolSpec(
        name="get_authorized_case_summary",
        action_type="GET_CASE_SUMMARY",
        allowed_roles=ALL_AUTHENTICATED_ROLES,
        requires_confirmation=False,
        description="Retrieve single case summary enforcing resource-level authorization.",
    ),
    "list_case_evidence_records": VoiceToolSpec(
        name="list_case_evidence_records",
        action_type="LIST_CASE_EVIDENCE",
        allowed_roles=POLICE_AND_ADMIN_ROLES,
        requires_confirmation=False,
        description="List sanitized Evidence Vault artifact metadata for an authorized case.",
    ),
    "identify_missing_evidence": VoiceToolSpec(
        name="identify_missing_evidence",
        action_type="IDENTIFY_MISSING_EVIDENCE",
        allowed_roles=POLICE_AND_ADMIN_ROLES,
        requires_confirmation=False,
        description="Identify missing financial, communication, or digital evidence for an authorized case.",
    ),
    "summarize_case_intelligence": VoiceToolSpec(
        name="summarize_case_intelligence",
        action_type="SUMMARIZE_CASE_INTELLIGENCE",
        allowed_roles=POLICE_AND_ADMIN_ROLES,
        requires_confirmation=False,
        description="Summarize DR-IO findings separating Verified Evidence, Analytical Inference, and Unverified Leads.",
    ),
    "prepare_complaint_submission": VoiceToolSpec(
        name="prepare_complaint_submission",
        action_type="SUBMIT_COMPLAINT_DRAFT",
        allowed_roles=frozenset({"citizen"}),
        requires_confirmation=True,
        description="Stage a structured citizen complaint draft requiring explicit non-voice UI confirmation.",
    ),
    "prepare_investigation_note": VoiceToolSpec(
        name="prepare_investigation_note",
        action_type="PREPARE_INVESTIGATION_NOTE",
        allowed_roles=POLICE_AND_ADMIN_ROLES,
        requires_confirmation=True,
        description="Stage an investigator note for an assigned case requiring explicit UI confirmation.",
    ),
    "review_bank_escalation_status": VoiceToolSpec(
        name="review_bank_escalation_status",
        action_type="REVIEW_BANK_ESCALATIONS",
        allowed_roles=frozenset({"bank_employee", "banker", "police", "cyber_cell", "admin"}),
        requires_confirmation=False,
        description="List permitted banking fraud escalation status summaries.",
    ),
    "review_permitted_transactions": VoiceToolSpec(
        name="review_permitted_transactions",
        action_type="REVIEW_TRANSACTIONS",
        allowed_roles=BANK_AND_ADMIN_ROLES,
        requires_confirmation=False,
        description="Review masked transaction records strictly on financial fraud cases.",
    ),
    "explain_bank_procedures": VoiceToolSpec(
        name="explain_bank_procedures",
        action_type="EXPLAIN_BANK_PROCEDURES",
        allowed_roles=BANK_AND_ADMIN_ROLES,
        requires_confirmation=False,
        description="Explain RBI zero-liability reporting windows and BNSS Sec 94 / 106-107 hold procedures.",
    ),
    "prepare_bank_response_draft": VoiceToolSpec(
        name="prepare_bank_response_draft",
        action_type="PREPARE_BANK_RESPONSE",
        allowed_roles=BANK_AND_ADMIN_ROLES,
        requires_confirmation=True,
        description="Stage a bank nodal fraud response draft requiring explicit UI confirmation.",
    ),
    "request_bank_freeze_action": VoiceToolSpec(
        name="request_bank_freeze_action",
        action_type="REQUEST_BANK_FREEZE",
        allowed_roles=BANK_AND_ADMIN_ROLES,
        requires_confirmation=True,
        description="Stage an institutional account/transaction freeze request requiring institutional authorization.",
    ),
    "get_guardian_system_summary": VoiceToolSpec(
        name="get_guardian_system_summary",
        action_type="GET_GUARDIAN_HEALTH",
        allowed_roles=frozenset({"admin"}),
        requires_confirmation=False,
        description="Summarize Guardian supervisory status, active swarms, and deception incidents.",
    ),
    "get_swarm_status_summary": VoiceToolSpec(
        name="get_swarm_status_summary",
        action_type="GET_SWARM_STATUS",
        allowed_roles=frozenset({"admin"}),
        requires_confirmation=False,
        description="List registered swarm execution modes (ACTIVE, STANDBY, ISOLATED) and health.",
    ),
    "get_operational_summary": VoiceToolSpec(
        name="get_operational_summary",
        action_type="GET_OPERATIONAL_SUMMARY",
        allowed_roles=frozenset({"admin"}),
        requires_confirmation=False,
        description="Generate aggregate operational summary across cases, swarms, escalations, and deception.",
    ),
    "review_security_incidents": VoiceToolSpec(
        name="review_security_incidents",
        action_type="REVIEW_SECURITY_INCIDENTS",
        allowed_roles=frozenset({"admin"}),
        requires_confirmation=False,
        description="Review recent DR-DAE deception security incidents without untrusted payloads.",
    ),
    "list_recent_audit_summary": VoiceToolSpec(
        name="list_recent_audit_summary",
        action_type="LIST_AUDIT_SUMMARY",
        allowed_roles=frozenset({"admin"}),
        requires_confirmation=False,
        description="Summarize recent platform and DR-VIS audit events.",
    ),
    "review_pending_user_approvals": VoiceToolSpec(
        name="review_pending_user_approvals",
        action_type="REVIEW_PENDING_APPROVALS",
        allowed_roles=frozenset({"admin"}),
        requires_confirmation=False,
        description="Read-only count of official accounts awaiting KYC approval on /admin/approvals.",
    ),
}

_NAVIGATION_SYNONYMS: Dict[str, str] = {
    "approvals": "/admin/approvals",
    "kyc": "/admin/approvals",
    "guardian engines": "/admin/guardian/engines",
    "guardian incidents": "/admin/guardian/incidents",
    "guardian": "/admin/guardian",
    "command center": "/admin/command-center",
    "users": "/admin/users",
    "admin": "/admin",
    "transactions": "/banker/transactions",
    "banker": "/banker",
    "bank dashboard": "/banker",
    "workbench": "/workbench",
    "police": "/police",
    "report": "/report",
    "complaint form": "/report",
    "shikayat form": "/report",
    "prevention": "/prevention",
    "scan": "/prevention",
    "personal": "/personal",
    "help": "/help",
    "account": "/account",
    "copilot": "/copilot",
    "voice": "/voice",
    "voice assistant": "/voice",
    "orchestrator": "/workbench/orchestrator",
    "swarms": "/admin/swarms",
    "guardian swarms": "/admin/guardian/swarms",
    "deception": "/admin/deception",
    "evolution": "/admin/evolution",
    "ai upgrades": "/admin/evolution",
    "citizen": "/citizen",
}


def validate_tool_permission(
    *,
    user_role: str,
    tool_name: str,
    arguments: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    """Deterministic server-side RBAC check against `VOICE_TOOL_CATALOG` and RoleAssistantProfile."""
    spec = VOICE_TOOL_CATALOG.get(tool_name)
    if spec is None:
        return False, f"Unknown voice tool '{tool_name}' rejected."

    role_l = str(user_role or "").lower().strip()
    profile = resolve_profile_for_role(role_l)
    if role_l not in spec.allowed_roles or tool_name not in profile.approved_tools:
        return False, f"Tool '{tool_name}' is not authorized for assistant profile '{profile.profile_id}' ({role_l})."

    if tool_name == "navigate_platform":
        target_route = str((arguments or {}).get("route") or "")
        allowed_route, _, reason = validate_navigation_route(role_l, target_route)
        if not allowed_route:
            return False, reason

    return True, ""


def _default_navigation_target(user_role: str, text_low: str) -> str:
    for kw, route in _NAVIGATION_SYNONYMS.items():
        if kw in text_low:
            return route
    role_l = str(user_role or "citizen").lower()
    if role_l == "admin":
        return "/admin"
    if role_l in {"police", "cyber_cell"}:
        return "/workbench"
    if role_l in {"bank_employee", "banker"}:
        return "/banker"
    return "/report"


def recognize_intent(
    text: str,
    language: str,
    user_role: str,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Deterministic multilingual intent recognizer (English, Hindi, Hinglish) covering
    shared foundation intents plus Citizen, Police, Bank, and Admin capabilities.
    Never grants permissions; PermissionValidator verifies the selected tool afterward.
    """
    raw = str(text or "").strip()
    low = raw.lower()
    case_match = _CASE_NUMBER_RE.search(raw)
    ctx_case = str((context or {}).get("case_number") or "").strip().upper()
    case_number = case_match.group(1).upper() if case_match else (ctx_case if _CASE_NUMBER_RE.match(ctx_case) else None)
    amt_match = _INR_AMOUNT_RE.search(raw)
    amount_inr: Optional[float] = None
    if amt_match:
        try:
            amount_inr = float(amt_match.group(1).replace(",", ""))
        except ValueError:
            amount_inr = None

    scam_category = "GENERAL_CYBER_FRAUD"
    if any(k in low or k in raw for k in ("upi", "gpay", "phonepe", "paytm", "यूपीआई", "भुगतान")):
        scam_category = "UPI_FINANCIAL_FRAUD"
    elif any(k in low or k in raw for k in ("phishing", "link", "sms", "otp", "kyc", "फिशिंग")):
        scam_category = "PHISHING_SOCIAL_ENGINEERING"

    # 1. Explicit freeze / banking hold request
    if any(k in low or k in raw for k in ("freeze account", "freeze transaction", "hold account", "khata freeze", "खाता फ्रीज")):
        return {
            "intent_name": "REQUEST_BANK_FREEZE",
            "confidence": 0.91,
            "tool_name": "request_bank_freeze_action",
            "arguments": {"case_number": case_number, "reason": "Institutional freeze escalation review"},
        }

    # 2. Admin operations, swarm health, deception incidents, audit, pending KYC approvals
    if any(k in low or k in raw for k in ("pending approval", "kyc approval", "pending user", "user approval")):
        return {
            "intent_name": "ADMIN_PENDING_APPROVALS",
            "confidence": 0.90,
            "tool_name": "review_pending_user_approvals",
            "arguments": {},
        }
    if any(k in low or k in raw for k in ("security incident", "deception incident", "honeypot", "decoy incident")):
        return {
            "intent_name": "ADMIN_SECURITY_INCIDENTS",
            "confidence": 0.90,
            "tool_name": "review_security_incidents",
            "arguments": {},
        }
    if any(k in low or k in raw for k in ("swarm status", "swarms", "swarm health")):
        return {
            "intent_name": "ADMIN_SWARM_STATUS",
            "confidence": 0.91,
            "tool_name": "get_swarm_status_summary",
            "arguments": {},
        }
    if any(k in low or k in raw for k in ("operational summary", "platform summary", "system summary")):
        return {
            "intent_name": "ADMIN_OPERATIONAL_SUMMARY",
            "confidence": 0.90,
            "tool_name": "get_operational_summary",
            "arguments": {},
        }
    if any(k in low or k in raw for k in ("guardian health", "system health", "audit summary", "audit logs", "गार्डियन")):
        if "audit" in low:
            return {
                "intent_name": "ADMIN_AUDIT_SUMMARY",
                "confidence": 0.90,
                "tool_name": "list_recent_audit_summary",
                "arguments": {},
            }
        return {
            "intent_name": "ADMIN_GUARDIAN_HEALTH",
            "confidence": 0.91,
            "tool_name": "get_guardian_system_summary",
            "arguments": {},
        }

    # 3. Bank Assistant tools
    if any(k in low or k in raw for k in ("bank procedure", "rbi rule", "bnss", "freeze procedure", "zero liability")):
        return {
            "intent_name": "BANK_PROCEDURES",
            "confidence": 0.89,
            "tool_name": "explain_bank_procedures",
            "arguments": {},
        }
    if any(k in low or k in raw for k in ("bank response", "draft response", "prepare bank report")):
        return {
            "intent_name": "PREPARE_BANK_RESPONSE",
            "confidence": 0.88,
            "tool_name": "prepare_bank_response_draft",
            "arguments": {"case_number": case_number, "response_note": raw[:300]},
        }
    if any(k in low or k in raw for k in ("permitted transaction", "fraud transaction", "review transaction", "utr transaction")):
        return {
            "intent_name": "BANK_TRANSACTION_REVIEW",
            "confidence": 0.90,
            "tool_name": "review_permitted_transactions",
            "arguments": {"case_number": case_number},
        }
    if any(k in low or k in raw for k in ("bank escalation", "nodal", "fraud report", "bank reports", "बैंक रिपोर्ट")):
        return {
            "intent_name": "BANK_ESCALATION_REVIEW",
            "confidence": 0.88,
            "tool_name": "review_bank_escalation_status",
            "arguments": {"case_number": case_number},
        }

    # 4. Police & Cyber-Cell Assistant tools
    if any(k in low or k in raw for k in ("investigation note", "add note", "prepare note", "triage note")):
        return {
            "intent_name": "PREPARE_INVESTIGATION_NOTE",
            "confidence": 0.90,
            "tool_name": "prepare_investigation_note",
            "arguments": {"case_number": case_number, "note_text": raw[:400]},
        }
    if any(k in low or k in raw for k in ("missing evidence", "evidence gap", "what evidence is missing")):
        return {
            "intent_name": "MISSING_EVIDENCE_CHECK",
            "confidence": 0.90,
            "tool_name": "identify_missing_evidence",
            "arguments": {"case_number": case_number},
        }
    if any(k in low or k in raw for k in ("evidence record", "list evidence", "show evidence", "chain of custody")):
        return {
            "intent_name": "CASE_EVIDENCE_RECORDS",
            "confidence": 0.89,
            "tool_name": "list_case_evidence_records",
            "arguments": {"case_number": case_number},
        }
    if any(k in low or k in raw for k in ("analytical finding", "investigation summary", "summarize case", "case intelligence", "findings")):
        return {
            "intent_name": "SUMMARIZE_CASE_INTELLIGENCE",
            "confidence": 0.90,
            "tool_name": "summarize_case_intelligence",
            "arguments": {"case_number": case_number},
        }
    if any(k in low or k in raw for k in ("assigned cases", "my assigned", "active cases", "police cases")):
        return {
            "intent_name": "ASSIGNED_CASES_LIST",
            "confidence": 0.89,
            "tool_name": "get_my_assigned_cases",
            "arguments": {},
        }

    # 5. Evidence submission guide (Citizen / Police / Admin)
    if any(k in low or k in raw for k in ("evidence", "screenshot", "saboot", "सबूत", "utr")):
        return {
            "intent_name": "EVIDENCE_SUBMISSION_GUIDE",
            "confidence": 0.88,
            "tool_name": "explain_evidence_submission",
            "arguments": {"language": language},
        }

    # 6. Case lookup by exact Case Number
    if case_number:
        return {
            "intent_name": "CASE_STATUS_LOOKUP",
            "confidence": 0.93,
            "tool_name": "get_authorized_case_summary",
            "arguments": {"case_number": case_number},
        }

    # 7. Own complaint status lookup
    if any(k in low or k in raw for k in ("my complaint", "complaint status", "my case", "mera case", "meri shikayat", "मेरी शिकायत", "स्टेटस")):
        return {
            "intent_name": "MY_COMPLAINT_STATUS",
            "confidence": 0.90,
            "tool_name": "get_my_complaint_status",
            "arguments": {},
        }

    # 8. Navigation request
    if any(k in low or k in raw for k in ("open ", "go to ", "navigate", "take me to", "show page", "kholo", "kholdo", "le chalo", "खोलो", "दिखाओ")):
        route = _default_navigation_target(user_role, low)
        return {
            "intent_name": "PLATFORM_NAVIGATION",
            "confidence": 0.88,
            "tool_name": "navigate_platform",
            "arguments": {"route": route},
        }

    # 9. Complaint registration walkthrough vs explicit submission preparation
    if any(k in low or k in raw for k in ("submit complaint", "file complaint", "register complaint", "shikayat darj", "report scam", "दर्ज")):
        return {
            "intent_name": "PREPARE_COMPLAINT_SUBMISSION",
            "confidence": 0.90,
            "tool_name": "prepare_complaint_submission",
            "arguments": {
                "scam_category": scam_category,
                "scam_text": raw[:500],
                "estimated_loss_inr": amount_inr,
            },
        }
    if any(k in low or k in raw for k in ("guide me", "how to report", "complaint form", "help report", "kaise darj", "कैसे दर्ज")) or re.search(r"\bform\b", low):
        return {
            "intent_name": "GUIDE_COMPLAINT_WORKFLOW",
            "confidence": 0.88,
            "tool_name": "guide_complaint_workflow",
            "arguments": {"scam_category": scam_category, "estimated_loss_inr": amount_inr, "language": language},
        }

    # 10. Explicit cyber-fraud/UPI guidance keywords (preserve deterministic 1930 guidance)
    if any(k in low or k in raw for k in ("upi", "scam", "fraud", "phishing", "1930", "madad", "bachao", "thagi", "dhokha", "cyber")):
        return {
            "intent_name": "CYBER_FRAUD_GUIDANCE",
            "confidence": 0.88,
            "tool_name": "explain_cyber_fraud",
            "arguments": {"scam_category": scam_category, "language": language},
            "fallback_match": False,
        }

    # 11. Unmatched generic query (eligible for safe Groq structured fallback if configured)
    return {
        "intent_name": "CYBER_FRAUD_GUIDANCE",
        "confidence": 0.72,
        "tool_name": "explain_cyber_fraud",
        "arguments": {"scam_category": scam_category, "language": language},
        "fallback_match": True,
    }


def _strip_thinking_and_extract_json(raw_text: str) -> Optional[Dict[str, Any]]:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", str(raw_text or ""), flags=re.DOTALL).strip()
    if "<think>" in cleaned:
        cleaned = re.sub(r"<think>[\s\S]*$", "", cleaned, flags=re.DOTALL).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(cleaned[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


async def classify_intent_llm_fallback(
    *,
    text: str,
    language: str,
    user_role: str,
    context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Optional bounded Groq structured fallback when static keyword rules miss natural phrasing.
    Never grants extra permissions; any returned tool/route is still checked by validate_tool_permission().
    """
    api_key = getattr(settings, "GROQ_API_KEY", None)
    if not api_key or os.environ.get("PYTEST_CURRENT_TEST"):
        return None

    role_l = str(user_role or "citizen").lower().strip()
    profile = resolve_profile_for_role(role_l)
    permitted_tools = [
        f"{spec.name}: {spec.description}"
        for spec in VOICE_TOOL_CATALOG.values()
        if role_l in spec.allowed_roles and spec.name in profile.approved_tools
    ]
    current_route = str((context or {}).get("current_route") or "")[:120]
    ctx_case = str((context or {}).get("case_number") or "")[:48]

    sys_prompt = (
        "You are DR-VIS Intent Router for Digital Rakshak cyber defense platform.\n"
        f"Caller role: {role_l} ({profile.profile_id}). Current page: {current_route or 'unknown'}. Current case: {ctx_case or 'none'}.\n"
        f"Language preference: {language} (respond concisely in this language: en, hi, or hi-Latn).\n"
        "Allowed tools ONLY:\n- " + "\n- ".join(permitted_tools) + "\n\n"
        "Respond strictly with JSON object:\n"
        '{"tool_name": "<exact allowed tool name or null>", "route": "<optional internal /path if navigating>", "case_number": "<optional case ref>", "reply": "<concise 1-2 sentence helpful answer if tool_name is null>"}\n'
        "Never invent tools not in the list and never leak PII."
    )

    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": "qwen/qwen3.8-27b",
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": str(text or "")[:800]},
                    ],
                    "temperature": 0.1,
                    "max_tokens": 220,
                },
            )
            if resp.status_code != 200:
                return None
            content = resp.json().get("choices", [{}])[0].get("message", {}).get("content", "")
            parsed = _strip_thinking_and_extract_json(content)
            if not parsed:
                return None

            tool_name = parsed.get("tool_name")
            if isinstance(tool_name, str) and tool_name in VOICE_TOOL_CATALOG:
                args: Dict[str, Any] = {}
                if parsed.get("route") and tool_name == "navigate_platform":
                    args["route"] = str(parsed["route"])
                if parsed.get("case_number"):
                    args["case_number"] = str(parsed["case_number"]).upper()
                elif ctx_case:
                    args["case_number"] = ctx_case
                return {
                    "intent_name": f"AI_{tool_name.upper()}",
                    "confidence": 0.82,
                    "tool_name": tool_name,
                    "arguments": args,
                }

            reply = str(parsed.get("reply") or "").strip()
            if reply:
                return {
                    "intent_name": "CONVERSATIONAL_GUIDANCE",
                    "confidence": 0.80,
                    "tool_name": "explain_cyber_fraud",
                    "arguments": {"custom_reply": reply[:600], "current_route": current_route},
                }
            return None
    except Exception:
        return None
