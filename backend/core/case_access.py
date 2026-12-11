"""
Centralized Case, Evidence & Institutional Resource Access Policy
==================================================================
Enforces consistent object-level authorization (BOLA prevention) across
cases, Evidence Vault artifacts, Neo4j CTI graphs, and linked banking records.
"""

from __future__ import annotations

import inspect
import logging
import uuid
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from domain.models.audit_event import AuditEvent
from domain.models.user import User

logger = logging.getLogger(__name__)

FINANCIAL_SCAM_KEYWORDS = (
    "FIN",
    "BANK",
    "UPI",
    "PAY",
    "CARD",
    "LOAN",
    "INVEST",
    "CRYPTO",
    "MULE",
    "FRAUD",
    "TXN",
)

INVESTIGATOR_ROLES = {"police", "cyber_cell"}
BANK_ROLES = {"banker", "bank_employee"}


def is_financial_case(case: Any) -> bool:
    """Returns True if the case classification relates to financial/banking fraud."""
    scam_code = (getattr(case, "scam_type_code", None) or "").upper()
    return any(kw in scam_code for kw in FINANCIAL_SCAM_KEYWORDS)


def can_user_access_case(
    case: Any,
    user: User,
    *,
    allow_unassigned_intake: bool = True,
) -> Tuple[bool, str]:
    """
    Deterministic resource-level RBAC policy for accessing a specific Case.

    Rules:
    - `admin`: Global administrative oversight (always audited at call sites).
    - `police` / `cyber_cell`: Authorized only if:
        * The officer is explicitly assigned (`case.assigned_to == user.id`), OR
        * The officer submitted the case (`case.submitted_by == user.id`), OR
        * `case.assigned_to is None`, `allow_unassigned_intake=True`, case is still
          in intake (`submitted` / `under_review` / `escalated`), and for `police`
          jurisdiction state matches when both officer and case specify a state.
      Once assigned to a specific investigator, other officers are strictly denied.
    - `banker` / `bank_employee`: Restricted strictly to financial scam cases.
    - `citizen`: Restricted strictly to cases submitted by `user.id`.
    """
    if not user or not case:
        return False, "Authentication and target case are required."

    role = (getattr(user, "role", None) or "").lower()
    user_id_str = str(user.id)

    if role == "admin":
        return True, ""

    if role in INVESTIGATOR_ROLES:
        submitted_by = getattr(case, "submitted_by", None)
        if submitted_by is not None and str(submitted_by) == user_id_str:
            return True, ""

        assigned_to = getattr(case, "assigned_to", None)
        if assigned_to is not None:
            if str(assigned_to) == user_id_str:
                return True, ""
            return False, "Access Denied: Case is assigned to another investigator."

        if not allow_unassigned_intake:
            return False, "Access Denied: Case must be assigned to you to perform this action."

        raw_status = getattr(case, "status", None)
        status_val = raw_status.value if hasattr(raw_status, "value") else str(raw_status or "")
        if status_val and status_val.lower() not in ("submitted", "under_review", "escalated"):
            return False, "Access Denied: Unassigned access is limited to intake queue cases."

        if role == "police":
            officer_state = (getattr(user, "state", None) or "").strip().lower()
            case_state = (getattr(case, "state", None) or "").strip().lower()
            if officer_state and case_state and officer_state != case_state:
                return False, "Access Denied: Case lies outside your station jurisdiction."

        return True, ""

    if role in BANK_ROLES:
        if is_financial_case(case):
            return True, ""
        return (
            False,
            "Access Denied: Bank officers are only authorized to access financial fraud investigations.",
        )

    if role == "citizen":
        submitted_by = getattr(case, "submitted_by", None)
        if submitted_by is not None and str(submitted_by) == user_id_str:
            return True, ""
        return False, "Not authorized to access this case."

    return False, "Not authorized to access this case."


async def record_audit_event_safe(
    db: Optional[AsyncSession],
    *,
    actor: Optional[User],
    action: str,
    resource_type: str,
    resource_id: Any,
    metadata_json: Optional[Dict[str, Any]] = None,
    commit: bool = False,
) -> None:
    """
    Appends an AuditEvent without breaking unit tests using mock AsyncSessions.
    """
    if db is None:
        return
    try:
        actor_id: Optional[uuid.UUID] = getattr(actor, "id", None) if actor else None
        event = AuditEvent(
            actor_id=actor_id,
            actor_role=getattr(actor, "role", None) if actor else "system",
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            metadata_json=metadata_json or {},
        )
        add_result = db.add(event)
        if inspect.isawaitable(add_result):
            await add_result
        if commit:
            await db.commit()
    except Exception as exc:
        logger.debug("AuditEvent recording skipped/deferred (%s): %s", action, exc)
