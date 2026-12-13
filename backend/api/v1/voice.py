"""
DR-VIS API Endpoints (Part 10: /v1/voice/*)
============================================
Enforces authenticated session binding, server-side RBAC, explicit non-voice
confirmations for consequential actions, spoken PII masking, and full audit trails.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_user, get_db
from domain.models.user import User
from domain.models.voice import ConversationTurn, VoiceAction, VoiceAuditEvent, VoiceSession
from vis.intent_and_tools import VOICE_TOOL_CATALOG
from vis.language_tts import STTService
from vis.orchestrator import VoiceIntelligenceService
from vis.profiles import resolve_profile_for_role
from vis.security import get_allowed_routes_for_role

router = APIRouter(tags=["Voice Intelligence System"])


class CreateVoiceSessionRequest(BaseModel):
    preferred_language: Optional[str] = Field(default="en", max_length=16)
    assistant_profile: str = Field(default="SHARED_FOUNDATION", max_length=48)
    initial_context: Dict[str, Any] = Field(default_factory=dict)


class VoiceTurnRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    context: Optional[Dict[str, Any]] = None


class RequestVoiceActionBody(BaseModel):
    session_id: uuid.UUID
    tool_name: str = Field(..., min_length=2, max_length=64)
    arguments: Dict[str, Any] = Field(default_factory=dict)


class ConfirmVoiceActionBody(BaseModel):
    decision: str = Field(..., pattern="^(CONFIRMED|REJECTED)$")
    confirmation_channel: str = Field(default="UI_EXPLICIT_BUTTON", max_length=48)
    reason: Optional[str] = Field(default=None, max_length=500)


def _serialize_role_profile(user: User) -> Dict[str, Any]:
    role_l = str(getattr(user, "role", "citizen") or "citizen").lower().strip()
    profile = resolve_profile_for_role(role_l)
    tools = [
        {
            "name": spec.name,
            "action_type": spec.action_type,
            "requires_confirmation": spec.requires_confirmation,
            "description": spec.description,
        }
        for spec in VOICE_TOOL_CATALOG.values()
        if role_l in spec.allowed_roles and spec.name in profile.approved_tools
    ]
    return {
        "role": role_l,
        "assistant_profile": profile.profile_id,
        "display_name": profile.display_name,
        "system_instructions": profile.system_instructions,
        "role_knowledge": profile.role_knowledge,
        "permission_profile": profile.permission_profile,
        "response_guidelines": list(profile.response_guidelines),
        "audit_requirements": list(profile.audit_requirements),
        "permitted_tools": tools,
        "allowed_routes": list(get_allowed_routes_for_role(role_l)),
    }


@router.get("/profile", response_model=Dict[str, Any])
async def get_role_assistant_profile(
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Returns the dedicated role assistant profile, guidelines, and approved tools."""
    return _serialize_role_profile(current_user)


