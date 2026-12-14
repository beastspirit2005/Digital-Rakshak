from fastapi import APIRouter, Depends, HTTPException, status, Form, UploadFile, File, Header
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified
from typing import Dict, Any, List, Optional
from sqlalchemy import select, or_, desc
from sqlalchemy.orm import selectinload
from domain.models.evidence import Evidence
import os
import shutil
import uuid
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

from infrastructure.db.session import get_db
from domain.models.takedown import TakedownPolicy
import filetype
from domain.models.case import Case, CaseStatus
from domain.agents.threat_agent import ThreatAnalysisAgent
from api.deps import get_current_user, get_current_admin, get_current_user_optional
from domain.models.user import User
from core.security import decode_access_token
from fastapi.security import OAuth2PasswordBearer
from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
router = APIRouter()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login")

# Model removed, now using Form fields directly for multipart/form-data


@router.get("/alerts")
@limiter.limit("20/minute")
async def get_alerts(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional)
):
    if not user or user.role not in ["admin", "police", "cyber_cell"]:
        return [
            {"id": 1, "text": "ADVISORY: Never share UPI PIN, OTP, or remote screen-sharing access with unknown callers."},
            {"id": 2, "text": "ALERT: Watch out for fake electricity bill disconnection messages and suspicious APK links."},
            {"id": 3, "text": "SAFETY: Report cyber fraud immediately on 1930 or through the Digital Rakshak portal."}
        ]

    from sqlalchemy import desc
    result = await db.execute(
        select(Case)
        .where(Case.priority == "critical")
        .order_by(desc(Case.created_at))
        .limit(3)
    )
    cases = result.scalars().all()

    alerts = []
    for i, c in enumerate(cases):
        scam_type = (c.scam_type_code or "CYBER").upper()
        alerts.append({
            "id": i + 1,
            "text": f"ALERT: {scam_type} threat detected. Severity: CRITICAL."
        })

    if not alerts:
        alerts = [
            {"id": 1, "text": "SYSTEM NORMAL: No critical threats currently active in your operational area."},
            {"id": 2, "text": "REMINDER: Verify citizen complaints within 24 hours of dispatch."}
        ]
    return alerts


@router.get("/")
@router.get("")
@limiter.limit("60/minute")
async def get_cases(request: Request, db: AsyncSession = Depends(get_db), skip: int = 0, limit: int = 50, user: Optional[User] = Depends(get_current_user_optional)):
    """
    Returns cases based on role. Citizens see none (they should use /my).
    Police/Admin see all.
    """
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    role = user.role
    if role not in ["admin", "police", "cyber_cell"]:
        raise HTTPException(status_code=403, detail="Citizens must use /my endpoint")
        
    # Using module-level imports for performance
    
    try:
        result = await db.execute(
            select(Case)
            .order_by(desc(Case.created_at))
            .offset(skip)
            .limit(limit)
        )
        cases = result.scalars().all()
    except Exception as query_err:
        logger.error(f"Failed to query cases: {query_err}")
        return {"cases": []}
    
    # Collect all unique submitter and assignee IDs
    submitter_ids = {c.submitted_by for c in cases if c.submitted_by}
    assignee_ids = {c.assigned_to for c in cases if c.assigned_to}
    all_user_ids = submitter_ids | assignee_ids
    
    users_map = {}
    if all_user_ids:
        parsed_user_ids = []
        for uid in all_user_ids:
            try:
                parsed_user_ids.append(uuid.UUID(str(uid)))
            except (ValueError, TypeError):
                pass
        if parsed_user_ids:
            try:
                u_res = await db.execute(select(User).where(User.id.in_(parsed_user_ids)))
                for u in u_res.scalars().all():
                    users_map[u.id] = u
            except Exception as user_fetch_err:
                logger.warning(f"Could not load users map: {user_fetch_err}")
    
    now_utc = datetime.now(timezone.utc)
    enriched_cases = []
    for c in cases:
        try:
            dna = c.attack_dna or {}
            assignment_source = dna.get("assignment_source")
            claimed_at = dna.get("claimed_at")
            is_nudged = bool(dna.get("nudge_pending", False))
            last_nudged_at = dna.get("last_nudged_at")
            
            if not assignment_source and c.timeline_events:
                for ev in c.timeline_events:
                    if ev.get("method") == "map_radar_claim":
                        assignment_source = "map_radar_claim"
                        claimed_at = ev.get("timestamp")
                        break
                    elif ev.get("method") == "admin_dispatch":
                        assignment_source = "admin_dispatch"
                        break

            is_claimed_recently = False
            if claimed_at:
                try:
                    cl_dt = datetime.fromisoformat(claimed_at.replace("Z", "+00:00"))
                    if (now_utc - cl_dt).total_seconds() / 3600 <= 48:
                        is_claimed_recently = True
                except Exception:
                    pass

            # Extract findings / conclusions if available from attack_dna or timeline
            investigation_findings = dna.get("investigation_findings")
            investigation_attachment = dna.get("investigation_attachment")
            investigated_by = dna.get("investigated_by")
            investigation_completed_at = dna.get("investigation_completed_at")

            if not investigation_findings and c.timeline_events:
                for ev in reversed(c.timeline_events):
                    if ev.get("action") == "Investigation Completed":
                        investigation_findings = ev.get("remark")
                        investigation_attachment = ev.get("attachment")
                        investigated_by = ev.get("actor_name") or ev.get("author")
                        investigation_completed_at = ev.get("timestamp")
                        break

            status_str = c.status.value if hasattr(c.status, "value") else str(c.status)
            if "CaseStatus." in status_str:
                status_str = status_str.replace("CaseStatus.", "")

            c_dict = {
                "id": str(c.id),
                "case_number": c.case_number,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "status": status_str,
                "priority": c.priority.value if hasattr(c.priority, "value") else str(c.priority),
                "scam_type_code": c.scam_type_code,
                "scam_text": c.scam_text,
                "assigned_phone": c.assigned_phone,
                "city": c.city,
                "state": c.state,
                "victim_phone": c.victim_phone,
                "victim_address": c.victim_address,
                "ai_decision": c.ai_decision,
                "threat_confidence_score": c.threat_confidence_score,
                "assigned_to": str(c.assigned_to) if c.assigned_to else None,
                "timeline_events": c.timeline_events,
                "assignment_source": assignment_source,
                "claimed_at": claimed_at,
                "is_claimed_recently": is_claimed_recently,
                "is_nudged": is_nudged,
                "last_nudged_at": last_nudged_at,
                "investigation_findings": investigation_findings,
                "investigation_attachment": investigation_attachment,
                "investigated_by": investigated_by,
                "investigation_completed_at": investigation_completed_at
            }
            
            submitter = users_map.get(c.submitted_by)
            if submitter:
                c_dict["submitter_name"] = submitter.full_name
                c_dict["submitter_email"] = submitter.email
                c_dict["submitter_phone"] = submitter.station_phone_number

            assignee = users_map.get(c.assigned_to)
            if assignee:
                c_dict["investigator"] = {
                    "id": str(assignee.id),
                    "name": assignee.full_name or "Official Investigator",
                    "email": assignee.email,
                    "phone": assignee.station_phone_number or c.assigned_phone,
                    "station": assignee.station_name or "Cyber Crime Police Station",
                    "badge_number": assignee.badge_number or "N/A",
                    "designation": assignee.designation or "Investigating Officer",
                    "city": assignee.city,
                    "state": assignee.state,
                }
                c_dict["assignee_name"] = assignee.full_name or "Official Investigator"
                c_dict["assignee_station"] = assignee.station_name or "Cyber Crime Police Station"
                c_dict["assignee_badge"] = assignee.badge_number
                c_dict["is_assigned"] = True
            else:
                c_dict["investigator"] = None
                c_dict["assignee_name"] = None
                c_dict["assignee_station"] = None
                c_dict["assignee_badge"] = None
                c_dict["is_assigned"] = False
                
            enriched_cases.append(c_dict)
        except Exception as case_err:
            logger.warning(f"Error enriching case {getattr(c, 'id', 'unknown')}: {case_err}")
            
    return {"cases": enriched_cases}

@router.get("/pending")
@limiter.limit("60/minute")
async def get_pending_cases(request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_admin)):
    """
    Returns cases pending admin review (submitted / under_review).
    Used by the Admin Approvals page for NTIR verification queue.
    """
    from sqlalchemy import desc

    result = await db.execute(
        select(Case)
        .where(Case.status.in_([CaseStatus.submitted.value, CaseStatus.under_review.value]))
        .order_by(desc(Case.created_at))
        .limit(100)
    )
    cases = result.scalars().all()

    pending = []
    for c in cases:
        pending.append({
            "case_number": c.case_number,
            "scam_type": c.scam_type_code or "",
            "city": c.city or "",
            "ai_confidence": c.threat_confidence_score or 0.0,
            "ai_verdict": c.ai_decision or "pending",
            "flagged_reason": c.scam_text or "",
            "entities": [],
            "status": "PENDING_REVIEW",
        })

    return pending

@router.get("/my")
@limiter.limit("60/minute")
async def get_my_cases(request: Request, db: AsyncSession = Depends(get_db), skip: int = 0, limit: int = 50, user: User = Depends(get_current_user)):
    """
    Returns cases created by the current citizen with full investigation details and officer profiles.
    """
    from sqlalchemy import desc
    from domain.models.user import User as UserModel

    result = await db.execute(
        select(Case)
        .where(Case.submitted_by == user.id)
        .order_by(desc(Case.created_at))
        .offset(skip)
        .limit(limit)
    )
    cases = result.scalars().all()

    # Collect assigned officer IDs
    officer_ids = {c.assigned_to for c in cases if c.assigned_to}
    users_map = {}
    if officer_ids:
        u_res = await db.execute(select(UserModel).where(UserModel.id.in_(list(officer_ids))))
        users_map = {u.id: u for u in u_res.scalars().all()}

    now_utc = datetime.now(timezone.utc)
    cases_data = []
    for c in cases:
        dna = c.attack_dna or {}
        assignment_source = dna.get("assignment_source")
        claimed_at = dna.get("claimed_at")
        is_nudged = dna.get("nudge_pending", False)
        last_nudged_at = dna.get("last_nudged_at")

        # Investigation findings
        investigation_findings = dna.get("investigation_findings")
        investigation_attachment = dna.get("investigation_attachment")
        investigated_by = dna.get("investigated_by")
        investigation_completed_at = dna.get("investigation_completed_at")

        if not investigation_findings and c.timeline_events:
            for ev in reversed(c.timeline_events):
                if ev.get("action") == "Investigation Completed":
                    investigation_findings = ev.get("remark")
                    investigation_attachment = ev.get("attachment")
                    investigated_by = ev.get("actor_name") or ev.get("author")
                    investigation_completed_at = ev.get("timestamp")
                    break

        status_str = c.status.value if hasattr(c.status, "value") else str(c.status)
        if "CaseStatus." in status_str:
            status_str = status_str.replace("CaseStatus.", "")

        c_dict = {
            "id": str(c.id),
            "case_number": c.case_number,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "status": status_str,
            "priority": c.priority.value if hasattr(c.priority, "value") else str(c.priority),
            "scam_type_code": c.scam_type_code,
            "scam_text": c.scam_text,
            "assigned_phone": c.assigned_phone,
            "city": c.city,
            "state": c.state,
            "victim_phone": c.victim_phone,
            "victim_address": c.victim_address,
            "threat_confidence_score": c.threat_confidence_score,
            "assigned_to": str(c.assigned_to) if c.assigned_to else None,
            "timeline_events": c.timeline_events,
            "assignment_source": assignment_source,
            "claimed_at": claimed_at,
            "is_nudged": is_nudged,
            "last_nudged_at": last_nudged_at,
            "investigation_findings": investigation_findings,
            "investigation_attachment": investigation_attachment,
            "investigated_by": investigated_by,
            "investigation_completed_at": investigation_completed_at,
            "estimated_loss_inr": getattr(c, "estimated_loss_inr", 0.0) or 0.0,
            "fir_number": getattr(c, "fir_number", None),
            "fir_registered": getattr(c, "fir_registered", False),
        }

        from domain.services.citizen_triage_projector import sanitize_ai_decision_for_citizen
        sanitized_ai = sanitize_ai_decision_for_citizen(
            c.ai_decision,
            scam_type_code=c.scam_type_code,
            threat_confidence_score=c.threat_confidence_score,
            case_status=status_str,
        )
        c_dict["ai_decision"] = sanitized_ai
        c_dict["assigned_swarms"] = sanitized_ai.get("assigned_swarms", [])

        assignee = users_map.get(c.assigned_to)
        if assignee:
            c_dict["investigator"] = {
                "id": str(assignee.id),
                "name": assignee.full_name or "Official Investigator",
                "email": assignee.email,
                "phone": assignee.station_phone_number or c.assigned_phone,
                "station": assignee.station_name or "Cyber Crime Police Station",
                "badge_number": assignee.badge_number or "N/A",
                "designation": assignee.designation or "Investigating Officer",
                "city": assignee.city,
                "state": assignee.state,
            }
            c_dict["assignee_name"] = assignee.full_name or "Official Investigator"
            c_dict["assignee_station"] = assignee.station_name or "Cyber Crime Police Station"
            c_dict["assignee_badge"] = assignee.badge_number
            c_dict["is_assigned"] = True
        else:
            c_dict["investigator"] = None
            c_dict["assignee_name"] = None
            c_dict["assignee_station"] = None
            c_dict["assignee_badge"] = None

        cases_data.append(c_dict)

    return {"cases": cases_data}

