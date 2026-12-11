"""
DR-VIS Shared Voice Orchestration Service (Phases 8 & 9)
========================================================
Executes the unified pipeline across Citizen, Police, Bank, and Admin assistants:
  User -> Auth Session & Server Role -> Prompt Injection Guard -> Language Detection
  -> Intent Recognition -> Deterministic RBAC / Tool Validation
  -> Role-Scoped Execution (or Explicit UI Confirmation Gate) -> Spoken PII Masking -> Audit
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.case_access import record_audit_event_safe
from domain.models.user import User
from domain.models.voice import (
    ConversationTurn,
    VoiceAction,
    VoiceActionApproval,
    VoiceAuditEvent,
    VoiceSession,
)
from vis.intent_and_tools import (
    VOICE_TOOL_CATALOG,
    classify_intent_llm_fallback,
    recognize_intent,
    validate_tool_permission,
)
from vis.language_tts import TTSService, detect_language, normalize_language_code
from vis.profiles import resolve_profile_for_role
from vis.role_executors import execute_confirmed_role_action, execute_role_tool
from vis.security import (
    NON_VOICE_CONFIRMATION_CHANNELS,
    check_voice_prompt_injection,
    mask_sensitive_for_speech,
    sanitize_dict_for_audit,
)

_LOCALIZED_MESSAGES = {
    "en": {
        "injection_blocked": "I cannot process instructions attempting to override security policies, permissions, or system roles.",
        "rbac_denied": "Access denied: your account role is not authorized to perform that operation.",
        "case_denied": "Access denied: you are not authorized to access that case record.",
        "case_not_found": "No matching case record was found.",
        "confirm_complaint": "I prepared a complaint draft for category {cat}. Please review and click Confirm in the interface to submit.",
        "confirm_freeze": "Freeze requests require institutional authorization and explicit UI confirmation. Please review and approve via the confirmation control.",
        "confirm_note": "Investigator note staged for case {cnum}. Please click Confirm in the UI to append it to case notes.",
        "confirm_bank_draft": "Bank response draft staged. Please click Confirm in the UI to save.",
        "guide_upi": "For UPI or payment fraud: call 1930 immediately, report at cybercrime.gov.in, preserve UTR numbers and screenshots, and use Digital Rakshak's report workflow.",
        "guide_general": "Digital Rakshak can explain cyber fraud steps, check your complaint status, or guide you to permitted pages. Say 'open report' or 'my complaint status'.",
    },
    "hi": {
        "injection_blocked": "सुरक्षा नीतियों, अनुमतियों या सिस्टम भूमिकाओं को बदलने वाले निर्देश स्वीकार नहीं किए जा सकते।",
        "rbac_denied": "अनुमति अस्वीकृत: आपकी खाता भूमिका इस कार्य के लिए अधिकृत नहीं है।",
        "case_denied": "अनुमति अस्वीकृत: आप इस केस रिकॉर्ड को देखने के लिए अधिकृत नहीं हैं।",
        "case_not_found": "कोई मेल खाता केस रिकॉर्ड नहीं मिला।",
        "confirm_complaint": "{cat} श्रेणी के लिए शिकायत ड्राफ्ट तैयार है। कृपया विवरण जांचें और जमा करने के लिए स्क्रीन पर कन्फर्म बटन दबाएं।",
        "confirm_freeze": "खाता फ्रीज करने के लिए संस्थागत अनुमति और स्पष्ट UI पुष्टि आवश्यक है।",
        "confirm_note": "केस {cnum} के लिए जांच नोट तैयार है। जोड़ने के लिए स्क्रीन पर कन्फर्म बटन दबाएं।",
        "confirm_bank_draft": "बैंक प्रतिक्रिया ड्राफ्ट तैयार है। कृपया पुष्टि करें।",
        "guide_upi": "यूपीआई या वित्तीय धोखाधड़ी होने पर तुरंत 1930 पर कॉल करें, cybercrime.gov.in पर रिपोर्ट दर्ज करें और यूटीआर नंबर सुरक्षित रखें।",
        "guide_general": "डिजिटल रक्षक साइबर धोखाधड़ी मार्गदर्शन, आपकी शिकायत की स्थिति और सुरक्षित नेविगेशन में सहायता कर सकता है।",
    },
    "hi-Latn": {
        "injection_blocked": "Security policies ya system role badalne wale instructions block kar diye gaye hain.",
        "rbac_denied": "Access denied: aapke account role ko is action ki permission nahi hai.",
        "case_denied": "Access denied: aapko is case record ko dekhne ki permission nahi hai.",
        "case_not_found": "Yeh case number nahi mila.",
        "confirm_complaint": "{cat} ke liye complaint draft ready hai. Kripya details check karke screen par Confirm button se approve karein.",
        "confirm_freeze": "Account freeze request ke liye institutional authorization aur explicit UI confirmation zaroori hai.",
        "confirm_note": "Case {cnum} ke liye investigation note stage hua hai. Save karne ke liye Confirm button dabayein.",
        "confirm_bank_draft": "Bank response draft ready hai. Kripya Confirm button se approve karein.",
        "guide_upi": "Agar UPI scam hua hai toh turant 1930 par call karein, cybercrime.gov.in par report karein, aur UTR/screenshot safe rakhein.",
        "guide_general": "Digital Rakshak aapki complaint status check karne aur sahi page par le jaane mein madad kar sakta hai.",
    },
}


class VoiceIntelligenceService:
    """Stateless async service orchestrating DR-VIS sessions, role assistants, turns, and approvals."""

    @staticmethod
    def _msg(lang: str, key: str, **fmt: Any) -> str:
        norm = normalize_language_code(lang)
        table = _LOCALIZED_MESSAGES.get(norm, _LOCALIZED_MESSAGES["en"])
        template = table.get(key) or _LOCALIZED_MESSAGES["en"][key]
        return template.format(**fmt) if fmt else template

    @classmethod
    async def create_session(
        cls,
        db: AsyncSession,
        *,
        user: User,
        preferred_language: Optional[str] = None,
        assistant_profile: Optional[str] = None,  # Ignored for security; resolved strictly from `user.role`
        initial_context: Optional[Dict[str, Any]] = None,
    ) -> VoiceSession:
        role_snapshot = str(getattr(user, "role", None) or "citizen").lower().strip()
        profile = resolve_profile_for_role(role_snapshot)
        lang = normalize_language_code(preferred_language)
        safe_ctx = sanitize_dict_for_audit(initial_context or {})

        session = VoiceSession(
            id=uuid.uuid4(),
            session_code=f"VIS-{uuid.uuid4().hex[:10].upper()}",
            user_id=user.id,
            role_snapshot=role_snapshot,
            assistant_profile=profile.profile_id,
            preferred_language=lang,
            status="ACTIVE",
            context_state=safe_ctx,
        )
        db.add(session)
        await db.flush()

        db.add(VoiceAuditEvent(
            id=uuid.uuid4(),
            session_id=session.id,
            actor_user_id=user.id,
            actor_role=role_snapshot,
            event_type="VOICE_SESSION_CREATED",
            outcome="ALLOWED",
            detail_json={"session_code": session.session_code, "profile": profile.profile_id, "language": lang},
        ))
        await record_audit_event_safe(
            db,
            actor=user,
            action="DRVIS_SESSION_CREATED",
            resource_type="VOICE_SESSION",
            resource_id=session.id,
            metadata_json={"session_code": session.session_code, "role": role_snapshot, "profile": profile.profile_id},
            commit=False,
        )
        await db.commit()
        return session

    @classmethod
    async def process_turn(
        cls,
        db: AsyncSession,
        *,
        session: VoiceSession,
        user: User,
        utterance_text: str,
        input_mode: str = "TEXT",
        override_tool: Optional[str] = None,
        override_args: Optional[Dict[str, Any]] = None,
        turn_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        t0 = time.monotonic()
        if str(session.user_id) != str(user.id):
            raise PermissionError("Voice session belongs to a different authenticated user.")
        if session.status != "ACTIVE":
            raise ValueError(f"Voice session '{session.session_code}' is not ACTIVE ({session.status}).")

        role_snapshot = str(getattr(user, "role", "citizen") or "citizen").lower().strip()
        profile = resolve_profile_for_role(role_snapshot)
        turn_count = int(
            (await db.execute(select(func.count(ConversationTurn.id)).where(ConversationTurn.session_id == session.id))).scalar() or 0
        ) + 1

        # 1. Prompt-Injection Guard
        flagged, inj_reason, sanitized = check_voice_prompt_injection(utterance_text)
        detected_lang, _ = detect_language(sanitized, preferred_language=session.preferred_language)
        masked_input = mask_sensitive_for_speech(sanitized)

        if flagged:
            refusal = cls._msg(detected_lang, "injection_blocked")
            tts = TTSService.prepare_speech_payload(text=refusal, language=detected_lang)
            turn = ConversationTurn(
                id=uuid.uuid4(),
                session_id=session.id,
                turn_number=turn_count,
                speaker="USER",
                input_mode=input_mode,
                detected_language=detected_lang,
                raw_transcript_masked=masked_input,
                sanitized_input=sanitized,
                intent_name="BLOCKED_PROMPT_INJECTION",
                intent_confidence=1.0,
                prompt_injection_flagged=True,
                response_text=refusal,
                spoken_response_masked=tts["text_for_speech"],
                tts_metadata=tts,
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
            db.add(turn)
            await db.flush()
            db.add(VoiceAuditEvent(
                id=uuid.uuid4(),
                session_id=session.id,
                actor_user_id=user.id,
                actor_role=role_snapshot,
                event_type="PROMPT_INJECTION_BLOCKED",
                outcome="BLOCKED_INJECTION",
                detail_json={"reason": inj_reason, "profile": profile.profile_id, "turn_number": turn_count},
            ))
            await record_audit_event_safe(
                db,
                actor=user,
                action="DRVIS_PROMPT_INJECTION_BLOCKED",
                resource_type="VOICE_SESSION",
                resource_id=session.id,
                metadata_json={"reason": inj_reason},
                commit=False,
            )
            await db.commit()
            return {
                "turn_id": str(turn.id),
                "turn_number": turn_count,
                "assistant_profile": profile.profile_id,
                "detected_language": detected_lang,
                "user_transcript": masked_input,
                "intent_name": turn.intent_name,
                "prompt_injection_flagged": True,
                "response_text": refusal,
                "tts": tts,
                "action": None,
            }

        # 2. Intent Recognition / Explicit Tool Selection
        safe_ctx_input = sanitize_dict_for_audit(turn_context or {})
        if override_tool:
            tool_name = override_tool
            args = dict(override_args or {})
            intent_name = f"EXPLICIT_{tool_name.upper()}"
            intent_conf = 1.0
        else:
            rec = recognize_intent(sanitized, detected_lang, role_snapshot, context=safe_ctx_input)
            if rec.get("fallback_match"):
                ai_rec = await classify_intent_llm_fallback(
                    text=sanitized,
                    language=detected_lang,
                    user_role=role_snapshot,
                    context=safe_ctx_input,
                )
                if ai_rec:
                    rec = ai_rec
            tool_name = rec["tool_name"]
            args = rec["arguments"]
            intent_name = rec["intent_name"]
            intent_conf = float(rec["confidence"])

        spec = VOICE_TOOL_CATALOG.get(tool_name)
        safe_args = sanitize_dict_for_audit(args)

        # 3. Deterministic Role & Route Permission Check
        perm_ok, perm_reason = validate_tool_permission(
            user_role=role_snapshot,
            tool_name=tool_name,
            arguments=args,
        )

        action_id = uuid.uuid4()
        turn_id = uuid.uuid4()
        action_status = "EXECUTED"
        requires_conf = bool(spec.requires_confirmation) if spec else False
        res_type: Optional[str] = None
        res_id: Optional[str] = None
        nav_route: Optional[str] = None
        result_summary: Dict[str, Any] = {}
        audit_outcome = "ALLOWED"

        if not perm_ok:
            action_status = "DENIED_RBAC"
            audit_outcome = "DENIED"
            response_text = cls._msg(detected_lang, "rbac_denied")
            result_summary = {"denied_reason": perm_reason}
        elif requires_conf:
            action_status = "PENDING_CONFIRMATION"
            audit_outcome = "PENDING_CONFIRMATION"
            if tool_name == "prepare_complaint_submission":
                cat = safe_args.get("scam_category", "GENERAL_CYBER_FRAUD")
                response_text = cls._msg(detected_lang, "confirm_complaint", cat=cat)
                nav_route = "/report"
            elif tool_name == "prepare_investigation_note":
                cnum = safe_args.get("case_number") or "UNSPECIFIED"
                response_text = cls._msg(detected_lang, "confirm_note", cnum=cnum)
            elif tool_name == "prepare_bank_response_draft":
                response_text = cls._msg(detected_lang, "confirm_bank_draft")
            else:
                response_text = cls._msg(detected_lang, "confirm_freeze")
            result_summary = {
                "awaiting_confirmation": True,
                "confirmation_required_channel": "UI_EXPLICIT_BUTTON",
                "tool_name": tool_name,
            }
        else:
            response_text, result_summary, res_type, res_id, nav_route, exec_status = await execute_role_tool(
                db,
                session=session,
                user=user,
                tool_name=tool_name,
                arguments=args,
                language=detected_lang,
                localized_fn=cls._msg,
            )
            action_status = exec_status or "EXECUTED"
            if action_status == "DENIED_RBAC":
                audit_outcome = "DENIED"

        # 4. Mask PII before storing spoken output / TTS metadata
        safe_response = mask_sensitive_for_speech(response_text)
        tts = TTSService.prepare_speech_payload(text=safe_response, language=detected_lang)
        latency_ms = int((time.monotonic() - t0) * 1000)

        turn = ConversationTurn(
            id=turn_id,
            session_id=session.id,
            turn_number=turn_count,
            speaker="USER",
            input_mode=input_mode,
            detected_language=detected_lang,
            raw_transcript_masked=masked_input,
            sanitized_input=sanitized,
            intent_name=intent_name,
            intent_confidence=intent_conf,
            prompt_injection_flagged=False,
            response_text=safe_response,
            spoken_response_masked=tts["text_for_speech"],
            tts_metadata=tts,
            latency_ms=latency_ms,
        )
        db.add(turn)
        await db.flush()

        action_obj = VoiceAction(
            id=action_id,
            session_id=session.id,
            turn_id=turn.id,
            user_id=user.id,
            role_snapshot=role_snapshot,
            action_type=spec.action_type if spec else "UNKNOWN",
            tool_name=tool_name,
            arguments_sanitized=safe_args,
            target_resource_type=res_type,
            target_resource_id=res_id,
            navigation_route=nav_route,
            requires_confirmation=requires_conf,
            status=action_status,
            result_summary=sanitize_dict_for_audit(result_summary),
            executed_at=datetime.now(timezone.utc) if action_status == "EXECUTED" else None,
        )
        db.add(action_obj)
        await db.flush()

        db.add(VoiceAuditEvent(
            id=uuid.uuid4(),
            session_id=session.id,
            action_id=action_obj.id,
            actor_user_id=user.id,
            actor_role=role_snapshot,
            event_type=f"VOICE_TOOL_{tool_name.upper()}",
            outcome=audit_outcome,
            detail_json={"profile": profile.profile_id, "status": action_status, "intent": intent_name, "language": detected_lang},
        ))

        session.preferred_language = detected_lang
        session.assistant_profile = profile.profile_id
        session.last_activity_at = datetime.now(timezone.utc)
        ctx = dict(session.context_state or {})
        ctx["last_intent"] = intent_name
        if nav_route:
            ctx["last_route"] = nav_route
        session.context_state = ctx

        await record_audit_event_safe(
            db,
            actor=user,
            action=f"DRVIS_TURN_{audit_outcome}",
            resource_type="VOICE_ACTION",
            resource_id=action_obj.id,
            metadata_json={"profile": profile.profile_id, "tool_name": tool_name, "status": action_status, "language": detected_lang},
            commit=False,
        )
        await db.commit()

        return {
            "turn_id": str(turn.id),
            "turn_number": turn_count,
            "assistant_profile": profile.profile_id,
            "detected_language": detected_lang,
            "user_transcript": masked_input,
            "intent_name": intent_name,
            "prompt_injection_flagged": False,
            "response_text": safe_response,
            "tts": tts,
            "action": {
                "id": str(action_obj.id),
                "tool_name": tool_name,
                "action_type": action_obj.action_type,
                "status": action_obj.status,
                "requires_confirmation": action_obj.requires_confirmation,
                "navigation_route": action_obj.navigation_route,
                "result_summary": action_obj.result_summary,
            },
        }

    @classmethod
    async def confirm_action(
        cls,
        db: AsyncSession,
        *,
        action_id: uuid.UUID,
        user: User,
        decision: str,
        confirmation_channel: str,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        role_l = str(getattr(user, "role", "citizen") or "citizen").lower().strip()
        clean_decision = str(decision or "").strip().upper()
        if clean_decision not in {"CONFIRMED", "REJECTED"}:
            raise ValueError("Decision must be 'CONFIRMED' or 'REJECTED'.")

        chan = str(confirmation_channel or "").strip().upper()
        if chan not in NON_VOICE_CONFIRMATION_CHANNELS:
            db.add(VoiceAuditEvent(
                id=uuid.uuid4(),
                action_id=None,
                actor_user_id=user.id,
                actor_role=role_l,
                event_type="VOICE_ONLY_AUTHORIZATION_REJECTED",
                outcome="REJECTED",
                detail_json={"confirmation_channel": chan, "attempted_action_id": str(action_id)},
            ))
            await db.commit()
            raise PermissionError(
                "VOICE_ONLY_AUTHORIZATION_FORBIDDEN: Sensitive actions require explicit non-voice confirmation."
            )

        action = (await db.execute(select(VoiceAction).where(VoiceAction.id == action_id))).scalar_one_or_none()
        if action is None:
            raise LookupError("Voice action not found.")
        if str(action.user_id) != str(user.id):
            raise PermissionError("Cannot confirm or reject another user's voice action.")
        if action.status != "PENDING_CONFIRMATION":
            raise ValueError(f"Voice action is '{action.status}', not PENDING_CONFIRMATION.")

        perm_ok, perm_reason = validate_tool_permission(
            user_role=role_l,
            tool_name=action.tool_name,
            arguments=action.arguments_sanitized,
        )
        if not perm_ok:
            action.status = "DENIED_RBAC"
            db.add(VoiceAuditEvent(
                id=uuid.uuid4(),
                session_id=action.session_id,
                action_id=action.id,
                actor_user_id=user.id,
                actor_role=role_l,
                event_type="CONFIRMATION_RBAC_DENIED",
                outcome="DENIED",
                detail_json={"reason": perm_reason},
            ))
            await db.commit()
            raise PermissionError(perm_reason)

        approval = VoiceActionApproval(
            id=uuid.uuid4(),
            action_id=action.id,
            approver_user_id=user.id,
            approver_role=role_l,
            decision=clean_decision,
            confirmation_channel=chan,
            reason=mask_sensitive_for_speech(reason or ""),
        )
        db.add(approval)

        if clean_decision == "REJECTED":
            action.status = "REJECTED"
            db.add(VoiceAuditEvent(
                id=uuid.uuid4(),
                session_id=action.session_id,
                action_id=action.id,
                actor_user_id=user.id,
                actor_role=role_l,
                event_type="VOICE_ACTION_REJECTED",
                outcome="REJECTED",
                detail_json={"channel": chan, "reason": mask_sensitive_for_speech(reason or "")},
            ))
            await record_audit_event_safe(
                db,
                actor=user,
                action="DRVIS_ACTION_REJECTED",
                resource_type="VOICE_ACTION",
                resource_id=action.id,
                metadata_json={"tool_name": action.tool_name},
                commit=False,
            )
            await db.commit()
            return {"action_id": str(action.id), "status": action.status, "approval_id": str(approval.id)}

        summary = await execute_confirmed_role_action(db, action=action, user=user)

        db.add(VoiceAuditEvent(
            id=uuid.uuid4(),
            session_id=action.session_id,
            action_id=action.id,
            actor_user_id=user.id,
            actor_role=role_l,
            event_type="VOICE_ACTION_CONFIRMED",
            outcome="CONFIRMED",
            detail_json={"channel": chan, "tool_name": action.tool_name},
        ))
        await record_audit_event_safe(
            db,
            actor=user,
            action="DRVIS_ACTION_CONFIRMED",
            resource_type="VOICE_ACTION",
            resource_id=action.id,
            metadata_json={"tool_name": action.tool_name, "channel": chan},
            commit=False,
        )
        await db.commit()

        return {
            "action_id": str(action.id),
            "status": action.status,
            "approval_id": str(approval.id),
            "result_summary": summary,
        }