@router.get("/tools", response_model=Dict[str, Any])
async def list_permitted_voice_tools(
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return _serialize_role_profile(current_user)


@router.post("/sessions", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
async def create_voice_session(
    payload: CreateVoiceSessionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    session = await VoiceIntelligenceService.create_session(
        db,
        user=current_user,
        preferred_language=payload.preferred_language,
        assistant_profile=payload.assistant_profile,
        initial_context=payload.initial_context,
    )
    return {
        "id": str(session.id),
        "user_id": str(session.user_id),
        "session_code": session.session_code,
        "role_snapshot": session.role_snapshot,
        "assistant_profile": session.assistant_profile,
        "preferred_language": session.preferred_language,
        "status": session.status,
        "started_at": session.started_at.isoformat() if session.started_at else None,
    }


@router.get("/sessions", response_model=List[Dict[str, Any]])
async def list_my_voice_sessions(
    limit: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = (
        await db.execute(
            select(VoiceSession)
            .where(VoiceSession.user_id == current_user.id)
            .order_by(desc(VoiceSession.started_at))
            .limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": str(s.id),
            "user_id": str(s.user_id),
            "session_code": s.session_code,
            "role_snapshot": s.role_snapshot,
            "preferred_language": s.preferred_language,
            "status": s.status,
            "started_at": s.started_at.isoformat() if s.started_at else None,
            "last_activity_at": s.last_activity_at.isoformat() if s.last_activity_at else None,
        }
        for s in rows
    ]


@router.get("/sessions/{session_id}", response_model=Dict[str, Any])
async def get_voice_session_detail(
    session_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    session = (await db.execute(select(VoiceSession).where(VoiceSession.id == session_id))).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice session not found.")
    if str(session.user_id) != str(current_user.id) and str(current_user.role).lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this voice session.")

    turns = (
        await db.execute(
            select(ConversationTurn)
            .where(ConversationTurn.session_id == session.id)
            .order_by(ConversationTurn.turn_number)
        )
    ).scalars().all()

    return {
        "id": str(session.id),
        "user_id": str(session.user_id),
        "session_code": session.session_code,
        "role_snapshot": session.role_snapshot,
        "preferred_language": session.preferred_language,
        "status": session.status,
        "turns": [
            {
                "id": str(t.id),
                "turn_number": t.turn_number,
                "detected_language": t.detected_language,
                "raw_transcript_masked": t.raw_transcript_masked,
                "intent_name": t.intent_name,
                "prompt_injection_flagged": t.prompt_injection_flagged,
                "spoken_response_masked": t.spoken_response_masked,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in turns
        ],
    }


@router.post("/sessions/{session_id}/turns", response_model=Dict[str, Any])
async def submit_voice_turn(
    session_id: uuid.UUID,
    payload: VoiceTurnRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    session = (await db.execute(select(VoiceSession).where(VoiceSession.id == session_id))).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice session not found.")
    try:
        return await VoiceIntelligenceService.process_turn(
            db,
            session=session,
            user=current_user,
            utterance_text=payload.text,
            input_mode="TEXT",
            turn_context=payload.context,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/sessions/{session_id}/turns/audio", response_model=Dict[str, Any])
async def submit_voice_audio_turn(
    session_id: uuid.UUID,
    file: UploadFile = File(...),
    current_route: Optional[str] = Form(default=None),
    case_number: Optional[str] = Form(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    session = (await db.execute(select(VoiceSession).where(VoiceSession.id == session_id))).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice session not found.")
    if str(session.user_id) != str(current_user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Voice session belongs to another user.")

    try:
        audio_bytes = await file.read()
        stt = await STTService.transcribe_audio_bytes(filename=file.filename or "audio.webm", audio_bytes=audio_bytes)
        turn_res = await VoiceIntelligenceService.process_turn(
            db,
            session=session,
            user=current_user,
            utterance_text=stt["sanitized_transcript"],
            input_mode="AUDIO",
            turn_context={
                "current_route": current_route,
                "case_number": case_number,
            }
            if (current_route or case_number)
            else None,
        )
        turn_res["stt_source"] = stt.get("stt_source")
        return turn_res
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))


@router.post("/actions", response_model=Dict[str, Any])
async def request_voice_action(
    payload: RequestVoiceActionBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    session = (await db.execute(select(VoiceSession).where(VoiceSession.id == payload.session_id))).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice session not found.")
    try:
        return await VoiceIntelligenceService.process_turn(
            db,
            session=session,
            user=current_user,
            utterance_text=f"Invoke tool {payload.tool_name}",
            input_mode="TEXT",
            override_tool=payload.tool_name,
            override_args=payload.arguments,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/actions/{action_id}/confirm", response_model=Dict[str, Any])
async def confirm_voice_action(
    action_id: uuid.UUID,
    payload: ConfirmVoiceActionBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        return await VoiceIntelligenceService.confirm_action(
            db,
            action_id=action_id,
            user=current_user,
            decision=payload.decision,
            confirmation_channel=payload.confirmation_channel,
            reason=payload.reason,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/audit", response_model=List[Dict[str, Any]])
async def list_voice_audit_events(
    limit: int = Query(default=50, ge=1, le=200),
    mine_only: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    stmt = select(VoiceAuditEvent).order_by(desc(VoiceAuditEvent.created_at)).limit(limit)
    if mine_only or str(getattr(current_user, "role", "") or "").lower() != "admin":
        stmt = stmt.where(VoiceAuditEvent.actor_user_id == current_user.id)

    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": str(ev.id),
            "session_id": str(ev.session_id) if ev.session_id else None,
            "action_id": str(ev.action_id) if ev.action_id else None,
            "actor_user_id": str(ev.actor_user_id) if ev.actor_user_id else None,
            "actor_role": ev.actor_role,
            "event_type": ev.event_type,
            "outcome": ev.outcome,
            "detail_json": ev.detail_json or {},
            "created_at": ev.created_at.isoformat() if ev.created_at else None,
        }
        for ev in rows
    ]
