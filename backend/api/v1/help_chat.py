from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request
from slowapi import Limiter
from slowapi.util import get_remote_address
from pydantic import BaseModel
from typing import List, Optional
import json
import logging
import httpx
import ollama
import asyncio
import re
from core.config import settings
from infrastructure.db.session import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from domain.models.settings import PlatformSettings
from domain.models.help_message import HelpMessage, HelpMessageRole
from domain.models.support import SupportTicket, TicketStatus
from domain.models.user import User
from api.deps import get_current_user, get_current_user_allow_unapproved, get_current_user_optional, require_pro_user

logger = logging.getLogger(__name__)

def strip_thinking_tags(text: str) -> str:
    """Removes <think>...</think> reasoning blocks from model output."""
    if not text:
        return text
    cleaned = re.sub(r'<think>[\s\S]*?</think>', '', text, flags=re.DOTALL).strip()
    if '<think>' in cleaned:
        cleaned = re.sub(r'<think>[\s\S]*$', '', cleaned, flags=re.DOTALL).strip()
    if not cleaned:
        inside = re.search(r'<think>([\s\S]*?)</think>', text, flags=re.DOTALL)
        if inside:
            raw_inside = inside.group(1).strip()
            draft = re.search(r'(?:draft response|final response|response):\s*(.+)', raw_inside, flags=re.IGNORECASE)
            if draft:
                cleaned = draft.group(1).strip()
        if not cleaned:
            cleaned = "Hello! How can I assist you today with the Digital Rakshak platform?"
    return cleaned

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)

class HelpChatRequest(BaseModel):
    session_id: str
    message: str
    role: str = "citizen"
    model: Optional[str] = None

class EscalateRequest(BaseModel):
    session_id: str
    client_id: str

class AdminReplyRequest(BaseModel):
    session_id: str
    message: str

@router.get("/admin-status")
async def get_admin_status(db: AsyncSession = Depends(get_db)):
    """Check if admin has active escalated sessions to respond to."""
    result = await db.execute(
        select(HelpMessage)
        .where(HelpMessage.role == HelpMessageRole.SYSTEM.value)
    )
    escalations = result.scalars().all()
    
    admin_available = False
    for escalation in escalations:
        has_admin_reply = await db.execute(
            select(HelpMessage)
            .where(
                (HelpMessage.session_id == escalation.session_id) &
                (HelpMessage.role == HelpMessageRole.ADMIN.value)
            )
            .limit(1)
        )
        if has_admin_reply.scalars().first():
            admin_available = True
            break
            
    return {
        "is_admin_online": admin_available,
        "pending_escalations": len(escalations)
    }

@router.get("/chat-settings")
async def get_chat_settings(db: AsyncSession = Depends(get_db)):
    """Returns the chat settings to determine if local mode is forced."""
    result = await db.execute(select(PlatformSettings).where(PlatformSettings.id == 1))
    db_settings = result.scalar_one_or_none()
    
    force_local = settings.FORCE_LOCAL_INFERENCE
    if db_settings:
        force_local = db_settings.force_local_inference or db_settings.default_ai_mode == "ollama"
        
    return {"force_local_inference": force_local}

