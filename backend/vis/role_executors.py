"""
DR-VIS Role-Specialised Tool Executors & Confirmed Action Handlers (Phase 9)
==========================================================================
Keeps `vis/orchestrator.py` concise while enforcing:
  - Strict resource authorization via `can_user_access_case` and `is_financial_case`
  - Parameterized ORM queries only (zero arbitrary SQL)
  - Separation of Verified Evidence vs Analytical Inference vs Unverified Intelligence
  - Non-voice UI confirmation required before complaint creation, note appends, or freeze staging
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.case_access import can_user_access_case, is_financial_case
from domain.models.audit_event import AuditEvent
from domain.models.bank import BankEscalation, FinancialTransaction
from domain.models.case import Case, CasePriority, CaseStatus
from domain.models.deception import DeceptionIncident
from domain.models.evidence import Evidence
from domain.models.registry import InvestigationReport, PlatformOutboxEvent, SwarmDefinition
from domain.models.user import User
from domain.models.voice import VoiceAction, VoiceAuditEvent, VoiceSession
from vis.security import mask_sensitive_for_speech, sanitize_dict_for_audit


def _enum_str(val: Any) -> str:
    return val.value if hasattr(val, "value") else str(val or "")


async def execute_role_tool(
    db: AsyncSession,
    *,
    session: VoiceSession,
    user: User,
    tool_name: str,
    arguments: Dict[str, Any],
    language: str,
    localized_fn: Any,
) -> Tuple[str, Dict[str, Any], Optional[str], Optional[str], Optional[str], str]:
    """
    Executes read-only, guidance, or navigation tools strictly within the caller's
    role & resource boundaries.
    """
    role_l = str(getattr(user, "role", "citizen") or "citizen").lower()

    # ── Shared & Citizen Tools ────────────────────────────────────────────────
    if tool_name == "explain_cyber_fraud":
        if arguments.get("custom_reply"):
            return (
                str(arguments["custom_reply"])[:600],
                {"context_route": str(arguments.get("current_route") or "")[:120], "helpline": "1930"},
                None,
                None,
                None,
                "EXECUTED",
            )
        cat = str(arguments.get("scam_category") or "GENERAL_CYBER_FRAUD")
        msg_key = "guide_upi" if "UPI" in cat else "guide_general"
        return localized_fn(language, msg_key), {"scam_category": cat, "helpline": "1930"}, None, None, None, "EXECUTED"

    if tool_name == "explain_evidence_submission":
        msg = (
            "Preserve original payment screenshots, 12-digit UTR numbers, bank SMS debit alerts, and phishing URLs. "
            "Upload unedited files on Digital Rakshak so cryptographic integrity hashes remain verifiable."
        )
        if language == "hi":
            msg = "मूल भुगतान स्क्रीनशॉट, 12-अंक का यूटीआर नंबर, बैंक एसएमएस और संदिग्ध लिंक सुरक्षित रखें और अपलोड करें।"
        elif language == "hi-Latn":
            msg = "Original payment screenshot, 12-digit UTR number, bank SMS alert aur suspicious link save karke upload karein."
        return msg, {"recommended_artifacts": ["UTR_NUMBER", "PAYMENT_SCREENSHOT", "BANK_SMS", "PHISHING_URL"]}, None, None, None, "EXECUTED"

    if tool_name == "guide_complaint_workflow":
        ctx = dict(session.context_state or {})
        draft = dict(ctx.get("complaint_draft") or {})
        if arguments.get("scam_category"):
            draft["scam_category"] = arguments["scam_category"]
        if arguments.get("estimated_loss_inr") is not None:
            draft["estimated_loss_inr"] = arguments["estimated_loss_inr"]
        ctx["complaint_draft"] = draft
        session.context_state = ctx

        required = ["scam_category", "scam_text"]
        missing = [f for f in required if not draft.get(f)]
        text = (
            f"Complaint workflow opened (/report). Collected: {', '.join(draft.keys()) or 'none'}. "
            f"Still needed before explicit confirmation: {', '.join(missing) or 'ready to confirm'}."
        )
        return (
            text,
            {"draft_fields": draft, "missing_fields": missing, "workflow_route": "/report"},
            "COMPLAINT_DRAFT",
            "citizen_workflow",
            "/report",
            "EXECUTED",
        )

    if tool_name == "navigate_platform":
        route = str(arguments.get("route") or "/help")
        return f"Opening authorized route {route}.", {"navigated_to": route}, "NAVIGATION_ROUTE", route, route, "EXECUTED"

    if tool_name == "get_my_complaint_status":
        rows = (
            await db.execute(select(Case).where(Case.submitted_by == user.id).order_by(desc(Case.created_at)).limit(5))
        ).scalars().all()
        summaries = [
            {
                "case_number": c.case_number,
                "status": _enum_str(c.status),
                "priority": _enum_str(c.priority),
                "scam_type_code": c.scam_type_code,
            }
            for c in rows
        ]
        if not summaries:
            return "You have no submitted complaints recorded yet.", {"cases": []}, "CASE", None, None, "EXECUTED"
        latest = summaries[0]
        return (
            f"Found {len(summaries)} complaint(s). Latest case {latest['case_number']} is {latest['status']} ({latest['priority']} priority).",
            {"cases": summaries},
            "CASE",
            latest["case_number"],
            None,
            "EXECUTED",
        )

    # ── Police & Case Authorization Tools ─────────────────────────────────────
    if tool_name == "get_my_assigned_cases":
        rows = (
            await db.execute(
                select(Case)
                .where((Case.assigned_to == user.id) | (Case.submitted_by == user.id))
                .order_by(desc(Case.created_at))
                .limit(10)
            )
        ).scalars().all()
        items = [
            {
                "case_number": c.case_number,
                "status": _enum_str(c.status),
                "priority": _enum_str(c.priority),
                "scam_type_code": c.scam_type_code,
            }
            for c in rows
        ]
        return f"Retrieved {len(items)} authorized case(s).", {"cases": items}, "CASE_LIST", "assigned", None, "EXECUTED"

    if tool_name in {"get_authorized_case_summary", "list_case_evidence_records", "identify_missing_evidence", "summarize_case_intelligence"}:
        cnum = str(arguments.get("case_number") or "").upper()
        if not cnum:
            return "Please specify a valid case number (e.g., DR-2026-0001).", {"error": "MISSING_CASE_NUMBER"}, "CASE", None, None, "EXECUTED"

        case_obj = (await db.execute(select(Case).where(Case.case_number == cnum))).scalar_one_or_none()
        if case_obj is None:
            return localized_fn(language, "case_not_found"), {"case_number": cnum, "found": False}, "CASE", cnum, None, "EXECUTED"

        allowed, reason = can_user_access_case(case_obj, user, allow_unassigned_intake=True)
        if not allowed:
            return localized_fn(language, "case_denied"), {"case_number": cnum, "error": reason}, "CASE", cnum, None, "DENIED_RBAC"

        if tool_name == "get_authorized_case_summary":
            summary = {
                "case_number": case_obj.case_number,
                "status": _enum_str(case_obj.status),
                "priority": _enum_str(case_obj.priority),
                "scam_type_code": case_obj.scam_type_code,
                "threat_confidence_score": case_obj.threat_confidence_score,
            }
            return (
                f"Case {case_obj.case_number} is currently {summary['status']} with {summary['priority']} priority.",
                summary,
                "CASE",
                str(case_obj.id),
                None,
                "EXECUTED",
            )

        ev_rows = (
            await db.execute(select(Evidence).where(Evidence.case_id == case_obj.id).order_by(desc(Evidence.created_at)).limit(20))
        ).scalars().all()

        if tool_name == "list_case_evidence_records":
            ev_items = [
                {
                    "id": str(ev.id),
                    "evidence_type": str(ev.evidence_type),
                    "integrity_status": str(ev.integrity_status or "PENDING"),
                    "sha256_prefix": (ev.sha256 or ev.file_hash_sha256 or "")[:16],
                    "source": ev.source,
                }
                for ev in ev_rows
            ]
            nav = f"/workbench/workspace/{case_obj.case_number}" if role_l in {"police", "cyber_cell", "admin"} else None
            return (
                f"Case {case_obj.case_number} has {len(ev_items)} evidence record(s) with integrity metadata.",
                {"case_number": case_obj.case_number, "evidence_count": len(ev_items), "records": ev_items},
                "EVIDENCE_LIST",
                str(case_obj.id),
                nav,
                "EXECUTED",
            )

        rep = (
            await db.execute(
                select(InvestigationReport).where(InvestigationReport.case_id == case_obj.id).order_by(desc(InvestigationReport.created_at)).limit(1)
            )
        ).scalar_one_or_none()

        if tool_name == "identify_missing_evidence":
            present_types = {str(ev.evidence_type).lower() for ev in ev_rows}
            expected = {"transaction_receipt", "screenshot", "sms", "url"}
            missing = sorted(expected - present_types)
            report_missing = list(getattr(rep, "missing_information", None) or [])
            return (
                f"Case {case_obj.case_number}: missing standard artifacts ({', '.join(missing) or 'none'}). Review recommended gaps.",
                {
                    "case_number": case_obj.case_number,
                    "present_evidence_types": sorted(present_types),
                    "missing_artifact_types": missing,
                    "report_missing_information": report_missing,
                },
                "MISSING_EVIDENCE",
                str(case_obj.id),
                None,
                "EXECUTED",
            )

        # summarize_case_intelligence: strictly distinguish Verified vs Inferred vs Unverified
        verified = list(getattr(rep, "verified_findings", None) or [])
        inferred = list(getattr(rep, "analytical_inferences", None) or [])
        unverified = list(getattr(rep, "unverified_intelligence", None) or [])
        return (
            f"Case {case_obj.case_number} intelligence: {len(verified)} verified finding(s), "
            f"{len(inferred)} analytical inference(s), and {len(unverified)} unverified lead(s).",
            {
                "case_number": case_obj.case_number,
                "verified_findings": verified,
                "analytical_inferences": inferred,
                "unverified_intelligence": unverified,
                "human_review_status": getattr(rep, "human_review_status", "PENDING_REVIEW") if rep else "NO_REPORT_YET",
            },
            "INVESTIGATION_INTELLIGENCE",
            str(case_obj.id),
            None,
            "EXECUTED",
        )

    # ── Bank Assistant Tools ──────────────────────────────────────────────────
    if tool_name == "explain_bank_procedures":
        return (
            "Banking fraud workflow distinguishes Informational Alerts, BNSS Sec 94 record summons, and Sec 106/107 statutory freeze orders. "
            "Voice interactions can prepare drafts or stage holds, while actual freezes always require institutional authorization.",
            {
                "stages": ["INFORMATIONAL_ALERT", "RECORD_REQUEST_BNSS_94", "PROTECTIVE_HOLD_REQUEST", "STATUTORY_FREEZE_ORDER"],
                "auto_freeze_permitted": False,
            },
            "BANK_PROCEDURE",
            None,
            "/banker",
            "EXECUTED",
        )

    if tool_name == "review_bank_escalation_status":
        stmt = select(BankEscalation).order_by(desc(BankEscalation.created_at)).limit(5)
        if role_l in {"police", "cyber_cell"}:
            stmt = (
                select(BankEscalation)
                .join(Case, BankEscalation.case_id == Case.id)
                .where((Case.assigned_to == user.id) | (Case.submitted_by == user.id))
                .order_by(desc(BankEscalation.created_at))
                .limit(5)
            )
        rows = (await db.execute(stmt)).scalars().all()
        items = [
            {
                "alert_reference": r.alert_reference,
                "status": str(r.status),
                "instruction_category": str(r.instruction_category),
                "priority": r.priority,
            }
            for r in rows
        ]
        return f"Retrieved {len(items)} banking escalation record(s).", {"escalations": items}, "BANK_ESCALATION", None, None, "EXECUTED"

    if tool_name == "review_permitted_transactions":
        cnum = str(arguments.get("case_number") or "").upper()
        stmt = (
            select(FinancialTransaction, Case)
            .join(Case, FinancialTransaction.case_id == Case.id)
            .order_by(desc(FinancialTransaction.created_at))
            .limit(10)
        )
        if cnum:
            stmt = stmt.where(Case.case_number == cnum)
        pairs = (await db.execute(stmt)).all()
        txns: List[Dict[str, Any]] = []
        for txn, c_obj in pairs:
            if not is_financial_case(c_obj):
                continue
            txns.append({
                "case_number": c_obj.case_number,
                "payment_rail": txn.payment_rail,
                "amount": float(txn.amount or 0),
                "amount_under_lien": float(txn.amount_under_lien or 0),
                "amount_frozen": float(txn.amount_frozen or 0),
                "verification_status": str(txn.verification_status),
                "remitter_masked": mask_sensitive_for_speech(txn.remitter_account_masked or txn.remitter_vpa or ""),
                "beneficiary_masked": mask_sensitive_for_speech(txn.beneficiary_account_masked or txn.beneficiary_vpa or ""),
            })
        if cnum and not txns:
            return "No permitted financial transactions found for that case.", {"case_number": cnum, "transactions": []}, "FINANCIAL_TRANSACTION", cnum, None, "EXECUTED"
        return f"Retrieved {len(txns)} permitted financial transaction summary record(s).", {"transactions": txns}, "FINANCIAL_TRANSACTION", cnum or None, "/banker/transactions", "EXECUTED"

    # ── Admin Assistant Tools (STRICTLY role == 'admin') ──────────────────────
    if role_l == "admin":
        if tool_name == "get_guardian_system_summary":
            total_sw = int((await db.execute(select(func.count(SwarmDefinition.id)))).scalar() or 0)
            active_sw = int((await db.execute(select(func.count(SwarmDefinition.id)).where(SwarmDefinition.execution_mode == "ACTIVE"))).scalar() or 0)
            open_dae = int(
                (await db.execute(select(func.count(DeceptionIncident.id)).where(DeceptionIncident.status.in_(["DETECTED", "ANALYZED", "ESCALATED"])))).scalar() or 0
            )
            return (
                f"Guardian & swarm summary: {active_sw} of {total_sw} swarms active, {open_dae} open deception incident(s).",
                {"swarms_total": total_sw, "swarms_active": active_sw, "open_deception_incidents": open_dae},
                "GUARDIAN_SYSTEM",
                "platform",
                "/admin/guardian",
                "EXECUTED",
            )

        if tool_name == "get_swarm_status_summary":
            sw_rows = (await db.execute(select(SwarmDefinition).order_by(SwarmDefinition.swarm_key))).scalars().all()
            items = [
                {
                    "swarm_key": s.swarm_key,
                    "category": s.category,
                    "execution_mode": s.execution_mode,
                    "current_version": s.current_version,
                }
                for s in sw_rows
            ]
            return f"Swarm registry reports {len(items)} registered swarm(s).", {"swarms": items}, "SWARM_REGISTRY", "all", "/admin/swarms", "EXECUTED"

        if tool_name == "get_operational_summary":
            c_cnt = int((await db.execute(select(func.count(Case.id)))).scalar() or 0)
            sw_cnt = int((await db.execute(select(func.count(SwarmDefinition.id)))).scalar() or 0)
            esc_cnt = int((await db.execute(select(func.count(BankEscalation.id)))).scalar() or 0)
            dae_cnt = int((await db.execute(select(func.count(DeceptionIncident.id)))).scalar() or 0)
            return (
                f"Operational summary: {c_cnt} case(s), {sw_cnt} swarm(s), {esc_cnt} bank escalation(s), {dae_cnt} deception incident(s).",
                {"cases_total": c_cnt, "swarms_total": sw_cnt, "bank_escalations_total": esc_cnt, "deception_incidents_total": dae_cnt},
                "OPERATIONAL_SUMMARY",
                "platform",
                "/admin",
                "EXECUTED",
            )

        if tool_name == "review_security_incidents":
            inc_rows = (await db.execute(select(DeceptionIncident).order_by(desc(DeceptionIncident.detected_at)).limit(5))).scalars().all()
            items = [
                {
                    "incident_code": i.incident_code,
                    "threat_category": i.threat_category,
                    "severity": i.severity,
                    "status": i.status,
                    "guardian_notified": bool(i.guardian_notified),
                }
                for i in inc_rows
            ]
            return f"Found {len(items)} recent deception security incident(s).", {"incidents": items}, "DECEPTION_INCIDENT", None, "/admin/guardian/incidents", "EXECUTED"

        if tool_name == "list_recent_audit_summary":
            total_audits = int((await db.execute(select(func.count(AuditEvent.id)))).scalar() or 0)
            total_voice = int((await db.execute(select(func.count(VoiceAuditEvent.id)))).scalar() or 0)
            return (
                f"Audit status: {total_audits} platform audit events and {total_voice} voice audit records.",
                {"platform_audit_events": total_audits, "voice_audit_events": total_voice},
                "AUDIT_LOG",
                "platform",
                None,
                "EXECUTED",
            )

        if tool_name == "review_pending_user_approvals":
            pending_users = (
                await db.execute(
                    select(User).where(User.is_approved == False, User.is_active == True).order_by(desc(User.created_at)).limit(10)
                )
            ).scalars().all()
            items = [{"role": u.role, "email_masked": mask_sensitive_for_speech(u.email), "state": u.state} for u in pending_users]
            return (
                f"There are {len(items)} official account(s) awaiting admin approval on /admin/approvals.",
                {"pending_count": len(items), "pending_accounts": items, "autonomous_approval_permitted": False},
                "USER_APPROVAL_QUEUE",
                "approvals",
                "/admin/approvals",
                "EXECUTED",
            )

    return localized_fn(language, "rbac_denied"), {"error": "UNSUPPORTED_OR_DENIED"}, None, None, None, "DENIED_RBAC"


async def execute_confirmed_role_action(
    db: AsyncSession,
    *,
    action: VoiceAction,
    user: User,
) -> Dict[str, Any]:
    """
    Executes explicitly UI-confirmed consequential actions safely within backend authorization.
    Never modifies permissions/roles or runs direct banking freezes.
    """
    now_utc = datetime.now(timezone.utc)
    args = dict(action.arguments_sanitized or {})
    role_l = str(getattr(user, "role", "citizen") or "citizen").lower()
    corr = f"vis-{action.id}"

    if action.tool_name == "request_bank_freeze_action":
        action.status = "EXECUTED"
        action.executed_at = now_utc
        action.result_summary = {
            "workflow_state": "STAGED_FOR_INSTITUTIONAL_FREEZE_APPROVAL",
            "direct_account_freeze_executed": False,
            "requires_senior_institutional_signoff": True,
            "case_number": args.get("case_number"),
        }
        db.add(PlatformOutboxEvent(
            id=uuid.uuid4(),
            event_type="voice.bank_freeze.staged",
            aggregate_type="VOICE_ACTION",
            aggregate_id=action.id,
            correlation_id=corr,
            stream_name="dr:voice:events",
            payload={"action_id": str(action.id), "actor_role": role_l, "case_number": args.get("case_number")},
            status="PENDING",
        ))
        return action.result_summary

    if action.tool_name == "prepare_bank_response_draft":
        action.status = "EXECUTED"
        action.executed_at = now_utc
        action.result_summary = {
            "workflow_state": "BANK_RESPONSE_DRAFT_STAGED",
            "case_number": args.get("case_number"),
        }
        db.add(PlatformOutboxEvent(
            id=uuid.uuid4(),
            event_type="voice.bank_response.staged",
            aggregate_type="VOICE_ACTION",
            aggregate_id=action.id,
            correlation_id=corr,
            stream_name="dr:voice:events",
            payload={"action_id": str(action.id), "case_number": args.get("case_number")},
            status="PENDING",
        ))
        return action.result_summary

    if action.tool_name == "prepare_investigation_note":
        cnum = str(args.get("case_number") or "").upper()
        note_text = mask_sensitive_for_speech(str(args.get("note_text") or "").strip())
        if not cnum or not note_text:
            raise ValueError("Case number and note text are required to commit an investigation note.")
        case_obj = (await db.execute(select(Case).where(Case.case_number == cnum))).scalar_one_or_none()
        if case_obj is None:
            raise LookupError(f"Case '{cnum}' not found.")
        allowed, reason = can_user_access_case(case_obj, user, allow_unassigned_intake=False)
        if not allowed:
            raise PermissionError(reason)

        stamp = now_utc.strftime("%Y-%m-%d %H:%MZ")
        entry = f"[DR-VIS Note {stamp} | {role_l}] {note_text}"
        case_obj.triage_notes = f"{case_obj.triage_notes}\n{entry}".strip() if case_obj.triage_notes else entry
        action.status = "EXECUTED"
        action.executed_at = now_utc
        action.result_summary = {"workflow_state": "INVESTIGATION_NOTE_APPENDED", "case_number": cnum}
        db.add(PlatformOutboxEvent(
            id=uuid.uuid4(),
            event_type="voice.investigation_note.appended",
            aggregate_type="CASE",
            aggregate_id=case_obj.id,
            correlation_id=corr,
            stream_name="dr:voice:events",
            payload={"case_number": cnum, "action_id": str(action.id)},
            status="PENDING",
        ))
        return action.result_summary

    # Citizen complaint submission confirmed via UI button
    scam_text = str(args.get("scam_text") or "").strip()
    scam_cat = str(args.get("scam_category") or "GENERAL_CYBER_FRAUD")
    if len(scam_text) >= 10 and role_l == "citizen":
        city_val = str(args.get("city") or "").strip() or None
        state_val = str(args.get("state") or "").strip() or None
        lat_val = args.get("latitude")
        lng_val = args.get("longitude")
        try:
            lat_f = float(lat_val) if lat_val is not None else None
            lng_f = float(lng_val) if lng_val is not None else None
        except (TypeError, ValueError):
            lat_f, lng_f = None, None

        new_case = Case(
            id=uuid.uuid4(),
            case_number=f"DR-VIS-{uuid.uuid4().hex[:6].upper()}",
            submitted_by=user.id,
            scam_text=mask_sensitive_for_speech(scam_text),
            scam_type_code="FIN-PAY-UPI" if "UPI" in scam_cat else "CYBER-GENERAL",
            status=CaseStatus.submitted,
            priority=CasePriority.high if "UPI" in scam_cat else CasePriority.medium,
            estimated_loss_inr=args.get("estimated_loss_inr"),
            city=city_val,
            state=state_val,
            latitude=lat_f,
            longitude=lng_f,
        )
        db.add(new_case)
        await db.commit()
        await db.refresh(new_case)

        from api.v1.cases import analyze_case_with_drio
        from domain.services.citizen_triage_projector import build_citizen_swarm_badges

        ai_decision: Dict[str, Any] = {}
        try:
            ai_decision = await analyze_case_with_drio(
                db,
                case=new_case,
                scam_text=new_case.scam_text,
                ai_mode="hybrid",
                report_type="voice_report",
                city=city_val,
                latitude=lat_f,
                longitude=lng_f,
                intake_channel="voice_vis",
                submitted_by_user_id=str(user.id),
            ) or {}
        except Exception:
            ai_decision = {}

        case_status_val = new_case.status.value if hasattr(new_case.status, "value") else str(new_case.status)
        assigned_swarms = build_citizen_swarm_badges(
            ai_decision,
            scam_type_code=new_case.scam_type_code,
            report_type="voice_report",
            case_status=case_status_val,
        )

        db.add(PlatformOutboxEvent(
            id=uuid.uuid4(),
            event_type="voice.complaint.submitted",
            aggregate_type="CASE",
            aggregate_id=new_case.id,
            correlation_id=corr,
            stream_name="dr:voice:events",
            payload={
                "case_number": new_case.case_number,
                "action_id": str(action.id),
                "status": case_status_val,
                "intake_channel": "voice_vis",
            },
            status="PENDING",
        ))
        action.status = "EXECUTED"
        action.executed_at = now_utc
        action.result_summary = sanitize_dict_for_audit({
            "workflow_state": "COMPLAINT_SUBMITTED",
            "case_number": new_case.case_number,
            "case_status": case_status_val,
            "navigation_route": "/citizen",
            "scam_category": new_case.scam_type_code or scam_cat,
            "assigned_swarms": assigned_swarms,
        })
        return action.result_summary

    action.status = "EXECUTED"
    action.executed_at = now_utc
    action.result_summary = {
        "workflow_state": "CONFIRMED_COMPLAINT_WORKFLOW_READY",
        "navigation_route": action.navigation_route or "/report",
        "scam_category": scam_cat,
    }
    return sanitize_dict_for_audit(action.result_summary)
