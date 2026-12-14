"""
Digital Rakshak Paid B2C Pro Shield API (`/api/v1/pro-shield`)
===============================================================
Provides paid subscribers (`b2c_pro_149`, `b2c_pro_249` Family Shield,
`b2c_pro_annual`, active Family Shield seats, and official roles) with:
  - Advance Website Safety & Data-Tracker Auditing (`website-audit`)
  - Ultra-fast Domain-Only Preflight Warning (`preflight-check`)
  - Live Website / Identity Exposure Watchlist (`watchlist` + `check-now`)
  - Advance Warning Alert Feed (`alerts`)
  - Browser Guard Companion Extension Token Pairing (`extension-token`)
  - Family Shield Guardian Circle (`family`, `b2c_pro_249` / `b2c_pro_annual`)
  - Scheduled Serverless Monitoring Sweep (`cron-sweep`)
"""

from __future__ import annotations

import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import (
    OFFICIAL_INSTITUTIONAL_ROLES,
    get_current_user,
    get_current_user_optional,
    get_db,
)
from core.config import settings
from domain.models.pro_shield import (
    FamilyShieldMember,
    MonitorAlert,
    MonitoredTarget,
    ProCompanionToken,
)
from domain.models.user import User
from domain.services.shield_monitor_service import ensure_shield_tables, evaluate_monitored_target
from domain.services.website_privacy_auditor import (
    SSRFBlockedError,
    WebsitePrivacyAuditor,
    normalize_target_url,
)

logger = logging.getLogger(__name__)
limiter = Limiter(key_func=get_remote_address)
router = APIRouter(prefix="/pro-shield", tags=["pro-shield"])

_auditor = WebsitePrivacyAuditor()

_B2C_WATCHLIST_QUOTAS = {
    "b2c_pro_149": 10,
    "b2c_pro_249": 25,
    "b2c_pro_annual": 50,
}


def _is_direct_pro(user: User) -> bool:
    if getattr(user, "role", None) in OFFICIAL_INSTITUTIONAL_ROLES:
        return True
    plan = getattr(user, "b2c_plan_code", "b2c_free") or "b2c_free"
    sub_status = getattr(user, "b2c_subscription_status", "") or ""
    return plan != "b2c_free" and sub_status == "active"


async def _has_active_family_protection(db: AsyncSession, user: User) -> Optional[str]:
    """Returns the inheriting owner's plan code if the user is an active Family Shield member."""
    await ensure_shield_tables(db)
    res = await db.execute(
        select(FamilyShieldMember, User)
        .join(User, User.id == FamilyShieldMember.owner_user_id)
        .where(
            FamilyShieldMember.status == "active",
            or_(
                FamilyShieldMember.member_user_id == user.id,
                FamilyShieldMember.member_email == (user.email or "").lower(),
            ),
        )
        .limit(1)
    )
    row = res.first()
    if not row:
        return None
    _member, owner = row
    if owner and _is_direct_pro(owner) and (owner.b2c_plan_code in ("b2c_pro_249", "b2c_pro_annual") or owner.role in OFFICIAL_INSTITUTIONAL_ROLES):
        if _member.member_user_id is None:
            _member.member_user_id = user.id
            await db.commit()
        return owner.b2c_plan_code or "b2c_pro_249"
    return None