@router.post("/chat")
@limiter.limit("20/minute")
async def chat_endpoint(
    request: Request,
    req: HelpChatRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional)
):
    """
    Standard AI Chat endpoint (no streaming to keep Supabase Realtime simple).
    Takes a message, generates AI reply, and saves BOTH to Postgres so Supabase Realtime broadcasts them.
    """
    # Validate input
    clean_sid = (req.session_id or "").strip()
    if len(clean_sid) < 8:
        raise HTTPException(status_code=400, detail="Invalid session ID (min 8 chars)")

    # Tenant / account isolation: prevent posting into another user's Help Q&A session
    if user is not None:
        if clean_sid != str(user.id):
            raise HTTPException(status_code=403, detail="Cannot post messages to another user's help session.")
    else:
        bound_owner = (
            await db.execute(
                select(HelpMessage.user_id)
                .where(HelpMessage.session_id == clean_sid, HelpMessage.user_id.isnot(None))
                .limit(1)
            )
        ).scalar_one_or_none()
        if bound_owner is not None:
            raise HTTPException(status_code=401, detail="Authentication required for registered help session.")
    
    if not req.message or not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")
        
    if len(req.message) > 5000:
        raise HTTPException(status_code=400, detail="Message too long (max 5000 characters)")

    # 1. Save User Message
    user_msg = HelpMessage(
        session_id=clean_sid,
        user_id=user.id if user else None,
        role=HelpMessageRole.USER.value,
        content=req.message
    )
    db.add(user_msg)
    await db.commit()

    # 2. Fetch history for context (only user/assistant)
    # Fetch the LATEST 10 messages
    result = await db.execute(
        select(HelpMessage)
        .where(HelpMessage.session_id == clean_sid)
        .where(HelpMessage.role.in_([HelpMessageRole.USER.value, HelpMessageRole.ASSISTANT.value]))
        .order_by(HelpMessage.created_at.desc())
        .limit(10)
    )
    history = result.scalars().all()
    # Reverse to make it chronological
    history.reverse()
    
    messages = [
        {"role": msg.role, "content": msg.content} 
        for msg in history
    ]

    # 3. Generate AI Response
    system_prompt = {
        "role": "system",
        "content": "You are the Digital Rakshak AI Support Agent. Answer questions concisely and politely about reporting cyber crimes and using the platform. Do NOT mention you are an AI model like Groq or Ollama."
    }
    
    formatted_messages = [system_prompt] + messages

    # Validate messages before sending
    if not formatted_messages:
        full_reply = "Unable to process your request. Please try again."
        logger.warning(f"No valid messages for session {req.session_id}")
    elif not any(msg.get("content") and msg.get("content").strip() for msg in formatted_messages):
        full_reply = "No message content to process. Please try again."
        logger.warning(f"Empty message content for session {req.session_id}")
    else:
        full_reply = ""
        try:
            # Check platform default settings
            settings_result = await db.execute(select(PlatformSettings).where(PlatformSettings.id == 1))
            db_settings = settings_result.scalar_one_or_none()
            force_local = settings.FORCE_LOCAL_INFERENCE
            if db_settings:
                force_local = db_settings.force_local_inference or db_settings.default_ai_mode == "ollama"

            # Determine routing from client request or defaults
            req_model_str = (req.model or "").lower().strip()
            wants_local = (
                "ollama" in req_model_str
                or "local" in req_model_str
                or force_local
            ) and req_model_str != "groq"

            # 1. Local Ollama Execution
            if wants_local:
                try:
                    client = ollama.AsyncClient(host=settings.OLLAMA_HOST)
                    raw_model = (req.model or "").replace("ollama:", "").strip()
                    if not raw_model or raw_model.lower() in ("ollama", "local", "default"):
                        model_to_use = getattr(settings, 'OLLAMA_MODEL', 'llama3:8b')
                    else:
                        model_to_use = raw_model

                    logger.info(f"Using local Ollama model: {model_to_use}")
                    resp = await client.chat(model=model_to_use, messages=formatted_messages, stream=False)
                    full_reply = resp.get('message', {}).get('content', "").strip()
                    
                    if not full_reply:
                        logger.warning(f"Ollama returned empty response for model {model_to_use}")
                except Exception as ollama_err:
                    logger.error(f"Ollama execution error: {ollama_err}")
                    full_reply = ""

            # 2. Cloud Groq Execution (when requested or as fallback)
            if not full_reply:
                if not settings.GROQ_API_KEY:
                    logger.error("Groq API key is missing")
                    full_reply = "AI service is currently unavailable. Please ensure local Ollama is running or configure a cloud API key."
                else:
                    try:
                        async with httpx.AsyncClient(timeout=30.0) as client:
                            logger.info("Calling Groq API for chat response")
                            resp = await client.post(
                                "https://api.groq.com/openai/v1/chat/completions",
                                headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
                                json={
                                    "model": "qwen/qwen3.8-27b",
                                    "messages": formatted_messages,
                                    "temperature": 0.3,
                                },
                            )
                            resp.raise_for_status()
                            data = resp.json()
                            full_reply = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                    except httpx.TimeoutException:
                        logger.error("Groq API timeout, falling back to local Ollama")
                        try:
                            client = ollama.AsyncClient(host=settings.OLLAMA_HOST)
                            resp = await client.chat(model=getattr(settings, 'OLLAMA_MODEL', 'llama3:8b'), messages=formatted_messages, stream=False)
                            full_reply = resp.get('message', {}).get('content', "").strip()
                        except Exception:
                            pass
                        if not full_reply:
                            full_reply = "Request timed out. Please try again."
                    except httpx.HTTPStatusError as http_err:
                        logger.warning(f"Groq API HTTP error {http_err.response.status_code}, falling back to local Ollama")
                        try:
                            client = ollama.AsyncClient(host=settings.OLLAMA_HOST)
                            resp = await client.chat(model=getattr(settings, 'OLLAMA_MODEL', 'llama3:8b'), messages=formatted_messages, stream=False)
                            full_reply = resp.get('message', {}).get('content', "").strip()
                        except Exception as fb_err:
                            logger.error(f"Ollama fallback failed: {fb_err}")
                        if not full_reply:
                            full_reply = f"AI service error: {http_err.response.status_code}. Please try again."
                    except Exception as groq_err:
                        logger.warning(f"Groq API error {groq_err}, falling back to local Ollama")
                        try:
                            client = ollama.AsyncClient(host=settings.OLLAMA_HOST)
                            resp = await client.chat(model=getattr(settings, 'OLLAMA_MODEL', 'llama3:8b'), messages=formatted_messages, stream=False)
                            full_reply = resp.get('message', {}).get('content', "").strip()
                        except Exception as fb_err:
                            logger.error(f"Ollama fallback failed: {fb_err}")
                        if not full_reply:
                            full_reply = "Cloud service unavailable. Please try again."
        except Exception as e:
            logger.error(f"Unexpected error in chat endpoint: {e}", exc_info=True)
    engine_used = "Ollama (local)" if wants_local else "Groq (cloud)"

    # Clean thinking blocks from model output
    full_reply = strip_thinking_tags(full_reply)

    # Ensure full_reply is not empty
    if not full_reply or not full_reply.strip():
        full_reply = "Sorry, I couldn't generate a response. Please try again."
        logger.warning(f"Empty response detected, using fallback for session {req.session_id}")

    # 4. Save AI Reply
    ai_msg = HelpMessage(
        session_id=clean_sid,
        role=HelpMessageRole.ASSISTANT.value,
        content=full_reply
    )
    db.add(ai_msg)
    await db.commit()
    
    return {
        "status": "success", 
        "reply": full_reply,
        "engine": engine_used
    }