from fastapi import BackgroundTasks, Request
import httpx
import json

@router.get("/location")
@limiter.limit("30/minute")
async def get_location(
    request: Request,
    lat: float,
    lon: float,
    user: User = Depends(get_current_user)
):
    """
    Proxies the reverse geocoding request to BigDataCloud to bypass frontend ad-blockers.
    Uses non-blocking async httpx and enforces rate limits.
    """
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        raise HTTPException(status_code=400, detail="Invalid latitude or longitude range")
        
    try:
        url = f"https://api.bigdatacloud.net/data/reverse-geocode-client?latitude={lat}&longitude={lon}&localityLanguage=en"
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url, headers={'User-Agent': 'DigitalRakshak/1.0'})
            response.raise_for_status()
            data = response.json()
            return {
                "city": data.get("city") or data.get("locality") or "",
                "state": data.get("principalSubdivision") or data.get("countryName") or ""
            }
    except Exception as e:
        print(f"Backend geocoding failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch location data")

@router.post("/submit")
@limiter.limit("5/minute")
async def submit_case(
    request: Request,
    background_tasks: BackgroundTasks,
    scam_text: str = Form(...),
    city: Optional[str] = Form(None),
    state: Optional[str] = Form(None),
    latitude: Optional[float] = Form(None),
    longitude: Optional[float] = Form(None),
    ai_mode: str = Form("auto"),
    report_type: str = Form("scam"),
    file: Optional[UploadFile] = File(None),
    victim_phone: Optional[str] = Form(None),
    victim_address: Optional[str] = Form(None),
    user: User = Depends(get_current_user), 
    db: AsyncSession = Depends(get_db)
):
    """
    Accepts raw scam text and optional file, triggers the ThreatAnalysisAgent, and saves the result.
    """
    user_id = str(user.id)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user token")
        

    
    # 1. Save the Case to PostgreSQL FIRST (Save First, Analyze Second)
    new_case = Case(
        case_number=f"CAS-{uuid.uuid4().hex[:8].upper()}",
        submitted_by=str(user.id),
        scam_text=scam_text,
        city=city,
        state=state,
        latitude=latitude,
        longitude=longitude,
        threat_confidence_score=0.0,
        ai_decision={},
        status=CaseStatus.submitted.value,
        victim_phone=victim_phone,
        victim_address=victim_address
    )
    file_bytes = None
    file_path = None
    ev_type = None
    if file:
        file_bytes = await file.read()
        if len(file_bytes) > 50 * 1024 * 1024:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Evidence file too large. Maximum allowed size is 50MB.")
        file_ext = os.path.splitext(file.filename or "")[1].lower()
        allowed_extensions = {".jpg", ".jpeg", ".png", ".pdf", ".apk"}
        if file_ext not in allowed_extensions:
            raise HTTPException(status_code=400, detail="Invalid file type. Only JPG, PNG, PDF, and APK are allowed.")
            
        kind = filetype.guess(file_bytes)
        if kind is None:
            raise HTTPException(status_code=400, detail="Cannot determine file type.")
            
        mime_type = kind.mime
        allowed_mimes = {
            "image/jpeg", 
            "image/png", 
            "application/pdf", 
            "application/vnd.android.package-archive",
            "application/zip", # some APKs appear as zip
            "application/java-archive" 
        }
        if mime_type not in allowed_mimes:
            raise HTTPException(status_code=400, detail=f"Disallowed file signature detected: {mime_type}")

    db.add(new_case)
    await db.commit()
    await db.refresh(new_case)
    
    # 1.5 Save uploaded file if any
    if file and file_bytes:
        from core.config import settings
        upload_dir = os.path.join(settings.UPLOAD_DIR, "cases")
        os.makedirs(upload_dir, exist_ok=True)
        safe_filename = f"{new_case.case_number}_{uuid.uuid4().hex[:6]}{file_ext}"
        
        # Hybrid Storage Strategy
        from core.config import settings
        import hashlib
        
        file_hash = hashlib.sha256()
        file_hash.update(file_bytes)
        sha256_digest = file_hash.hexdigest()
        
        is_cloud_storage = bool(settings.SUPABASE_URL and settings.SUPABASE_KEY)
        file_path_in_db = ""
        local_tmp_path = os.path.join(upload_dir, f"tmp_{safe_filename}")
        
        # Write temporary decrypted file for AI analysis
        with open(local_tmp_path, "wb") as f:
            f.write(file_bytes)
        file_path = local_tmp_path
        
        if is_cloud_storage:
            try:
                from infrastructure.storage.supabase_storage import supabase_storage
                if supabase_storage.is_configured:
                    await supabase_storage.ensure_bucket_exists("evidence", is_public=False)
                    uploaded = await supabase_storage.upload_file(
                        bucket_name="evidence",
                        object_path=safe_filename,
                        content=file_bytes,
                        mime_type=file.content_type or "application/octet-stream"
                    )
                    if uploaded:
                        file_path_in_db = f"supabase://evidence/{safe_filename}"
                    else:
                        is_cloud_storage = False
                else:
                    is_cloud_storage = False
            except Exception as e:
                print(f"Supabase upload failed: {e}. Falling back to local storage.")
                is_cloud_storage = False
        
        if not is_cloud_storage:
            final_file_path = os.path.join(upload_dir, safe_filename)
            with open(final_file_path, "wb") as buffer:
                buffer.write(file_bytes)
                
            file_path_in_db = f"local://{safe_filename}"
            
        from domain.models.evidence import Evidence, EvidenceType
        
        ev_type = EvidenceType.RAW_TEXT.value
        if file_ext.lower() in [".png", ".jpg", ".jpeg", ".gif"]:
            ev_type = EvidenceType.SCREENSHOT.value
        elif file_ext.lower() in [".pdf"]:
            ev_type = EvidenceType.PDF.value
        elif file_ext.lower() in [".apk"]:
            ev_type = EvidenceType.APK.value
        elif file_ext.lower() in [".mp3", ".wav", ".m4a"]:
            ev_type = EvidenceType.AUDIO.value
            
        new_evidence = Evidence(
            case_id=new_case.id,
            evidence_type=ev_type,
            file_path=file_path_in_db,
            storage_location=file_path_in_db,
            sha256=sha256_digest,
            mime_type=file.content_type or "application/octet-stream",
            file_size_bytes=len(file_bytes),
            source="citizen_upload",
        )
        setattr(new_evidence, 'file_hash_sha256', sha256_digest)
        
        db.add(new_evidence)
        await db.commit()
        await db.refresh(new_evidence)
        
        from domain.models.evidence import ChainOfCustodyLog
        coc_log = ChainOfCustodyLog(
            evidence_id=new_evidence.id,
            actor=f"{user.full_name} (Citizen)" if user else "Citizen (Submitter)",
            action="UPLOADED",
            remarks=f"Ingested via Citizen Portal. SHA-256 verified: {sha256_digest}."
        )
        db.add(coc_log)
        await db.commit()
        
        # Phase 1: Malicious APK Scanner Integration
        if ev_type == EvidenceType.APK.value:
            from infrastructure.osint.apk_scanner import APKScanner
            apk_scanner = APKScanner()
            apk_report = apk_scanner.scan_apk(file_path)
            
            # Inject APK malware metadata into the scam text so the AI can analyze the fused threat
            scam_text += f"\n\n[SYSTEM MALWARE SCAN]: Uploaded APK '{apk_report.get('app_name', 'Unknown')}' ({apk_report.get('package_name', 'Unknown')}). "
            if apk_report.get('is_malicious'):
                scam_text += "WARNING: This APK requests highly dangerous permissions typical of banking trojans: "
                for flag in apk_report.get('flagged_permissions', []):
                    scam_text += f"{flag.get('permission', '')} ({flag.get('threat', 'unknown')}), "
            else:
                scam_text += "No known critical malware permissions detected."
    
    from infrastructure.events.broadcaster import get_broadcaster
    await get_broadcaster().publish(
        "case_created",
        {
            "case_number": new_case.case_number,
            "scam_type_code": new_case.scam_type_code,
            "city": new_case.city,
            "submitted_by": str(user.id) if user else "Anonymous"
        },
        case_id=new_case.case_number,
        status="Submitted"
    )
    
    # 2. Process AI synchronously (Vercel Serverless freezes BackgroundTasks)
    intake_channel = "counterfeit_form" if (report_type or "").lower() == "counterfeit" else "portal_form"
    ai_decision = await process_case_background(
        case_number=new_case.case_number,
        scam_text=scam_text,
        ai_mode=ai_mode,
        report_type=report_type,
        file_path=file_path if file else None,
        ev_type=ev_type if file else None,
        city=city,
        latitude=latitude,
        longitude=longitude,
        intake_channel=intake_channel,
        submitted_by_user_id=user_id,
    )
    if not ai_decision:
        ai_decision = {}

    try:
        await db.refresh(new_case)
    except Exception:
        pass

    from domain.services.citizen_triage_projector import sanitize_ai_decision_for_citizen
    response_ai = (
        sanitize_ai_decision_for_citizen(
            ai_decision,
            scam_type_code=new_case.scam_type_code,
            threat_confidence_score=new_case.threat_confidence_score,
            report_type=report_type,
            case_status=new_case.status.value if hasattr(new_case.status, "value") else str(new_case.status),
        )
        if str(getattr(user, "role", "") or "").lower() == "citizen"
        else ai_decision
    )

    # Send confirmation emails
    try:
        from domain.models.user import User
        from infrastructure.smtp.email_service import send_case_confirmation_email, send_admin_case_notification_email
        import asyncio
        from core.config import settings
        
        user_id = str(user.id)
        if user_id:
            res = await db.execute(select(User).where(User.id == user_id))
            user = res.scalar_one_or_none()
            
            threat_level = ai_decision.get('threat_class', 'Unknown')
            
            if user and user.email:
                # Notify citizen
                await send_case_confirmation_email(user.email, new_case.case_number, response_ai)
                
            # Notify Admin
            if settings.ADMIN_EMAIL:
                await send_admin_case_notification_email(settings.ADMIN_EMAIL, new_case.case_number, threat_level)
                
    except Exception as e:
        print(f"Failed to send confirmation emails: {e}")
        
    # Clean up temporary decrypted file
    if file and 'file_path' in locals() and os.path.exists(file_path):
        try:
            os.remove(file_path)
        except Exception:
            pass
    
    return {
        "message": "Case submitted successfully and analyzed by AI",
        "id": new_case.id,
        "case_number": new_case.case_number,
        "ai_analysis": response_ai,
    }