async def require_active_pro_or_family(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    if _is_direct_pro(user):
        return user
    inherited_plan = await _has_active_family_protection(db, user)
    if inherited_plan:
        return user
    raise HTTPException(
        status_code=status.HTTP_402_PAYMENT_REQUIRED,
        detail="Digital Rakshak Pro subscription required for live monitoring and tracker protection. Upgrade at /personal.",
    )


async def resolve_pro_or_companion_user(
    x_rakshak_shield_token: Optional[str] = Header(None),
    user: Optional[User] = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Allows either authenticated Pro JWT user OR a paired Browser Guard companion token."""
    await ensure_shield_tables(db)
    if x_rakshak_shield_token:
        raw = x_rakshak_shield_token.strip()
        token_hash = ProCompanionToken.hash_token(raw)
        tok_res = await db.execute(
            select(ProCompanionToken).where(
                ProCompanionToken.token_hash == token_hash,
                ProCompanionToken.is_revoked == False,  # noqa: E712
            )
        )
        tok = tok_res.scalar_one_or_none()
        if not tok:
            raise HTTPException(status_code=401, detail="Invalid or revoked Browser Guard companion token.")

        owner = (await db.execute(select(User).where(User.id == tok.user_id))).scalar_one_or_none()
        if not owner or not owner.is_active:
            raise HTTPException(status_code=401, detail="Associated Pro account is inactive.")
        if not (_is_direct_pro(owner) or await _has_active_family_protection(db, owner)):
            raise HTTPException(status_code=402, detail="Pro subscription inactive for this companion token.")

        tok.last_used_at = datetime.now(timezone.utc)
        await db.commit()
        return owner

    if user is None:
        raise HTTPException(status_code=401, detail="Authentication or companion shield token required.")
    return await require_active_pro_or_family(user=user, db=db)


def _watchlist_limit_for_user(user: User) -> int:
    if user.role in OFFICIAL_INSTITUTIONAL_ROLES:
        return 100
    plan = getattr(user, "b2c_plan_code", "b2c_free") or "b2c_free"
    return _B2C_WATCHLIST_QUOTAS.get(plan, 10)


class WebsiteAuditRequest(BaseModel):
    url: str = Field(..., min_length=3, max_length=1024)
    allow_live_fetch: bool = True


class PreflightRequest(BaseModel):
    url_or_domain: str = Field(..., min_length=3, max_length=512)


class WatchlistAddRequest(BaseModel):
    target_type: str = Field("website", description="website | brand_domain | upi | phone | email")
    target_value: str = Field(..., min_length=3, max_length=512)
    label: Optional[str] = Field(None, max_length=120)
    check_interval_hours: int = Field(6, ge=1, le=168)


class CompanionTokenCreateRequest(BaseModel):
    label: str = Field("Browser Guard Extension", min_length=2, max_length=120)


class FamilyMemberInviteRequest(BaseModel):
    member_email: EmailStr
    relationship_label: str = Field("Family Member", min_length=2, max_length=64)


@router.get("/status")
async def get_pro_shield_entitlement_status(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Returns non-error entitlement metadata for `/personal` (no 402 noise for free tier)."""
    direct_pro = _is_direct_pro(user)
    family_plan = None if direct_pro else await _has_active_family_protection(db, user)
    has_access = bool(direct_pro or family_plan)
    effective_plan = (
        getattr(user, "b2c_plan_code", "b2c_pro_149")
        if direct_pro
        else (family_plan or "b2c_free")
    )
    limit = 100 if user.role in OFFICIAL_INSTITUTIONAL_ROLES else _B2C_WATCHLIST_QUOTAS.get(effective_plan, 0 if not has_access else 10)
    return {
        "has_access": has_access,
        "direct_pro": direct_pro,
        "via_family": bool(family_plan),
        "plan_code": effective_plan,
        "watchlist_limit": limit,
        "family_eligible": bool(
            user.role in OFFICIAL_INSTITUTIONAL_ROLES
            or (getattr(user, "b2c_plan_code", "") in ("b2c_pro_249", "b2c_pro_annual") and getattr(user, "b2c_subscription_status", "") == "active")
        ),
    }


@router.post("/website-audit")
@limiter.limit("45/minute")
async def audit_website_for_pro(
    request: Request,
    body: WebsiteAuditRequest,
    user: User = Depends(require_active_pro_or_family),
):
    """Performs an SSRF-safe Safety + Data-Tracking audit on any URL."""
    try:
        return await _auditor.audit_website(
            body.url,
            allow_live_fetch=body.allow_live_fetch,
        )
    except SSRFBlockedError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/preflight-check")
@limiter.limit("120/minute")
async def preflight_website_check(
    request: Request,
    body: PreflightRequest,
    user: User = Depends(resolve_pro_or_companion_user),
):
    """Privacy-first cached domain check used by the Browser Guard extension for advance warnings."""
    try:
        return await _auditor.preflight_check_domain(body.url_or_domain)
    except SSRFBlockedError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/watchlist")
async def list_pro_watchlist(
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    res = await db.execute(
        select(MonitoredTarget)
        .where(MonitoredTarget.user_id == user.id, MonitoredTarget.is_active == True)  # noqa: E712
        .order_by(desc(MonitoredTarget.created_at))
    )
    items = res.scalars().all()
    limit = _watchlist_limit_for_user(user)
    return {
        "quota_limit": limit,
        "used": len(items),
        "targets": [
            {
                "id": str(t.id),
                "target_type": t.target_type,
                "target_value": t.target_value,
                "normalized_host": t.normalized_host,
                "label": t.label,
                "last_safety_verdict": t.last_safety_verdict,
                "last_privacy_score": t.last_privacy_score,
                "last_tracker_count": t.last_tracker_count,
                "last_checked_at": t.last_checked_at.isoformat() if t.last_checked_at else None,
                "check_interval_hours": t.check_interval_hours,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in items
        ],
    }


@router.post("/watchlist", status_code=status.HTTP_201_CREATED)
async def add_to_pro_watchlist(
    body: WatchlistAddRequest,
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    ttype = body.target_type.strip().lower()
    if ttype not in ("website", "brand_domain", "upi", "phone", "email"):
        raise HTTPException(status_code=400, detail="Unsupported target_type.")

    existing_count_res = await db.execute(
        select(MonitoredTarget).where(
            MonitoredTarget.user_id == user.id,
            MonitoredTarget.is_active == True,  # noqa: E712
        )
    )
    existing = existing_count_res.scalars().all()
    limit = _watchlist_limit_for_user(user)
    if len(existing) >= limit:
        raise HTTPException(
            status_code=403,
            detail=f"Watchlist limit reached ({limit} targets) for your current plan.",
        )

    normalized_val = body.target_value.strip()
    norm_host: Optional[str] = None
    if ttype in ("website", "brand_domain"):
        try:
            normalized_val, norm_host = normalize_target_url(normalized_val)
        except SSRFBlockedError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    target = MonitoredTarget(
        id=uuid.uuid4(),
        user_id=user.id,
        target_type=ttype,
        target_value=normalized_val,
        normalized_host=norm_host,
        label=(body.label or norm_host or normalized_val)[:120],
        check_interval_hours=body.check_interval_hours,
        is_active=True,
    )
    db.add(target)
    await db.commit()
    await db.refresh(target)

    eval_res = await evaluate_monitored_target(db, target, auditor=_auditor)
    return {
        "message": "Added target to Live Shield Watchlist.",
        "target": eval_res,
    }


@router.post("/watchlist/{target_id}/check-now")
async def check_watchlist_target_now(
    target_id: str,
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    try:
        tid = uuid.UUID(target_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid target_id.")

    res = await db.execute(
        select(MonitoredTarget).where(
            MonitoredTarget.id == tid,
            MonitoredTarget.user_id == user.id,
            MonitoredTarget.is_active == True,  # noqa: E712
        )
    )
    target = res.scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Monitored target not found.")

    try:
        return await evaluate_monitored_target(db, target, auditor=_auditor)
    except SSRFBlockedError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/watchlist/{target_id}")
async def remove_from_pro_watchlist(
    target_id: str,
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    try:
        tid = uuid.UUID(target_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid target_id.")

    res = await db.execute(
        select(MonitoredTarget).where(
            MonitoredTarget.id == tid,
            MonitoredTarget.user_id == user.id,
        )
    )
    target = res.scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Monitored target not found.")

    target.is_active = False
    await db.commit()
    return {"message": "Target removed from Live Shield Watchlist."}


@router.get("/alerts")
async def list_pro_alerts(
    limit: int = Query(30, ge=1, le=100),
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    res = await db.execute(
        select(MonitorAlert)
        .where(MonitorAlert.user_id == user.id)
        .order_by(desc(MonitorAlert.created_at))
        .limit(limit)
    )
    alerts = res.scalars().all()
    return {
        "alerts": [
            {
                "id": str(a.id),
                "target_id": str(a.target_id) if a.target_id else None,
                "severity": a.severity,
                "alert_type": a.alert_type,
                "title": a.title,
                "summary": a.summary,
                "details": a.details_json,
                "is_acknowledged": a.is_acknowledged,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in alerts
        ]
    }


@router.post("/alerts/{alert_id}/ack")
async def acknowledge_pro_alert(
    alert_id: str,
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    try:
        aid = uuid.UUID(alert_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid alert_id.")

    res = await db.execute(
        select(MonitorAlert).where(MonitorAlert.id == aid, MonitorAlert.user_id == user.id)
    )
    alert = res.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found.")

    alert.is_acknowledged = True
    await db.commit()
    return {"message": "Alert acknowledged.", "id": str(alert.id)}


@router.get("/extension-token")
async def list_companion_tokens(
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    res = await db.execute(
        select(ProCompanionToken)
        .where(ProCompanionToken.user_id == user.id, ProCompanionToken.is_revoked == False)  # noqa: E712
        .order_by(desc(ProCompanionToken.created_at))
    )
    tokens = res.scalars().all()
    return {
        "tokens": [
            {
                "id": str(t.id),
                "label": t.label,
                "token_prefix": t.token_prefix,
                "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in tokens
        ]
    }


@router.post("/extension-token", status_code=status.HTTP_201_CREATED)
async def create_companion_token(
    body: CompanionTokenCreateRequest,
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    raw, prefix, tok_hash = ProCompanionToken.generate_token()
    tok = ProCompanionToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_prefix=prefix,
        token_hash=tok_hash,
        label=body.label.strip(),
        is_revoked=False,
    )
    db.add(tok)
    await db.commit()
    return {
        "id": str(tok.id),
        "label": tok.label,
        "token_prefix": tok.token_prefix,
        "plaintext_token": raw,
        "message": "Store this Browser Guard companion token now; it will not be displayed again.",
    }


@router.delete("/extension-token/{token_id}")
async def revoke_companion_token(
    token_id: str,
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    try:
        tid = uuid.UUID(token_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid token_id.")
    res = await db.execute(
        select(ProCompanionToken).where(ProCompanionToken.id == tid, ProCompanionToken.user_id == user.id)
    )
    tok = res.scalar_one_or_none()
    if not tok:
        raise HTTPException(status_code=404, detail="Companion token not found.")
    tok.is_revoked = True
    await db.commit()
    return {"message": "Browser Guard companion token revoked."}


@router.get("/family")
async def list_family_members(
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    res = await db.execute(
        select(FamilyShieldMember)
        .where(FamilyShieldMember.owner_user_id == user.id, FamilyShieldMember.status == "active")
        .order_by(desc(FamilyShieldMember.created_at))
    )
    members = res.scalars().all()
    eligible = (
        user.role in OFFICIAL_INSTITUTIONAL_ROLES
        or (getattr(user, "b2c_plan_code", "") in ("b2c_pro_249", "b2c_pro_annual") and getattr(user, "b2c_subscription_status", "") == "active")
    )
    return {
        "eligible": eligible,
        "max_seats": 4 if eligible else 0,
        "members": [
            {
                "id": str(m.id),
                "member_email": m.member_email,
                "relationship_label": m.relationship_label,
                "linked": bool(m.member_user_id),
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in members
        ],
    }


@router.post("/family", status_code=status.HTTP_201_CREATED)
async def add_family_member(
    body: FamilyMemberInviteRequest,
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    eligible = (
        user.role in OFFICIAL_INSTITUTIONAL_ROLES
        or (getattr(user, "b2c_plan_code", "") in ("b2c_pro_249", "b2c_pro_annual") and getattr(user, "b2c_subscription_status", "") == "active")
    )
    if not eligible:
        raise HTTPException(
            status_code=403,
            detail="Family Shield seats require Digital Rakshak Family Shield (₹249/mo) or Pro Annual plan.",
        )

    existing = (
        await db.execute(
            select(FamilyShieldMember).where(
                FamilyShieldMember.owner_user_id == user.id,
                FamilyShieldMember.status == "active",
            )
        )
    ).scalars().all()
    if len(existing) >= 4:
        raise HTTPException(status_code=400, detail="Maximum 4 Family Shield seats already assigned.")

    target_email = body.member_email.strip().lower()
    if target_email == (user.email or "").lower():
        raise HTTPException(status_code=400, detail="You are already covered by your own subscription.")
    if any(m.member_email.lower() == target_email for m in existing):
        raise HTTPException(status_code=400, detail="This family member is already linked.")

    matched_user = (
        await db.execute(select(User).where(User.email == target_email))
    ).scalar_one_or_none()

    member = FamilyShieldMember(
        id=uuid.uuid4(),
        owner_user_id=user.id,
        member_email=target_email,
        member_user_id=matched_user.id if matched_user else None,
        relationship_label=body.relationship_label.strip(),
        status="active",
    )
    db.add(member)
    await db.commit()
    return {
        "id": str(member.id),
        "member_email": member.member_email,
        "relationship_label": member.relationship_label,
        "linked": bool(member.member_user_id),
    }


@router.delete("/family/{member_id}")
async def remove_family_member(
    member_id: str,
    user: User = Depends(require_active_pro_or_family),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    try:
        mid = uuid.UUID(member_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid member_id.")
    res = await db.execute(
        select(FamilyShieldMember).where(
            FamilyShieldMember.id == mid,
            FamilyShieldMember.owner_user_id == user.id,
        )
    )
    member = res.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=404, detail="Family member not found.")
    member.status = "removed"
    await db.commit()
    return {"message": "Family member removed."}


@router.get("/cron-sweep")
async def run_shield_monitoring_sweep(
    authorization: Optional[str] = Header(None),
    user: Optional[User] = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
):
    """Scheduled sweep evaluating overdue monitored websites/brands for Pro & B2B accounts."""
    cron_secret = getattr(settings, "CRON_SECRET", None) or os.getenv("CRON_SECRET")
    authorized_cron = False
    if cron_secret and authorization:
        expected = f"Bearer {cron_secret}"
        if secrets.compare_digest(authorization.strip(), expected):
            authorized_cron = True
    if not authorized_cron and not (user and getattr(user, "role", None) == "admin"):
        raise HTTPException(status_code=403, detail="Unauthorized cron sweep caller.")

    await ensure_shield_tables(db)
    res = await db.execute(
        select(MonitoredTarget)
        .where(MonitoredTarget.is_active == True)  # noqa: E712
        .order_by(MonitoredTarget.last_checked_at.asc().nullsfirst())
        .limit(25)
    )
    targets = res.scalars().all()
    now = datetime.now(timezone.utc)
    checked = 0
    alerts_total = 0

    for target in targets:
        if target.last_checked_at is not None:
            due_after = target.last_checked_at + timedelta(hours=int(target.check_interval_hours or 6))
            if due_after > now:
                continue
        try:
            outcome = await evaluate_monitored_target(db, target, auditor=_auditor)
            checked += 1
            alerts_total += int(outcome.get("alerts_generated", 0))
        except Exception as exc:
            logger.warning("Cron sweep skipped target %s: %s", target.id, exc)

    return {"checked": checked, "alerts_generated": alerts_total}