@router.post("/escalate")
async def escalate_endpoint(
    req: EscalateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user_allow_unapproved)
):
    """Citizen requests human admin escalation."""
    from uuid import UUID
    
    try:
        client_uuid = UUID(user.id) if isinstance(user.id, str) else user.id
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid user ID")
        
    sys_msg = HelpMessage(
        session_id=req.session_id,
        user_id=client_uuid,
        role=HelpMessageRole.SYSTEM.value,
        content="A citizen has requested live support. An admin has been notified and will join shortly."
    )
    db.add(sys_msg)
    
    # Auto-draft a Support Ticket
    # 1. Fetch chat history to append as context
    result = await db.execute(
        select(HelpMessage)
        .where(HelpMessage.session_id == req.session_id)
        .order_by(HelpMessage.created_at.asc())
    )
    history_msgs = result.scalars().all()
    
    ticket_history = []
    for m in history_msgs:
        ticket_history.append({
            "sender": m.role,
            "message": m.content,
            "timestamp": m.created_at.isoformat() if m.created_at else None
        })
        
    import uuid
    new_ticket = SupportTicket(
        ticket_number=f"TKT-{uuid.uuid4().hex[:6].upper()}",
        user_id=client_uuid,
        subject=f"Live Chat Escalation - {str(client_uuid)[:8]}",
        message="This ticket was automatically generated from a live chat escalation.",
        chat_session_ref=req.session_id,
        status="LIVE_CHAT",
        history=ticket_history
    )
    db.add(new_ticket)
    
    await db.commit()
    return {"status": "escalated", "ticket_number": new_ticket.ticket_number}

@router.get("/messages/{session_id}")
@limiter.limit("60/minute")
async def get_citizen_messages(
    request: Request,
    session_id: str,
    db: AsyncSession = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional)
):
    """Returns all messages for a citizen's help chat session."""
    clean_sid = (session_id or "").strip()
    if user is not None:
        role_l = str(getattr(user, "role", "") or "").lower()
        if clean_sid != str(user.id) and role_l not in {"admin", "police", "cyber_cell", "bank_employee", "banker"}:
            raise HTTPException(status_code=403, detail="Not authorized to view another user's help chat session.")
    else:
        bound_owner = (
            await db.execute(
                select(HelpMessage.user_id)
                .where(HelpMessage.session_id == clean_sid, HelpMessage.user_id.isnot(None))
                .limit(1)
            )
        ).scalar_one_or_none()
        if bound_owner is not None:
            raise HTTPException(status_code=401, detail="Authentication required to view this help session.")

    result = await db.execute(
        select(HelpMessage)
        .where(HelpMessage.session_id == clean_sid)
        .order_by(HelpMessage.created_at.asc())
    )
    messages = result.scalars().all()
    
    return {"messages": [
        {
            "id": str(msg.id),
            "role": msg.role,
            "content": strip_thinking_tags(msg.content),
            "created_at": msg.created_at.isoformat() if msg.created_at else None
        } for msg in messages
    ]}