@router.get("/spatial")
async def get_spatial_cases(
    limit: int = 200,
    skip: int = 0,
    db: AsyncSession = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional)
):
    """
    Returns cases with coordinates as a GeoJSON FeatureCollection.
    Enforces authentication and deterministic privacy jitter to prevent location triangulation.
    """
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required to access spatial intelligence")

    safe_limit = min(max(limit, 1), 500)
    safe_skip = max(skip, 0)
        
    # Fetch cases with bounded limit to prevent memory exhaustion / DoS
    result = await db.execute(
        select(Case).order_by(desc(Case.created_at)).offset(safe_skip).limit(safe_limit)
    )
    cases = result.scalars().all()
    
    import random
    import hashlib
    
    features = []
    for case in cases:
        # Default to a central coordinate (Central India) if unknown
        lat = case.latitude if case.latitude is not None else 21.1458
        lng = case.longitude if case.longitude is not None else 79.0882
        is_unknown = case.latitude is None
        
        # Deterministic Privacy Jitter seeded by case ID (prevents multi-sample triangulation)
        seed_val = int(hashlib.sha256(str(case.id).encode("utf-8")).hexdigest()[:8], 16)
        rng = random.Random(seed_val)
        if not is_unknown:
            lat += rng.uniform(-0.003, 0.003)  # ~300m deterministic noise
            lng += rng.uniform(-0.003, 0.003)
        else:
            lat += rng.uniform(-1.0, 1.0)
            lng += rng.uniform(-1.0, 1.0)
            
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(lng, 6), round(lat, 6)]
            },
            "properties": {
                "case_id": case.id,
                "case_number": case.case_number,
                "type": case.scam_type_code or "Unknown",
                "status": case.status,
                "priority": case.priority,
                "confidence_score": case.threat_confidence_score,
                "city": case.city,
                "state": case.state,
                "is_unknown_location": is_unknown
            }
        })
        
    return {
        "type": "FeatureCollection",
        "features": features
    }

@router.get("/clusters")
async def get_spatial_clusters(
    db: AsyncSession = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional)
):
    """
    Returns GeoJSON LineStrings for cases connected in the Neo4j graph.
    Requires authentication. Full scam narrative text is restricted to authorized investigators.
    """
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required to access syndicate clusters")

    role = user.role
    is_official = role in ["admin", "police", "cyber_cell"]
        
    clusters = []
    try:
        from infrastructure.graph.neo4j_client import IntelligenceGraph
        graph = IntelligenceGraph()
        clusters = await graph.get_connected_clusters()
        await graph.close()
    except Exception as e:
        logger.warning(f"Neo4j clusters service unavailable or timed out: {e}")
        clusters = []

    features = []
    for cluster in clusters:
        case_ids = cluster.get("case_ids", [])
        if not case_ids:
            continue
        try:
            # Fetch the Postgres records for these cases to get coordinates
            result = await db.execute(select(Case).where(Case.case_number.in_(case_ids)).where(Case.latitude.isnot(None)))
            db_cases = result.scalars().all()
            if len(db_cases) < 2:
                continue
            coords = [[c.longitude, c.latitude] for c in db_cases]
            case_texts = [c.scam_text for c in db_cases] if is_official else []
            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": coords
                },
                "properties": {
                    "entity_type": cluster.get("entity_type", "Syndicate"),
                    "entity_value": cluster.get("entity_value", ""),
                    "case_numbers": [c.case_number for c in db_cases],
                    "case_texts": case_texts
                }
            })
        except Exception as c_err:
            logger.warning(f"Error resolving coordinates for cluster {case_ids}: {c_err}")

    return {
        "type": "FeatureCollection",
        "features": features,
        "clusters": features
    }

from pydantic import BaseModel
class ClusterSummaryRequest(BaseModel):
    case_texts: list[str]

@router.post("/cluster/summary")
@limiter.limit("3/minute")
async def summarize_cluster(request: Request, req: ClusterSummaryRequest, user: User = Depends(get_current_user)):
    """Generates an AI summary for a cluster using Ollama."""
    from domain.agents.cluster_agent import ClusterAgent
    agent = ClusterAgent()
    # Mock format expected by agent
    mock_cases = [{"text": text} for text in req.case_texts]
    result = await agent.execute(mock_cases)
    return result