@router.get("/admin/sessions")
async def get_escalated_sessions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Returns all chat sessions that have been escalated to humans or are active."""
    allowed_roles = ["admin", "police", "cyber_cell", "bank_employee", "banker"]
    print(f"DEBUG: user.role is {repr(user.role)}")
    if user.role not in allowed_roles:
        print(f"DEBUG: raising 403 because {repr(user.role)} not in {allowed_roles}")
        raise HTTPException(status_code=403, detail="Support agents only")

    # Find distinct user_ids and session_ids that have escalation system messages
    result = await db.execute(
        select(HelpMessage.user_id, HelpMessage.session_id)
        .where(HelpMessage.role == HelpMessageRole.SYSTEM.value)
        .distinct()
    )
    escalations = result.all()
    
    # For each escalation, get the user info
    sessions = []
    # Deduplicate by session_id in python just in case of multiple user_ids
    seen_sessions = set()
    
    for user_id, session_id in escalations:
        if session_id in seen_sessions:
            continue
        seen_sessions.add(session_id)
        
        citizen_data = {
            "session_id": session_id,
            "citizen_name": "Unknown Citizen",
            "user_id": str(user_id) if user_id else None,
            "email": "N/A",
            "ticket_count": 0
        }
        
        if user_id:
            citizen = await db.get(User, user_id)
            if citizen:
                citizen_data["citizen_name"] = citizen.full_name
                citizen_data["email"] = citizen.email
                
        sessions.append(citizen_data)
    
    return {"sessions": sessions}

@router.get("/admin/session/{session_id}/messages")
async def get_session_messages(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Returns all messages for a given help chat session."""
    allowed_roles = ["admin", "police", "cyber_cell", "bank_employee", "banker"]
    if user.role not in allowed_roles:
        raise HTTPException(status_code=403, detail="Support agents only")

    result = await db.execute(
        select(HelpMessage)
        .where(HelpMessage.session_id == session_id)
        .order_by(HelpMessage.created_at.asc())
    )
    messages = result.scalars().all()
    
    return {"messages": [
        {
            "id": str(msg.id),
            "role": msg.role,
            "content": strip_thinking_tags(msg.content),
            "created_at": msg.created_at.isoformat() if msg.created_at else None
        } for msg in messages
    ]}

@router.post("/admin-reply")
async def admin_reply_endpoint(
    req: AdminReplyRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Admin replies to a citizen."""
    allowed_roles = ["admin", "police", "cyber_cell", "bank_employee", "banker"]
    if user.role not in allowed_roles:
        raise HTTPException(status_code=403, detail="Only support agents can reply")
        
    admin_msg = HelpMessage(
        session_id=req.session_id,
        role=HelpMessageRole.ADMIN.value,
        content=req.message,
        user_id=user.id
    )
    db.add(admin_msg)
    await db.commit()
    return {"status": "success"}



class EscalatePriorityRequest(BaseModel):
    session_id: str
    reason: Optional[str] = "Live assistance requested by Digital Rakshak Pro subscriber"


@router.post("/escalate-priority")
async def escalate_priority_chat(
    req: EscalatePriorityRequest,
    user: User = Depends(require_pro_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Digital Rakshak Pro Exclusive:
    Escalates an AI copilot session to the Priority Human Investigator Support Queue.
    """
    import random
    from datetime import datetime, timezone

    ticket_code = f"PRO-HELP-{random.randint(10000, 99999)}"

    ticket = SupportTicket(
        ticket_number=ticket_code,
        user_id=user.id,
        subject=f"[PRO PRIORITY SUPPORT] Incident assistance for {user.full_name or user.email}",
        message=req.reason or "Priority live assistance requested",
        status=TicketStatus.LIVE_CHAT.value,
        chat_session_ref=req.session_id,
        history=[
            {
                "action": "ESCALATED_TO_PRO_QUEUE",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "user_id": str(user.id),
                "plan": getattr(user, "b2c_plan_code", "b2c_pro")
            }
        ]
    )
    db.add(ticket)

    # Automated confirmation message in the session
    sys_msg = HelpMessage(
        session_id=req.session_id,
        role=HelpMessageRole.ADMIN.value,
        content="★ **Digital Rakshak Pro Priority Escrow Activated**: Your session has been flagged for high-priority handling. An authorized duty investigator has been alerted and will review your conversation.",
        user_id=None
    )
    db.add(sys_msg)

    await db.commit()

    return {
        "status": "escalated",
        "ticket_number": ticket_code,
        "is_pro": True,
        "message": "Connected to Priority Human Support Queue."
    }