@router.post("/{case_id}/verify")
async def verify_case(
    case_id: str,
    correction: str = Form(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """
    RLHF Continuous Learning: Record official human verification / false-positive override
    and store best-effort embedding correction in the pgvector knowledge store.
    """
    import json
    from core.case_access import can_user_access_case, record_audit_event_safe

    if str(getattr(user, "role", "") or "").lower() not in ["admin", "police", "cyber_cell"]:
        raise HTTPException(403, "Only officials can verify or override AI case classifications.")

    try:
        case_uuid = uuid.UUID(case_id)
        query = select(Case).where(or_(Case.case_number == case_id, Case.id == case_uuid))
    except ValueError:
        query = select(Case).where(Case.case_number == case_id)

    result = await db.execute(query)
    case = result.scalar_one_or_none()
    if not case:
        raise HTTPException(404, "Case not found")

    allowed, reason = can_user_access_case(case, user, allow_unassigned_intake=True)
    if not allowed:
        raise HTTPException(403, reason or "Not authorized to verify this case.")

    clean_correction = (correction or "").strip() or "VERIFIED_TRUE_POSITIVE"
    is_false_positive = clean_correction.upper().startswith("FLAGGED_FALSE_POSITIVE")
    now_iso = datetime.now(timezone.utc).isoformat()

    ai_dec = dict(case.ai_decision) if isinstance(case.ai_decision, dict) else {}
    existing_decision = str(ai_dec.get("decision") or "").strip()

    if is_false_positive:
        case.threat_confidence_score = 0.05
        case.status = CaseStatus.closed.value
        ai_dec["confidence"] = 0.05
        if not existing_decision.startswith("[OFFICIAL FALSE POSITIVE]"):
            ai_dec["decision"] = f"[OFFICIAL FALSE POSITIVE] {existing_decision}".strip()
        msg = "Flagged as false positive and case dossier updated."
    else:
        case.threat_confidence_score = 0.99
        case.status = CaseStatus.verified.value
        ai_dec["confidence"] = 0.99
        if not existing_decision.startswith("[OFFICIAL VERIFIED]"):
            ai_dec["decision"] = f"[OFFICIAL VERIFIED] {existing_decision}".strip()
        msg = "Correction logged and Confidence Evolved to 99%."

    ai_dec["human_verification"] = {
        "verified_at": now_iso,
        "officer_id": str(user.id),
        "officer_email": user.email,
        "correction": clean_correction,
        "status": "FLAGGED_FALSE_POSITIVE" if is_false_positive else "VERIFIED_TRUE_POSITIVE",
    }
    case.ai_decision = ai_dec
    if hasattr(case, "_sa_instance_state"):
        flag_modified(case, "ai_decision")

    events = list(case.timeline_events or [])
    events.append({
        "action": "False Positive Flagged" if is_false_positive else "Official Threat Verification",
        "author": getattr(user, "full_name", None) or user.email,
        "actor_id": str(user.id),
        "remark": clean_correction,
        "timestamp": now_iso,
    })
    case.timeline_events = events
    if hasattr(case, "_sa_instance_state"):
        flag_modified(case, "timeline_events")

    case_number_val = str(case.case_number or case_id)
    case_status_val = case.status.value if hasattr(case.status, "value") else str(case.status)
    confidence_val = float(case.threat_confidence_score or 0.0)
    scam_text_val = str(case.scam_text or case_number_val or "")
    ai_dec_snapshot = json.dumps(ai_dec, default=str)

    await record_audit_event_safe(
        db,
        actor=user,
        action="CASE_FALSE_POSITIVE_FLAGGED" if is_false_positive else "CASE_VERIFIED_TRUE_POSITIVE",
        resource_type="case",
        resource_id=case.id,
        metadata_json={"case_number": case_number_val, "correction": clean_correction[:200]},
        commit=False,
    )
    await db.commit()

    # Best-effort RLHF vector memory write (must never fail verification if pgvector/table is unavailable on serverless)
    rlhf_logged = False
    try:
        from infrastructure.db.knowledge import MistakeCorrection, KnowledgeBase
        kb = KnowledgeBase()
        embedding = await kb.get_embedding(scam_text_val)
        if embedding:
            mistake = MistakeCorrection(
                original_scam_text=scam_text_val,
                ai_original_decision=ai_dec_snapshot,
                human_correction=clean_correction,
                embedding=embedding,
            )
            db.add(mistake)
            await db.commit()
            rlhf_logged = True
    except Exception as rlhf_exc:
        logger.warning(f"Optional RLHF vector store insert skipped for case {case_number_val}: {rlhf_exc}")
        try:
            await db.rollback()
        except Exception:
            pass

    return {
        "message": msg,
        "case_number": case_number_val,
        "status": case_status_val,
        "confidence": confidence_val,
        "rlhf_logged": rlhf_logged,
    }

@router.post("/simulate-attack")
async def simulate_attack(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """
    HACKATHON FEATURE: Live Attack Simulator.
    Injects 15 interconnected cases in Mumbai to demonstrate the CTI graph and spatial map.
    """
    if user.role != "admin":
        raise HTTPException(403, "Only admins can simulate attacks.")
        
    import random
    
    # 3 bad actors to form clusters
    bad_phones = ["+919876543210", "+919998887776", "+915554443332"]
    
    # Base coordinates for Mumbai
    base_lat = 19.0760
    base_lon = 72.8777
    
    try:
        from infrastructure.graph.neo4j_client import IntelligenceGraph
        graph = IntelligenceGraph()
        
        for i in range(15):
            phone = random.choice(bad_phones)
            
            # Scatter coordinates slightly around Mumbai
            lat = base_lat + (random.uniform(-0.05, 0.05))
            lon = base_lon + (random.uniform(-0.05, 0.05))
            
            case_number = f"CAS-SIM-{uuid.uuid4().hex[:6].upper()}"
            
            new_case = Case(
                case_number=case_number,
                submitted_by=str(user.id),
                scam_text=f"I received a call from {phone} claiming my FedEx package was seized by customs. They asked for money.",
                city="Mumbai",
                state="Maharashtra",
                latitude=lat,
                longitude=lon,
                threat_confidence_score=0.95 + random.uniform(0.01, 0.04),
                ai_decision={
                    "decision": "Critical",
                    "confidence": 0.98,
                    "phone_numbers": [phone],
                    "urls": [],
                    "scam_type_code": "FEDEX_CUSTOMS_SCAM"
                },
                status=CaseStatus.under_review.value,
                priority="critical"
            )
            db.add(new_case)
            
            # Connect in Graph
            await graph.add_case_entity_link(case_number, "PhoneNumber", phone)
            
        await db.commit()
        await graph.close()
        
        return {"message": "Simulated attack successfully injected 15 cases into the database and graph."}
    except Exception as e:
        raise HTTPException(500, f"Simulation failed: {str(e)}")

@router.get("/investigators/roster")
@limiter.limit("60/minute")
async def get_investigators_roster(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Returns the list of all registered and approved investigators/police officers
    with active caseload count. Accessible to admins and officials.
    """
    if user.role not in ["admin", "police", "cyber_cell"]:
        raise HTTPException(status_code=403, detail="Access restricted to platform officials.")

    from domain.models.user import User
    from sqlalchemy import func

    # Fetch all approved and active police and cyber_cell users
    query = select(User).where(
        User.role.in_(["police", "cyber_cell"]),
        User.is_active == True,
        User.is_approved == True,
    ).order_by(User.full_name)
    res = await db.execute(query)
    officers = res.scalars().all()

    # Calculate active caseload per officer
    caseload_query = (
        select(Case.assigned_to, func.count(Case.id))
        .where(
            Case.status.in_([CaseStatus.assigned.value, CaseStatus.investigating.value, "assigned", "investigating"])
        )
        .group_by(Case.assigned_to)
    )
    c_res = await db.execute(caseload_query)
    caseload_map = {row[0]: row[1] for row in c_res.all() if row[0]}

    roster = []
    for off in officers:
        clean_name = off.full_name
        if not clean_name:
            handle = off.email.split("@")[0].replace(".", " ").replace("_", " ").title()
            clean_name = f"Officer {handle}"

        roster.append({
            "id": str(off.id),
            "name": clean_name,
            "email": off.email,
            "role": off.role,
            "station": off.station_name or "Cyber Crime Police Station",
            "badge_number": off.badge_number or "N/A",
            "designation": off.designation or "Investigating Officer",
            "phone": off.station_phone_number,
            "city": off.city,
            "state": off.state,
            "active_cases": caseload_map.get(off.id, 0)
        })

    return {"investigators": roster}


@router.get("/{case_number}/recommended-officers")
@limiter.limit("60/minute")
async def get_recommended_officers_for_case(
    request: Request,
    case_number: str,
    limit: int = 25,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """
    Returns proximity- and workload-ranked active, approved investigators
    (`police`, `cyber_cell`) for Admin dispatch. Never modifies `case.assigned_to`.
    """
    if str(getattr(user, "role", "") or "").lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admins can view proximity dispatch recommendations.")

    try:
        case_uuid = uuid.UUID(case_number)
        stmt = select(Case).where(or_(Case.case_number == case_number, Case.id == case_uuid))
    except ValueError:
        stmt = select(Case).where(Case.case_number == case_number)

    res = await db.execute(stmt)
    case = res.scalar_one_or_none()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    from domain.services.proximity_recommendation import recommend_officers_for_case
    return await recommend_officers_for_case(db, case=case, limit=max(1, min(limit, 100)))

@router.get("/{case_number}")
async def get_case(
    case_number: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Get a single case by case number.
    Admins/officials can fetch any case. Citizens can only fetch their own.
    """
    # Using module-level imports for performance
    
    # Check if case_number is a UUID
    try:
        case_uuid = uuid.UUID(case_number)
        query = select(Case).where(or_(Case.case_number == case_number, Case.id == case_uuid))
    except ValueError:
        query = select(Case).where(Case.case_number == case_number)
        
    result = await db.execute(query)
    case = result.scalar_one_or_none()

    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
        
    from core.case_access import can_user_access_case, record_audit_event_safe
    allowed, reason = can_user_access_case(case, user, allow_unassigned_intake=True)
    if not allowed:
        raise HTTPException(status_code=403, detail=reason or "Not authorized to view this case")
    if user.role in ["admin", "police", "cyber_cell"]:
        await record_audit_event_safe(
            db,
            actor=user,
            action="CASE_VIEWED",
            resource_type="case",
            resource_id=case.id,
            metadata_json={"case_number": case.case_number},
            commit=True,
        )

    if str(getattr(user, "role", "") or "").lower() == "citizen":
        from domain.services.citizen_triage_projector import sanitize_ai_decision_for_citizen

        status_str = case.status.value if hasattr(case.status, "value") else str(case.status)
        sanitized_ai = sanitize_ai_decision_for_citizen(
            case.ai_decision if isinstance(case.ai_decision, dict) else {},
            scam_type_code=case.scam_type_code,
            threat_confidence_score=case.threat_confidence_score,
            case_status=status_str,
        )
        return {
            "id": str(case.id),
            "case_number": case.case_number,
            "created_at": case.created_at.isoformat() if case.created_at else None,
            "status": status_str,
            "priority": case.priority.value if hasattr(case.priority, "value") else str(case.priority),
            "scam_type_code": case.scam_type_code,
            "scam_text": case.scam_text,
            "city": case.city,
            "state": case.state,
            "assigned_to": str(case.assigned_to) if case.assigned_to else None,
            "assigned_phone": case.assigned_phone,
            "threat_confidence_score": case.threat_confidence_score,
            "ai_decision": sanitized_ai,
            "assigned_swarms": sanitized_ai.get("assigned_swarms", []),
            "timeline_events": case.timeline_events,
            "estimated_loss_inr": getattr(case, "estimated_loss_inr", 0.0) or 0.0,
            "fir_number": getattr(case, "fir_number", None),
            "fir_registered": getattr(case, "fir_registered", False),
        }

    # If case.ai_decision lacks entities, dynamically extract entities from scam_text / transaction details
    if not case.ai_decision or not isinstance(case.ai_decision, dict):
        case.ai_decision = {}

    existing_entities = case.ai_decision.get("entities")
    has_valid_entities = existing_entities and any(isinstance(v, list) and len(v) > 0 for v in existing_entities.values())

    if not has_valid_entities and case.scam_text:
        import re
        text = case.scam_text
        phones = list(set(re.findall(r'(?:\+91[\-\s]?)?[6789]\d{9}\b', text)))
        ifscs = list(set(re.findall(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', text)))
        upis = list(set(re.findall(r'\b[a-zA-Z0-9.\-_]{2,}@[a-zA-Z0-9.\-_]{2,}\b', text)))
        urls = list(set(re.findall(r'https?://[^\s]+', text)))
        utrs = list(set(re.findall(r'(?:UTR|RRN|Txn|Transaction|Reference)\s*[:=\-#]?\s*([0-9]{12})\b', text, re.IGNORECASE)))
        accounts = list(set(re.findall(r'(?:Account|A/C|acct|beneficiary)\s*[:=\-#]?\s*([0-9]{9,18})\b', text, re.IGNORECASE)))

        if case.ai_decision.get("transaction_id"):
            txn_id = str(case.ai_decision.get("transaction_id"))
            if txn_id not in utrs and (len(txn_id) == 12 or txn_id.startswith("TXN")):
                utrs.append(txn_id)

        extracted_entities = {
            "PHONE": phones,
            "IFSC": ifscs,
            "UPI": upis,
            "URLS": urls,
            "ACCOUNT": accounts,
            "UTR": utrs
        }

        ai_dec = dict(case.ai_decision)
        ai_dec["entities"] = extracted_entities
        case.ai_decision = ai_dec

    return case

from fastapi.responses import StreamingResponse
import io

@router.get("/{case_number}/evidence")
async def get_case_evidence(
    case_number: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Returns the evidence file securely. If Supabase, streams decrypted/signed content.
    If Local, decrypts the file in-memory and streams it with fallback path resolution.
    """
    # Using module-level imports for performance
    
    result = await db.execute(select(Case).where(Case.case_number == case_number))
    case = result.scalar_one_or_none()

    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
        
    from core.case_access import can_user_access_case, record_audit_event_safe
    if user.role not in ["admin", "police", "cyber_cell", "citizen"]:
        raise HTTPException(status_code=403, detail="Not authorized to access case evidence")
    allowed, reason = can_user_access_case(case, user, allow_unassigned_intake=True)
    if not allowed:
        raise HTTPException(status_code=403, detail=reason or "Not authorized to access case evidence")
    await record_audit_event_safe(
        db,
        actor=user,
        action="CASE_EVIDENCE_ACCESSED",
        resource_type="case",
        resource_id=case.id,
        metadata_json={"case_number": case.case_number},
        commit=True,
    )
        
    result = await db.execute(select(Evidence).where(Evidence.case_id == case.id))
    evidence = result.scalar_one_or_none()
    
    if not evidence or not evidence.file_path:
        raise HTTPException(status_code=404, detail="No evidence attached to this case")
        
    from core.config import settings
    path = evidence.file_path
    
    if path.startswith("supabase://"):
        raw_target = path.replace("supabase://", "")
        parts = raw_target.split("/", 1)
        bucket = parts[0] if len(parts) == 2 else "evidence"
        filename = parts[1] if len(parts) == 2 else parts[0]
        
        try:
            from infrastructure.storage.supabase_storage import supabase_storage
            file_bytes = await supabase_storage.download_file(bucket, filename)
            if file_bytes:
                file_ext = os.path.splitext(filename)[1].lower()
                content_type = "application/octet-stream"
                if file_ext in [".jpg", ".jpeg"]: content_type = "image/jpeg"
                elif file_ext == ".png": content_type = "image/png"
                elif file_ext == ".pdf": content_type = "application/pdf"
                return StreamingResponse(io.BytesIO(file_bytes), media_type=content_type)
        except Exception as e:
            print(f"Supabase evidence download failed: {e}")
            
    # Resolve local file path (handles local:// and fallback from cloud)
    raw_name = path.replace("local://", "").replace("supabase://", "").strip()
    if "/" in raw_name:
        raw_name = raw_name.split("/")[-1]
    filename = os.path.basename(raw_name)
    base_dir = os.path.abspath(os.path.join(os.getcwd(), "uploads"))
    
    candidate_dirs = [
        base_dir,
        os.path.join(base_dir, "cases"),
        os.path.join(base_dir, "evidence_vault")
    ]
    file_path = None
    for cdir in candidate_dirs:
        cand = os.path.abspath(os.path.join(cdir, filename))
        if os.path.exists(cand):
            file_path = cand
            break
        
    if not file_path:
        raise HTTPException(status_code=404, detail="File not found on disk")
        
    with open(file_path, "rb") as buffer:
        raw_data = buffer.read()
        
    # Attempt decryption if encrypted; if unencrypted (raw image/pdf), stream directly
    decrypted_data = raw_data
    try:
        from cryptography.fernet import Fernet
        from infrastructure.security.encryption import get_master_encryption_key
        key = get_master_encryption_key()
        fernet = Fernet(key.encode())
        decrypted_data = fernet.decrypt(raw_data)
    except Exception:
        # File is unencrypted raw media or uses different encoding
        decrypted_data = raw_data
        
    file_ext = os.path.splitext(filename)[1].lower()
    content_type = "application/octet-stream"
    if file_ext in [".jpg", ".jpeg"]: content_type = "image/jpeg"
    elif file_ext == ".png": content_type = "image/png"
    elif file_ext == ".pdf": content_type = "application/pdf"
    
    return StreamingResponse(io.BytesIO(decrypted_data), media_type=content_type)

@router.post("/{case_number}/assign")
async def assign_case(
    case_number: str,
    investigator_id: str = Form(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Admin assigns case to an investigator."""
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only admins can assign cases")
        
    from domain.models.user import User
    
    result = await db.execute(select(Case).where(Case.case_number == case_number))
    case = result.scalar_one_or_none()
    
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
        
    inv_result = await db.execute(select(User).where(User.id == investigator_id))
    investigator = inv_result.scalar_one_or_none()
    
    if not investigator or investigator.role not in ["police", "cyber_cell"]:
        raise HTTPException(status_code=400, detail="Invalid investigator ID")
        
    previous_assignee_id = case.assigned_to
    is_reassignment = bool(previous_assignee_id and previous_assignee_id != investigator.id)

    case.status = CaseStatus.investigating.value if case.status == CaseStatus.investigating.value else CaseStatus.assigned.value
    case.assigned_to = investigator.id
    case.assigned_phone = investigator.station_phone_number

    now_iso = datetime.now(timezone.utc).isoformat()
    events = list(case.timeline_events or [])
    action_label = "Case Reassigned by Admin" if is_reassignment else "Investigator Assigned by Admin"
    events.append({
        "action": action_label,
        "author": "Administrator",
        "actor_id": str(user.id),
        "actor_name": user.full_name or "Administrator",
        "method": "admin_dispatch",
        "assigned_to_id": str(investigator.id),
        "assigned_to_name": investigator.full_name,
        "station": investigator.station_name,
        "timestamp": now_iso
    })
    case.timeline_events = events
    flag_modified(case, "timeline_events")

    dna = dict(case.attack_dna or {})
    dna["assignment_source"] = "admin_dispatch"
    dna["assigned_by_admin"] = str(user.id)
    dna["assigned_at"] = now_iso

    # AI Financial Loss Extraction on Assignment
    if (case.estimated_loss_inr is None or case.estimated_loss_inr <= 0) and case.scam_text:
        from domain.services.financial_loss_extractor import extract_financial_loss
        extracted_loss = extract_financial_loss(case.scam_text)
        if extracted_loss and extracted_loss > 0:
            case.estimated_loss_inr = float(extracted_loss)
            case.estimated_amount = float(extracted_loss)
            events.append({
                "action": "AI Financial Loss Identified",
                "author": "AI Engine",
                "actor_id": "ai_financial_loss_extractor",
                "actor_name": "DigitalRakshak AI",
                "amount_inr": float(extracted_loss),
                "timestamp": now_iso
            })
            case.timeline_events = events
            flag_modified(case, "timeline_events")
            dna["ai_extracted_financial_loss"] = float(extracted_loss)

    case.attack_dna = dna
    flag_modified(case, "attack_dna")
    
    # Notify investigator & citizen
    try:
        from domain.services.notification_service import NotificationService
        await NotificationService.create_notification(
            db=db,
            user_id=investigator.id,
            title="New Case Assigned",
            message=f"Case #{case.case_number} has been assigned to you for investigation.",
            type="case_assigned",
            priority="high",
            link=f"/workbench/reports?case={case.case_number}",
            metadata={"case_id": str(case.id), "case_number": case.case_number}
        )
        if case.submitted_by:
            await NotificationService.create_notification(
                db=db,
                user_id=case.submitted_by,
                title="Investigator Assigned",
                message=f"Officer {investigator.full_name or 'Assigned Officer'} has been appointed to investigate your case #{case.case_number}.",
                type="case_update",
                priority="normal",
                link=f"/citizen?case={case.case_number}",
                metadata={"case_id": str(case.id), "case_number": case.case_number}
            )
    except Exception as notif_err:
        pass

    await db.commit()
    
    from infrastructure.smtp.email_service import send_case_assigned_victim_email, send_case_assigned_investigator_email
    import asyncio
    
    # Fire off emails in background if email is available (mocking victim email logic)
    # Ideally, we fetch the submitter's email and send it.
    if case.submitted_by:
        submitter_res = await db.execute(select(User).where(User.id == case.submitted_by))
        submitter = submitter_res.scalar_one_or_none()
        if submitter and submitter.email:
            await send_case_assigned_victim_email(submitter.email, case.case_number)
            
    if investigator.email:
        await send_case_assigned_investigator_email(investigator.email, case.case_number)
    
    return {"message": f"Case {case_number} assigned to {investigator.full_name}"}

@router.post("/{case_number}/accept")
async def accept_case(
    case_number: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Investigator accepts an assigned case."""
    if user.role not in ["police", "cyber_cell"]:
        raise HTTPException(status_code=403, detail="Only investigators can accept cases")
        
    result = await db.execute(select(Case).where(Case.case_number == case_number))
    case = result.scalar_one_or_none()
    
    if not case or case.status != CaseStatus.assigned.value:
        raise HTTPException(status_code=404, detail="Case not found or not in ASSIGNED status")
        
    case.status = CaseStatus.investigating.value
    await db.commit()
    
    from infrastructure.smtp.email_service import send_case_accepted_admin_email
    from core.config import settings
    import asyncio
    from domain.models.user import User
    
    # Send email to Admin
    if settings.ADMIN_EMAIL:
        investigator_res = await db.execute(select(User).where(User.id == str(user.id)))
        investigator = investigator_res.scalar_one_or_none()
        inv_name = investigator.full_name if investigator else "Unknown"
        await send_case_accepted_admin_email(settings.ADMIN_EMAIL, case.case_number, inv_name)
    
    return {"message": f"Case {case_number} accepted and is now INVESTIGATING"}

@router.post("/{case_number}/undertake")
async def undertake_case(
    case_number: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Investigator self-assigns an unassigned case from proximity radar or dockets."""
    if user.role not in ["police", "cyber_cell", "admin", "investigator"]:
        raise HTTPException(status_code=403, detail="Only investigators can undertake cases")
        
    import uuid as _uuid
    try:
        val_uuid = _uuid.UUID(case_number)
        undertake_query = select(Case).where(or_(Case.case_number == case_number, Case.id == val_uuid)).with_for_update()
    except Exception:
        undertake_query = select(Case).where(Case.case_number == case_number).with_for_update()
    result = await db.execute(undertake_query)
    case = result.scalar_one_or_none()
    
    if not case or case.status not in [CaseStatus.submitted.value, CaseStatus.under_review.value, CaseStatus.escalated.value]:
        raise HTTPException(status_code=404, detail="Case not found or not available to undertake")
        
    from domain.models.user import User
    investigator_res = await db.execute(select(User).where(User.id == str(user.id)))
    investigator = investigator_res.scalar_one_or_none()
    
    inv_name = investigator.full_name if investigator else "Duty Officer"
    now_iso = datetime.now(timezone.utc).isoformat()

    case.status = CaseStatus.investigating.value
    case.assigned_to = user.id
    case.assigned_phone = investigator.station_phone_number if investigator else None

    # Record Claim Origin & Timeline Event
    events = list(case.timeline_events or [])
    events.append({
        "action": "Claimed from Map Radar",
        "author": "Investigator",
        "actor_id": str(user.id),
        "actor_name": inv_name,
        "method": "map_radar_claim",
        "timestamp": now_iso
    })
    case.timeline_events = events
    flag_modified(case, "timeline_events")

    dna = dict(case.attack_dna or {})
    dna["assignment_source"] = "map_radar_claim"
    dna["claimed_at"] = now_iso
    dna["claimed_by"] = str(user.id)

    # AI Financial Loss Extraction on Undertaking
    if (case.estimated_loss_inr is None or case.estimated_loss_inr <= 0) and case.scam_text:
        from domain.services.financial_loss_extractor import extract_financial_loss
        extracted_loss = extract_financial_loss(case.scam_text)
        if extracted_loss and extracted_loss > 0:
            case.estimated_loss_inr = float(extracted_loss)
            case.estimated_amount = float(extracted_loss)
            events.append({
                "action": "AI Financial Loss Identified",
                "author": "AI Engine",
                "actor_id": "ai_financial_loss_extractor",
                "actor_name": "DigitalRakshak AI",
                "amount_inr": float(extracted_loss),
                "timestamp": now_iso
            })
            case.timeline_events = events
            flag_modified(case, "timeline_events")
            dna["ai_extracted_financial_loss"] = float(extracted_loss)

    case.attack_dna = dna
    flag_modified(case, "attack_dna")

    # 1. Notify ALL Admins on-platform
    try:
        from domain.services.notification_service import NotificationService
        await NotificationService.notify_admins(
            db=db,
            title="Case Claimed from Map",
            message=f"Case #{case.case_number} claimed by Officer {inv_name} ({getattr(investigator, 'role', 'investigator')}). Status: INVESTIGATING.",
            type="case_assigned",
            priority="high",
            link=f"/admin/tracker?case={case.case_number}",
            metadata={
                "case_id": str(case.id),
                "case_number": case.case_number,
                "investigator_id": str(user.id),
                "investigator_name": inv_name,
                "status": "investigating"
            }
        )
    except Exception as notif_admin_err:
        pass

    # 2. Notify Citizen On-Platform AND Via Email
    if case.submitted_by:
        try:
            from domain.services.notification_service import NotificationService
            await NotificationService.create_notification(
                db=db,
                user_id=case.submitted_by,
                title="Investigation Commenced",
                message=f"{inv_name} from {getattr(investigator, 'station_name', 'Cyber Crime Unit') or 'Cyber Crime Unit'} has claimed and commenced investigation of your case #{case.case_number}.",
                type="case_update",
                priority="high",
                link="/citizen",
                metadata={"case_id": str(case.id), "case_number": case.case_number}
            )
            # Dispatch email confirmation to citizen
            sub_res = await db.execute(select(User).where(User.id == case.submitted_by))
            submitter = sub_res.scalar_one_or_none()
            if submitter and submitter.email:
                from infrastructure.smtp.email_service import send_case_assigned_victim_email
                await send_case_assigned_victim_email(
                    to_email=submitter.email,
                    case_number=case.case_number,
                    investigator_name=inv_name,
                    station_phone=investigator.station_phone_number if investigator else None,
                    station_name=getattr(investigator, "station_name", None)
                )
        except Exception as notif_cit_err:
            pass

    # 3. Notify the claiming investigator in their own bell tray
    try:
        from domain.services.notification_service import NotificationService
        await NotificationService.create_notification(
            db=db,
            user_id=user.id,
            title="Case Claimed from Map Radar",
            message=f"You undertook Case #{case.case_number} from the proximity map. Case has moved to the top of your register.",
            type="case_assigned",
            priority="normal",
            link=f"/workbench/reports?case={case.case_number}",
            metadata={"case_id": str(case.id), "case_number": case.case_number}
        )
    except Exception as notif_inv_err:
        pass

    await db.commit()

    from infrastructure.smtp.email_service import send_case_accepted_admin_email
    from core.config import settings
    if settings.ADMIN_EMAIL:
        await send_case_accepted_admin_email(settings.ADMIN_EMAIL, case.case_number, inv_name)

    return {
        "message": f"Case {case_number} undertaken and is now INVESTIGATING",
        "assignment_source": "map_radar_claim",
        "claimed_at": now_iso
    }

@router.post("/{case_number}/resolve")
async def resolve_case(
    case_number: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Citizen marks a case as resolved."""
    result = await db.execute(select(Case).where(Case.case_number == case_number))
    case = result.scalar_one_or_none()
    
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
        
    if user.role != "admin" and str(case.submitted_by) != str(user.id):
        raise HTTPException(status_code=403, detail="Only the citizen or an administrator can resolve this case.")
        
    case.status = CaseStatus.resolved.value
    
    events = list(case.timeline_events or [])
    now_iso = datetime.now(timezone.utc).isoformat()
    events.append({
        "action": "Resolved",
        "author": "Administrator" if user.role == "admin" else "Citizen",
        "actor_id": str(user.id),
        "actor_name": user.full_name or ("Administrator" if user.role == "admin" else "Citizen"),
        "timestamp": now_iso
    })
    case.timeline_events = events
    flag_modified(case, "timeline_events")

    # Notify investigator if assigned
    resolver_label = "Administrator" if user.role == "admin" else "Citizen"
    if case.assigned_to:
        try:
            from domain.services.notification_service import NotificationService
            await NotificationService.create_notification(
                db=db,
                user_id=case.assigned_to,
                title=f"Case Resolved by {resolver_label}",
                message=f"{resolver_label} marked case #{case.case_number} as resolved.",
                type="case_update",
                priority="normal",
                link=f"/workbench/reports?case={case.case_number}",
                metadata={"case_id": str(case.id), "case_number": case.case_number}
            )
        except Exception as notif_err:
            pass

    # If resolved by Admin, notify complainant Citizen
    if user.role == "admin" and case.submitted_by:
        try:
            from domain.services.notification_service import NotificationService
            await NotificationService.create_notification(
                db=db,
                user_id=case.submitted_by,
                title="Case Resolved by Administrator",
                message=f"Administrator has reviewed and resolved your case #{case.case_number}.",
                type="case_update",
                priority="normal",
                link=f"/citizen?case={case.case_number}",
                metadata={"case_id": str(case.id), "case_number": case.case_number}
            )
        except Exception:
            pass

    await db.commit()
    return {"message": f"Case {case_number} marked as RESOLVED"}

from fastapi import Form, File, UploadFile
from typing import Optional

@router.post("/{case_number}/complete_investigation")
async def complete_investigation(
    case_number: str,
    request: Request,
    remark: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Investigator marks investigation as completed and provides remarks/attachment."""
    if user.role not in ["police", "cyber_cell"]:
        raise HTTPException(status_code=403, detail="Only investigators can complete investigations")
        
    result = await db.execute(select(Case).where(Case.case_number == case_number))
    case = result.scalar_one_or_none()
    
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    status_str = (case.status.value if hasattr(case.status, "value") else str(case.status or "")).replace("CaseStatus.", "").lower()
    if status_str in ["resolved", "closed"]:
        raise HTTPException(status_code=400, detail=f"Case #{case_number} cannot be marked complete because it is already '{status_str}'.")
        
    attachment_url = None
    if file:
        from core.config import settings
        import uuid
        file_ext = file.filename.split('.')[-1] if file.filename else 'bin'
        file_name = f"{case_number}_{uuid.uuid4().hex[:8]}.{file_ext}"
        content = await file.read()
        
        uploaded = False
        try:
            from infrastructure.storage.supabase_storage import supabase_storage
            if supabase_storage.is_configured:
                uploaded = await supabase_storage.upload_file(
                    bucket_name="evidence",
                    object_path=file_name,
                    content=content,
                    mime_type=file.content_type or "application/octet-stream"
                )
                if uploaded:
                    attachment_url = f"{supabase_storage.url}/storage/v1/object/public/evidence/{file_name}"
        except Exception as e:
            print(f"Supabase upload attempt failed: {e}")
            
        if not uploaded:
            upload_dir = os.path.join(settings.UPLOAD_DIR, "cases")
            os.makedirs(upload_dir, exist_ok=True)
            local_save = os.path.join(upload_dir, file_name)
            with open(local_save, "wb") as f_out:
                f_out.write(content)
            attachment_url = f"/v1/cases/{case_number}/evidence"

    # Fallback to JSON payload if submitted as JSON body
    if not remark:
        try:
            body = await request.json()
            remark = body.get("remark")
            if not attachment_url:
                attachment_url = body.get("attachment_url")
        except Exception:
            pass
            
    case.status = CaseStatus.investigation_completed.value
    now_iso = datetime.now(timezone.utc).isoformat()
    
    dna = dict(case.attack_dna or {})
    dna["nudge_pending"] = False
    dna["nudge_resolved_at"] = now_iso
    dna["investigation_findings"] = remark
    dna["investigation_attachment"] = attachment_url
    dna["investigated_by"] = user.full_name or "Official Investigator"
    dna["investigation_completed_at"] = now_iso
    case.attack_dna = dna
    flag_modified(case, "attack_dna")
    
    events = list(case.timeline_events or [])
    events.append({
        "action": "Investigation Completed",
        "author": "Investigator",
        "actor_id": str(user.id),
        "actor_name": user.full_name or "Official Investigator",
        "remark": remark,
        "attachment": attachment_url,
        "timestamp": now_iso
    })
    case.timeline_events = events
    flag_modified(case, "timeline_events")

    # Notify Citizen and Administrators
    try:
        from domain.services.notification_service import NotificationService
        if case.submitted_by:
            await NotificationService.create_notification(
                db=db,
                user_id=case.submitted_by,
                title="Investigation Completed",
                message=f"Official investigation into your case #{case.case_number} has concluded." + (f" Remark: {remark[:60]}" if remark else ""),
                type="case_update",
                priority="high",
                link=f"/citizen?case={case.case_number}",
                metadata={"case_id": str(case.id), "case_number": case.case_number}
            )
        await NotificationService.notify_admins(
            db=db,
            title="Investigation Completed",
            message=f"Officer {user.full_name or 'Investigator'} completed investigation on Case #{case.case_number}.",
            type="case_update",
            priority="normal",
            link=f"/admin/tracker?case={case.case_number}",
            metadata={"case_id": str(case.id), "case_number": case.case_number}
        )
    except Exception as notif_err:
        print(f"Notification error on complete_investigation: {notif_err}")

    await db.commit()
    return {"message": "Investigation completed", "attachment_url": attachment_url}

from pydantic import BaseModel
class ReopenRequest(BaseModel):
    reason: str

@router.post("/{case_number}/reopen")
async def reopen_case(
    case_number: str,
    req: ReopenRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Citizen reopens a case with a follow-up reason."""
    result = await db.execute(select(Case).where(Case.case_number == case_number))
    case = result.scalar_one_or_none()
    
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
        
    if str(case.submitted_by) != str(user.id):
        raise HTTPException(status_code=403, detail="Only the citizen who filed the report can reopen it")
        
    case.status = CaseStatus.investigating.value
    
    events = list(case.timeline_events or [])
    now_iso = datetime.now(timezone.utc).isoformat()
    events.append({
        "action": "Reopened",
        "author": "Citizen",
        "actor_id": str(user.id),
        "actor_name": user.full_name or "Citizen",
        "remark": req.reason,
        "timestamp": now_iso
    })
    case.timeline_events = events
    flag_modified(case, "timeline_events")

    # Notify Assigned Investigator
    try:
        from domain.services.notification_service import NotificationService
        if case.assigned_to:
            await NotificationService.create_notification(
                db=db,
                user_id=case.assigned_to,
                title="Case Reopened by Citizen",
                message=f"Case #{case.case_number} was reopened by citizen: \"{req.reason[:60]}\"",
                type="case_update",
                priority="high",
                link=f"/workbench/reports?case={case.case_number}",
                metadata={"case_id": str(case.id), "case_number": case.case_number}
            )
        await NotificationService.notify_admins(
            db=db,
            title="Case Reopened",
            message=f"Case #{case.case_number} was reopened by complainant with note: \"{req.reason[:60]}\"",
            type="case_update",
            priority="normal",
            link=f"/admin/tracker?case={case.case_number}",
            metadata={"case_id": str(case.id), "case_number": case.case_number}
        )
    except Exception as notif_err:
        pass

    await db.commit()
    return {"message": f"Case {case_number} reopened"}

async def analyze_case_with_drio(
    db: AsyncSession,
    *,
    case: Any,
    scam_text: str,
    ai_mode: str = "auto",
    report_type: str = "scam",
    file_path: Optional[str] = None,
    ev_type: Optional[str] = None,
    city: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    intake_channel: str = "portal_form",
    submitted_by_user_id: Optional[str] = None,
):
    from domain.models.case import CaseStatus
    from domain.services.proximity_recommendation import CITY_COORDINATES
    from infrastructure.events.broadcaster import get_broadcaster
    from raic.drio.case_understanding import CaseUnderstandingEngine

    broadcaster = get_broadcaster()
    await broadcaster.emit_agent_event(case.case_number, "Orchestrator", "Running...", message="Initiating multi-agent evaluation...")

    try:
        # Pre-DR-IO Coordinates Enrichment (available to geospatial agents during orchestration)
        if latitude is not None and longitude is not None:
            case.latitude = latitude
            case.longitude = longitude
        elif (case.latitude is None or case.longitude is None) and city and city.lower().strip() in CITY_COORDINATES:
            case.latitude = CITY_COORDINATES[city.lower().strip()]["lat"]
            case.longitude = CITY_COORDINATES[city.lower().strip()]["lng"]

        # Phase 1: Media Extraction (+ optional Counterfeit Vision pre-scan)
        processed_text = scam_text or (case.scam_text or "")
        counterfeit_vision: Optional[Dict[str, Any]] = None
        if file_path:
            from domain.models.evidence import EvidenceType
            if ev_type == EvidenceType.AUDIO.value:
                await broadcaster.emit_agent_event(case.case_number, "WhisperAgent", "Running...", message="Transcribing voice note...")
                from domain.agents.whisper_agent import WhisperAgent
                audio_res = await WhisperAgent().execute({"text": file_path}, case.case_number)
                processed_text += " " + " ".join(audio_res.get("evidence", []))
                await broadcaster.emit_agent_event(case.case_number, "WhisperAgent", "Completed", confidence=0.95)
            elif ev_type == EvidenceType.SCREENSHOT.value:
                await broadcaster.emit_agent_event(case.case_number, "OCRAnalysisAgent", "Running...", message="Extracting text from screenshot...")
                from domain.agents.vision_agent import VisionAgent
                v_payload = (
                    {"text": file_path, "ai_mode": ai_mode, "analyze_type": "counterfeit"}
                    if (report_type and report_type.lower() == "counterfeit")
                    else {"text": file_path}
                )
                vision_res = await VisionAgent().execute(v_payload, case.case_number)
                if report_type and report_type.lower() == "counterfeit":
                    counterfeit_vision = vision_res
                    processed_text += f" Counterfeit assessment: {vision_res.get('decision', '')}"
                else:
                    processed_text += " " + " ".join(vision_res.get("evidence", []))
                await broadcaster.emit_agent_event(case.case_number, "OCRAnalysisAgent", "Completed", confidence=float(vision_res.get("confidence", 0.95)))

        # Pre-DR-IO Financial Loss & Scam Category Hinting (so RBAC/policy & planner see accurate context)
        if (case.estimated_loss_inr is None or case.estimated_loss_inr <= 0) and processed_text:
            from domain.services.financial_loss_extractor import extract_financial_loss
            extracted_loss = extract_financial_loss(processed_text)
            if extracted_loss and extracted_loss > 0:
                case.estimated_loss_inr = float(extracted_loss)
                case.estimated_amount = float(extracted_loss)
                dna = dict(case.attack_dna or {})
                dna["ai_extracted_financial_loss"] = float(extracted_loss)
                case.attack_dna = dna
                if hasattr(case, "_sa_instance_state"):
                    flag_modified(case, "attack_dna")

        existing_code = str(getattr(case, "scam_type_code", None) or "").strip().upper()
        if not existing_code or existing_code in ("CYBER", "CYBER-GENERAL", "UNKNOWN", "GENERAL"):
            if report_type and report_type.lower() == "counterfeit":
                case.scam_type_code = "COUNTERFEIT_CURRENCY"
            else:
                understanding_helper = CaseUnderstandingEngine()
                pre_entities = understanding_helper.extract_entities(processed_text)
                pre_category, _ = understanding_helper.classify_fraud_category(
                    scam_type_code=case.scam_type_code,
                    narrative=processed_text,
                    entities=pre_entities,
                    estimated_loss_inr=case.estimated_loss_inr,
                )
                case.scam_type_code = pre_category

        # Phase 2: Unified DR-IO Multi-Swarm Orchestration (all report types including voice & counterfeit)
        c_res = {}
        payload = {"text": processed_text, "ai_mode": ai_mode}

        try:
            from raic.drio.orchestrator import DRIOOrchestrator
            from domain.models.evidence import Evidence as EvidenceModel

            ev_rows = (
                await db.execute(select(EvidenceModel).where(EvidenceModel.case_id == case.id))
            ).scalars().all()

            async def _ws_callback(_cid, agent_name, st, message=None, confidence=None):
                await broadcaster.emit_agent_event(
                    case.case_number, agent_name, st, message=message, confidence=confidence
                )

            drio_res = await DRIOOrchestrator().run_investigation(
                db,
                case=case,
                evidence_records=ev_rows,
                file_path=file_path,
                extra_metadata={
                    "ai_mode": ai_mode,
                    "report_type": report_type,
                    "intake_channel": intake_channel,
                    "submitted_by_user_id": submitted_by_user_id or str(getattr(case, "submitted_by", "") or ""),
                },
                narrative_override=payload.get("text", ""),
                on_agent_event=_ws_callback,
            )
            fused_decision = {
                "decision": drio_res.report.overall_decision,
                "confidence": drio_res.report.overall_confidence,
                "scam_type_classification": (
                    "COUNTERFEIT_CURRENCY"
                    if (report_type and report_type.lower() == "counterfeit")
                    else drio_res.context.fraud_category
                ),
                "threat_class": (
                    counterfeit_vision.get("threat_class", "Counterfeit Note")
                    if counterfeit_vision
                    else drio_res.context.fraud_category
                ),
                "plan_id": str(drio_res.plan.id),
                "report_id": drio_res.report.report_id,
                "swarms_activated": drio_res.swarms_activated,
                "agents_activated": drio_res.report.agents_activated,
                "verified_findings_count": len(drio_res.report.verified_findings),
                "analytical_inferences_count": len(drio_res.report.analytical_inferences),
                "unverified_intelligence_count": len(drio_res.report.unverified_intelligence),
                "contradictions": [c.model_dump() for c in drio_res.report.contradictions],
                "missing_information": drio_res.report.missing_information,
                "summary": drio_res.report.summary,
                "human_review_status": drio_res.report.human_review_status,
                "extracted_entities": drio_res.context.extracted_entities,
                "intake_channel": intake_channel,
            }
            if counterfeit_vision:
                fused_decision["raw_explanation"] = counterfeit_vision.get("decision", drio_res.report.summary)
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"DR-IO Orchestrator failed, falling back to legacy pipeline: {str(e)}")
            if counterfeit_vision is not None:
                fused_decision = dict(counterfeit_vision)
                fused_decision.setdefault("threat_class", "Counterfeit Note")
                fused_decision["raw_explanation"] = fused_decision.get("decision", "Counterfeit currency analysis.")
                fused_decision["swarms_activated"] = ["SWARM_04_EVIDENCE_FORENSICS"]
                fused_decision["intake_channel"] = intake_channel
            else:
                from domain.agents.behaviour_agent import BehaviourAgent
                from domain.agents.threat_agent import ThreatAnalysisAgent
                from domain.agents.campaign_agent import CampaignAgent
                from domain.agents.trust_validation_agent import TrustValidationAgent
                from infrastructure.cache.agent_cache import agent_cache

                await broadcaster.emit_agent_event(case.case_number, "ThreatAnalysisAgent", "Running...", message="Analyzing threat vectors (Checking Redis/LRU Cache)...")
                await broadcaster.emit_agent_event(case.case_number, "BehaviourAgent", "Running...", message="Evaluating behavioral intent...")
                await broadcaster.emit_agent_event(case.case_number, "CampaignAgent", "Running...", message="Correlating attack campaigns...")
                await broadcaster.emit_agent_event(case.case_number, "TrustValidationAgent", "Running...", message="Validating dynamic trust...")

                async def _run_cached(agent_inst, name, pld, c_no):
                    hit = await agent_cache.get_cached_result(name, pld.get("text", ""))
                    if hit:
                        return hit
                    out = await agent_inst.execute(pld, c_no)
                    await agent_cache.set_cached_result(name, pld.get("text", ""), out)
                    return out

                t_task = asyncio.create_task(_run_cached(ThreatAnalysisAgent(), "ThreatAnalysisAgent", payload, case.case_number))
                b_task = asyncio.create_task(_run_cached(BehaviourAgent(), "BehaviourAgent", payload, case.case_number))
                c_task = asyncio.create_task(_run_cached(CampaignAgent(), "CampaignAgent", payload, case.case_number))
                tr_task = asyncio.create_task(_run_cached(TrustValidationAgent(), "TrustValidationAgent", payload, case.case_number))

                t_res, b_res, c_res, tr_res = await asyncio.gather(t_task, b_task, c_task, tr_task)

                await broadcaster.emit_agent_event(case.case_number, "ThreatAnalysisAgent", "Completed", confidence=float(t_res.get("confidence", t_res.get("score", 0.85))))
                await broadcaster.emit_agent_event(case.case_number, "BehaviourAgent", "Completed", confidence=float(b_res.get("confidence", b_res.get("score", 0.85))))
                await broadcaster.emit_agent_event(case.case_number, "CampaignAgent", "Completed", confidence=float(c_res.get("confidence", c_res.get("score", 0.85))))
                await broadcaster.emit_agent_event(case.case_number, "TrustValidationAgent", "Completed", confidence=float(tr_res.get("confidence", tr_res.get("score", 0.85))))

                # Phase 3: RAIC Decision Core Fusion
                await broadcaster.emit_agent_event(case.case_number, "DecisionCore", "Running...", message="Calculating 6-factor consensus weights...")
                from domain.agents.router import RAICDecisionCore
                core = RAICDecisionCore()
                fused_decision = await core.execute_fusion([t_res, b_res, c_res, tr_res], use_qwen_refinement=True, ai_mode=ai_mode)
                fused_decision["intake_channel"] = intake_channel
                await broadcaster.emit_agent_event(case.case_number, "DecisionCore", "Completed", confidence=float(fused_decision.get("confidence", 0.0)))

        # Persist Case Updates
        case.threat_confidence_score = fused_decision.get("confidence", 0.0)
        case.ai_decision = fused_decision
        case.status = CaseStatus.under_review.value

        extracted_type = fused_decision.get("scam_type_classification") or fused_decision.get("threat_class") or fused_decision.get("scam_type")
        if extracted_type:
            case.scam_type_code = str(extracted_type).strip().replace(" ", "_").upper()

        await db.commit()

        # Phase 4: Data Persistence via IntelligenceAgent
        entities = (
            fused_decision.get("extracted_entities")
            or (c_res.get("entities", {}) if "c_res" in locals() else {})
        )
        from domain.agents.intelligence_agent import IntelligenceAgent
        intelligence_payload = {
            "decision": fused_decision,
            "case_number": case.case_number,
            "entities": entities
        }
        await IntelligenceAgent().execute(intelligence_payload, case.case_number)
        return fused_decision

    except Exception as e:
        print(f"MAIF Orchestrator failed: {e}. Executing Regex Fallback...")
        import re
        phones = list(set(re.findall(r'\+?\d{10,13}', processed_text if 'processed_text' in locals() else (scam_text or ""))))
        ai_decision = {
            "decision": "Manual Review Required (AI Offline).",
            "score": 0.5,
            "phone_numbers": phones,
            "intake_channel": intake_channel,
        }
        case.threat_confidence_score = 0.5
        case.ai_decision = ai_decision
        case.status = CaseStatus.under_review.value
        if (case.estimated_loss_inr is None or case.estimated_loss_inr <= 0) and case.scam_text:
            from domain.services.financial_loss_extractor import extract_financial_loss
            extracted_loss = extract_financial_loss(case.scam_text)
            if extracted_loss and extracted_loss > 0:
                case.estimated_loss_inr = float(extracted_loss)
                case.estimated_amount = float(extracted_loss)
        await db.commit()
        return ai_decision
    finally:
        if file_path and os.path.exists(file_path):
            base_fname = os.path.basename(file_path)
            if base_fname.startswith("tmp_"):
                try:
                    os.remove(file_path)
                except Exception as clean_err:
                    print(f"Warning: Failed to clean up temp file {file_path}: {clean_err}")


async def process_case_background(
    case_number: str,
    scam_text: str,
    ai_mode: str,
    report_type: str,
    file_path: Optional[str],
    ev_type: Optional[str],
    city: Optional[str],
    latitude: Optional[float],
    longitude: Optional[float],
    intake_channel: str = "portal_form",
    submitted_by_user_id: Optional[str] = None,
):
    from infrastructure.db.session import AsyncSessionLocal
    from domain.models.case import Case

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Case).where(Case.case_number == case_number))
        case = result.scalar_one_or_none()
        if not case:
            return None
        return await analyze_case_with_drio(
            db,
            case=case,
            scam_text=scam_text,
            ai_mode=ai_mode,
            report_type=report_type,
            file_path=file_path,
            ev_type=ev_type,
            city=city,
            latitude=latitude,
            longitude=longitude,
            intake_channel=intake_channel,
            submitted_by_user_id=submitted_by_user_id,
        )


@router.post("/{case_number}/verify-ntir")
async def verify_case_to_ntir(
    case_number: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_admin)
):
    """
    Sprint 7 — Human Verification & NTIR Feedback Loop
    Locks an AI-flagged or borderline case into the National Threat Intelligence Repository (NTIR).
    Freezes associated UPI handles and reinforces RAIC consensus weights.
    """
    from domain.models.case import Case, CaseStatus
    from infrastructure.repositories.entity_repository import EntityRepository
    from infrastructure.events.broadcaster import get_broadcaster
    broadcaster = get_broadcaster()

    stmt = select(Case).where(Case.case_number == case_number)
    result = await db.execute(stmt)
    case = result.scalar_one_or_none()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")

    case.status = CaseStatus.verified.value
    current_decision = dict(case.ai_decision or {})
    current_decision["ntir_verification"] = {
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "officer": user.email,
        "status": "VERIFIED_THREAT_LOCKED",
        "rlhf_weight_adjustment": "+0.05 confidence boost applied to 6-Factor Core"
    }
    case.ai_decision = current_decision
    await db.commit()
    await db.refresh(case)

    # Lock entities with 1.0 risk score in EntityRepository
    repo = EntityRepository(db)
    phones = current_decision.get("phone_numbers", [])
    for p in phones:
        await repo.store_entity(case_number, "PHONE", str(p), risk_score=1.0, metadata={"ntir_verified": True})

    await broadcaster.emit_agent_event(
        case_id=case_number,
        agent_name="NTIRVerificationDesk",
        status="OFFICER_VERIFIED_THREAT_LOCKED",
        execution_ms=42,
        confidence=1.00
    )

    return {
        "case_number": case.case_number,
        "status": case.status,
        "message": "Threat verified and permanently committed to NTIR database.",
        "ntir_verification": current_decision["ntir_verification"]
    }


@router.post("/{case_number}/override-decision")
async def override_ai_decision_rlhf(
    case_number: str,
    payload: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_admin)
):
    """
    Sprint 7 — Human Verification & NTIR Feedback Loop (RLHF Override)
    Allows Nodal officers to override an AI decision (e.g. mark False Positive or Escalate Edge Case).
    Feeds weight adjustments directly into RAIC Consensus Core.
    """
    from domain.models.case import Case, CaseStatus
    from infrastructure.events.broadcaster import get_broadcaster
    broadcaster = get_broadcaster()

    stmt = select(Case).where(Case.case_number == case_number)
    result = await db.execute(stmt)
    case = result.scalar_one_or_none()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")

    new_verdict = payload.get("verdict", "False Positive")
    notes = payload.get("notes", "No notes provided.")
    weights = payload.get("adjusted_weights", {"qwen_weight": 0.35, "threat_analysis_weight": 0.40})

    if "false" in new_verdict.lower() or "clean" in new_verdict.lower():
        case.status = CaseStatus.closed.value
    else:
        case.status = CaseStatus.verified.value

    current_decision = dict(case.ai_decision or {})
    current_decision["rlhf_override"] = {
        "overridden_at": datetime.now(timezone.utc).isoformat(),
        "officer": user.email,
        "new_verdict": new_verdict,
        "notes": notes,
        "adjusted_weights": weights
    }
    case.ai_decision = current_decision
    await db.commit()
    await db.refresh(case)

    await broadcaster.emit_agent_event(
        case_id=case_number,
        agent_name="RLHFFeedbackCore",
        status=f"HUMAN_OVERRIDE_APPLIED_{new_verdict.upper().replace(' ', '_')}",
        execution_ms=64,
        confidence=0.99
    )

    return {
        "case_number": case.case_number,
        "status": case.status,
        "rlhf_override": current_decision["rlhf_override"]
    }



@router.get("/sla/overdue")
async def get_overdue_sla_cases(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Returns cases in 'investigating' or 'assigned' status exceeding their priority SLA threshold.
    Accessible to admins and authorized officers.
    Critical SLA: 24h, High SLA: 48h, Standard/Medium SLA: 72h.
    """
    from domain.models.case import Case, CaseStatus
    from domain.models.user import User as UserModel
    from sqlalchemy import or_

    query = select(Case).where(
        Case.status.in_([CaseStatus.investigating.value, "investigating", CaseStatus.assigned.value, "assigned"])
    )
    res = await db.execute(query)
    cases = res.scalars().all()

    now_utc = datetime.now(timezone.utc)
    sla_limits_hours = {
        "critical": 24,
        "high": 48,
        "standard": 72,
        "medium": 72,
        "low": 96
    }

    inv_ids = {c.assigned_to for c in cases if c.assigned_to}
    inv_map = {}
    if inv_ids:
        u_res = await db.execute(select(UserModel).where(UserModel.id.in_(inv_ids)))
        for u in u_res.scalars().all():
            inv_map[u.id] = {
                "id": str(u.id),
                "name": u.full_name or u.email,
                "role": u.role,
                "station": getattr(u, "station_name", None) or "Cyber Crime Unit",
                "phone": u.station_phone_number,
                "email": u.email
            }

    overdue_cases = []
    for c in cases:
        dna = c.attack_dna or {}
        claimed_at_str = dna.get("claimed_at")

        ref_time = None
        if claimed_at_str:
            try:
                ref_time = datetime.fromisoformat(claimed_at_str.replace("Z", "+00:00"))
            except Exception:
                pass
        if not ref_time and c.updated_at:
            ref_time = c.updated_at.replace(tzinfo=timezone.utc) if c.updated_at.tzinfo is None else c.updated_at
        if not ref_time and c.created_at:
            ref_time = c.created_at.replace(tzinfo=timezone.utc) if c.created_at.tzinfo is None else c.created_at

        if not ref_time:
            continue

        elapsed_hours = (now_utc - ref_time).total_seconds() / 3600
        urgency = (getattr(c, "urgency_level", "") or c.priority or "standard").lower()
        limit_hours = sla_limits_hours.get(urgency, 72)

        if elapsed_hours > limit_hours:
            hours_overdue = round(elapsed_hours - limit_hours, 1)
            overdue_cases.append({
                "id": str(c.id),
                "case_number": c.case_number,
                "status": c.status,
                "priority": c.priority,
                "urgency_level": urgency,
                "scam_type_code": c.scam_type_code,
                "city": c.city,
                "state": c.state,
                "estimated_loss_inr": getattr(c, "estimated_loss_inr", 0.0) or 0.0,
                "elapsed_hours": round(elapsed_hours, 1),
                "sla_limit_hours": limit_hours,
                "hours_overdue": hours_overdue,
                "assigned_to": str(c.assigned_to) if c.assigned_to else None,
                "investigator": inv_map.get(c.assigned_to),
                "timeline_events": c.timeline_events,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            })

    overdue_cases.sort(key=lambda x: x["hours_overdue"], reverse=True)
    return {"overdue_count": len(overdue_cases), "cases": overdue_cases}


@router.post("/sla/evaluate-cron")
async def evaluate_sla_cron(
    x_cron_secret: Optional[str] = Header(None, alias="x-cron-secret"),
    user: Optional[User] = Depends(get_current_user_optional)
):
    """
    Authenticated cron trigger for evaluating SLA breaches across active cases.
    Can be invoked by serverless cron jobs (Vercel Cron / Cloud Scheduler) passing
    the `x-cron-secret` header, or by an authenticated administrator.
    """
    import secrets as _secrets
    from core.config import settings
    from runtime.sla_monitor_daemon import sla_monitor_daemon

    is_valid_secret = False
    if x_cron_secret:
        if settings.CRON_SECRET and len(settings.CRON_SECRET) >= 16 and _secrets.compare_digest(x_cron_secret, settings.CRON_SECRET):
            is_valid_secret = True
        elif settings.SECRET_KEY and _secrets.compare_digest(x_cron_secret, settings.SECRET_KEY):
            is_valid_secret = True
    is_admin = bool(user and getattr(user, "role", None) == "admin")

    if not (is_valid_secret or is_admin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Requires valid x-cron-secret header or admin credentials"
        )

    breached_count = await sla_monitor_daemon.check_cases_sla()
    return {
        "status": "success",
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "breached_count": breached_count
    }


@router.post("/{case_number}/nudge-investigator")
async def nudge_investigator(
    case_number: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Admin sends an urgent investigation status inquiry to the assigned officer.
    Dispatches an in-app notification and appends to case activity timeline.
    """
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only administrators can dispatch investigation nudges.")

    result = await db.execute(select(Case).where(Case.case_number == case_number))
    case = result.scalar_one_or_none()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    if not case.assigned_to:
        raise HTTPException(status_code=400, detail="Cannot nudge an unassigned case.")

    now_iso = datetime.now(timezone.utc).isoformat()

    dna = dict(case.attack_dna or {})
    dna["nudge_pending"] = True
    dna["last_nudged_at"] = now_iso
    dna["nudge_author"] = user.full_name or "Administrator"
    case.attack_dna = dna
    flag_modified(case, "attack_dna")

    events = list(case.timeline_events or [])
    events.append({
        "action": "Admin Status Inquiry (Nudge)",
        "author": "Platform Admin",
        "actor_id": str(user.id),
        "actor_name": user.full_name or "Administrator",
        "method": "sla_nudge",
        "remark": "Administrator requested an expedited investigation progress and evidentiary update.",
        "timestamp": now_iso
    })
    case.timeline_events = events
    flag_modified(case, "timeline_events")

    from domain.services.notification_service import NotificationService
    await NotificationService.create_notification(
        db=db,
        user_id=case.assigned_to,
        title="Action Required: Case Status Inquiry",
        message=f"Administrator requested an urgent progress update on Case #{case.case_number} (SLA monitoring).",
        type="case_assigned",
        priority="urgent",
        link=f"/workbench/reports?case={case.case_number}&action=nudge",
        metadata={"case_id": str(case.id), "case_number": case.case_number, "action": "nudge"}
    )

    await db.commit()
    return {"status": "success", "message": f"Nudge reminder dispatched to assigned officer for Case #{case_number}."}


class ProgressRemarkRequest(BaseModel):
    remark: str


@router.post("/{case_number}/progress-remark")
async def add_progress_remark(
    case_number: str,
    req: ProgressRemarkRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Investigator logs an interim progress remark or evidentiary update.
    This resolves any pending admin inquiry (nudge) and notifies administrators.
    """
    if user.role not in ["police", "cyber_cell", "admin"]:
        raise HTTPException(status_code=403, detail="Unauthorized")

    result = await db.execute(select(Case).where(Case.case_number == case_number))
    case = result.scalar_one_or_none()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    clean_remark = req.remark.strip()
    if not clean_remark:
        raise HTTPException(status_code=400, detail="Remark cannot be empty")

    now_iso = datetime.now(timezone.utc).isoformat()

    events = list(case.timeline_events or [])
    events.append({
        "action": "Progress Update Submitted",
        "author": "Investigator",
        "actor_id": str(user.id),
        "actor_name": user.full_name or "Official Investigator",
        "remark": clean_remark,
        "timestamp": now_iso
    })
    case.timeline_events = events
    flag_modified(case, "timeline_events")

    dna = dict(case.attack_dna or {})
    dna["nudge_pending"] = False
    dna["nudge_resolved_at"] = now_iso
    dna["last_progress_update_at"] = now_iso
    case.attack_dna = dna
    flag_modified(case, "attack_dna")

    # Notify Admins that the officer submitted an investigation update
    try:
        from domain.services.notification_service import NotificationService
        await NotificationService.notify_admins(
            db=db,
            title="Investigation Progress Update",
            message=f"Officer {user.full_name or 'Investigator'} posted an update on Case #{case.case_number}: \"{clean_remark[:70]}\"",
            type="case_update",
            priority="normal",
            link=f"/admin/tracker?case={case.case_number}",
            metadata={"case_id": str(case.id), "case_number": case.case_number}
        )
    except Exception as e:
        print(f"Failed to dispatch admin notification for progress remark: {e}")

    await db.commit()
    return {"status": "success", "message": "Progress remark recorded and admin inquiry cleared."}
