"""
Digital Rakshak Business (B2B) Website & Tracker Shield API (`/api/v1/b2b/shield`)
===================================================================================
Extends B2B Enterprise (`x-api-key: dr_live_...` + `UsageQuota` metering) with:
  - Website Safety & Data-Tracker Auditing (`website-audit`, `website-audit/batch`)
  - Domain Preflight Check (`preflight-check`)
  - Pre-Payout UPI / Phone Risk Indicator Lookup (`indicator-risk`)
  - Organization Watchlist & Brand Lookalike Radar (`watchlist`, `check-now`)
  - Alert Feed & SIEM Exports (`alerts`, `alerts/export` in JSON / CSV / STIX 2.1)
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_db
from api.v1.b2b import _check_and_increment_quota, require_b2b_scope
from domain.models.organization import Organization
from domain.models.pro_shield import MonitorAlert, MonitoredTarget
from domain.services.shield_monitor_service import (
    _count_anonymized_case_mentions,
    ensure_shield_tables,
    evaluate_monitored_target,
)
from domain.services.website_privacy_auditor import (
    SSRFBlockedError,
    WebsitePrivacyAuditor,
    normalize_target_url,
)
from infrastructure.osint.scanner import OSINTScanner

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/b2b/shield", tags=["B2B Website & Tracker Shield"])

_auditor = WebsitePrivacyAuditor()
_osint = OSINTScanner()

_B2B_WATCHLIST_QUOTAS = {
    "starter": 25,
    "business": 100,
    "enterprise": 1000,
}


class B2BWebsiteAuditRequest(BaseModel):
    url: str = Field(..., min_length=3, max_length=1024)
    allow_live_fetch: bool = True


class B2BBatchAuditRequest(BaseModel):
    urls: List[str] = Field(..., min_length=1, max_length=25)
    allow_live_fetch: bool = True


class B2BPreflightRequest(BaseModel):
    url_or_domain: str = Field(..., min_length=3, max_length=512)


class B2BIndicatorRiskRequest(BaseModel):
    indicator_type: str = Field(..., description="upi | phone | url")
    value: str = Field(..., min_length=3, max_length=512)


class B2BWatchlistCreateRequest(BaseModel):
    target_type: str = Field("brand_domain", description="website | brand_domain | upi | phone | email")
    target_value: str = Field(..., min_length=3, max_length=512)
    label: Optional[str] = Field(None, max_length=120)
    webhook_url: Optional[str] = Field(None, max_length=512)
    webhook_secret: Optional[str] = Field(None, max_length=128)
    check_interval_hours: int = Field(6, ge=1, le=168)


@router.post("/website-audit")
async def b2b_website_audit(
    body: B2BWebsiteAuditRequest,
    org: Organization = Depends(require_b2b_scope("shield:scan")),
    db: AsyncSession = Depends(get_db),
):
    """Performs an SSRF-safe Safety + Data-Tracking audit metered against the org's UsageQuota."""
    quota = await _check_and_increment_quota(db, org, 1)
    try:
        audit = await _auditor.audit_website(body.url, allow_live_fetch=body.allow_live_fetch)
    except (SSRFBlockedError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "org_id": str(org.id),
        "quota_remaining": max(0, quota.monthly_limit - quota.events_processed),
        "audit": audit,
    }


@router.post("/website-audit/batch")
async def b2b_website_audit_batch(
    body: B2BBatchAuditRequest,
    org: Organization = Depends(require_b2b_scope("shield:scan")),
    db: AsyncSession = Depends(get_db),
):
    """Audits up to 25 URLs concurrently in a single metered API call."""
    quota = await _check_and_increment_quota(db, org, len(body.urls))
    sem = asyncio.Semaphore(5)

    async def _scan_one(raw: str) -> Dict[str, Any]:
        async with sem:
            try:
                res = await _auditor.audit_website(raw, allow_live_fetch=body.allow_live_fetch)
                return {"url": raw, "ok": True, "result": res}
            except Exception as exc:
                return {"url": raw, "ok": False, "error": str(exc)}

    results = await asyncio.gather(*(_scan_one(u) for u in body.urls))
    return {
        "org_id": str(org.id),
        "count": len(results),
        "quota_remaining": max(0, quota.monthly_limit - quota.events_processed),
        "results": results,
    }


@router.post("/preflight-check")
async def b2b_preflight_check(
    body: B2BPreflightRequest,
    org: Organization = Depends(require_b2b_scope("shield:scan")),
    db: AsyncSession = Depends(get_db),
):
    """Sub-10ms cached domain safety & tracker-risk check for B2B links/gateways."""
    quota = await _check_and_increment_quota(db, org, 1)
    try:
        preflight = await _auditor.preflight_check_domain(body.url_or_domain)
    except (SSRFBlockedError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "org_id": str(org.id),
        "quota_remaining": max(0, quota.monthly_limit - quota.events_processed),
        "preflight": preflight,
    }


@router.post("/indicator-risk")
async def b2b_indicator_risk_lookup(
    body: B2BIndicatorRiskRequest,
    org: Organization = Depends(require_b2b_scope("shield:scan")),
    db: AsyncSession = Depends(get_db),
):
    """Privacy-safe pre-payout UPI / phone / domain risk assessment (no citizen PII exposed)."""
    quota = await _check_and_increment_quota(db, org, 1)
    itype = body.indicator_type.strip().lower()
    val = body.value.strip()

    if itype == "upi":
        osint_res = _osint.scan_upi(val)
    elif itype == "phone":
        osint_res = _osint.scan_phone(val)
    elif itype == "url":
        osint_res = _osint.check_url(val)
    else:
        raise HTTPException(status_code=400, detail="indicator_type must be 'upi', 'phone', or 'url'.")

    mentions = await _count_anonymized_case_mentions(db, val)
    return {
        "org_id": str(org.id),
        "quota_remaining": max(0, quota.monthly_limit - quota.events_processed),
        "indicator_type": itype,
        "risk_level": osint_res.get("risk_level", "HIGH" if mentions > 0 else "LOW"),
        "indicator_status": osint_res.get("indicator_status", "UNKNOWN_UNVERIFIED"),
        "flagged": bool(osint_res.get("flagged") or osint_res.get("indicator_status") == "KNOWN_MALICIOUS" or mentions > 0),
        "anonymized_case_mentions": mentions,
        "summary": osint_res.get("threat") or "Checked against Digital Rakshak threat heuristics.",
    }


@router.get("/watchlist")
async def list_b2b_watchlist(
    org: Organization = Depends(require_b2b_scope("shield:monitor")),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    res = await db.execute(
        select(MonitoredTarget)
        .where(MonitoredTarget.org_id == org.id, MonitoredTarget.is_active == True)  # noqa: E712
        .order_by(desc(MonitoredTarget.created_at))
    )
    items = res.scalars().all()
    limit = _B2B_WATCHLIST_QUOTAS.get(org.tier, 25)
    return {
        "org_id": str(org.id),
        "quota_limit": limit,
        "used": len(items),
        "targets": [
            {
                "id": str(t.id),
                "target_type": t.target_type,
                "target_value": t.target_value,
                "normalized_host": t.normalized_host,
                "label": t.label,
                "webhook_configured": bool(t.webhook_url),
                "last_safety_verdict": t.last_safety_verdict,
                "last_privacy_score": t.last_privacy_score,
                "last_tracker_count": t.last_tracker_count,
                "last_checked_at": t.last_checked_at.isoformat() if t.last_checked_at else None,
                "check_interval_hours": t.check_interval_hours,
            }
            for t in items
        ],
    }


@router.post("/watchlist", status_code=status.HTTP_201_CREATED)
async def add_to_b2b_watchlist(
    body: B2BWatchlistCreateRequest,
    org: Organization = Depends(require_b2b_scope("shield:monitor")),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    ttype = body.target_type.strip().lower()
    if ttype not in ("website", "brand_domain", "upi", "phone", "email"):
        raise HTTPException(status_code=400, detail="Unsupported target_type.")

    existing = (
        await db.execute(
            select(MonitoredTarget).where(
                MonitoredTarget.org_id == org.id,
                MonitoredTarget.is_active == True,  # noqa: E712
            )
        )
    ).scalars().all()
    limit = _B2B_WATCHLIST_QUOTAS.get(org.tier, 25)
    if len(existing) >= limit:
        raise HTTPException(status_code=403, detail=f"Organization watchlist limit ({limit}) reached.")

    val = body.target_value.strip()
    norm_host: Optional[str] = None
    if ttype in ("website", "brand_domain"):
        try:
            val, norm_host = normalize_target_url(val)
        except (SSRFBlockedError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    clean_webhook: Optional[str] = None
    if body.webhook_url:
        try:
            clean_webhook, _ = normalize_target_url(body.webhook_url)
        except (SSRFBlockedError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid webhook_url: {exc}")

    target = MonitoredTarget(
        id=uuid.uuid4(),
        org_id=org.id,
        target_type=ttype,
        target_value=val,
        normalized_host=norm_host,
        label=(body.label or norm_host or val)[:120],
        webhook_url=clean_webhook,
        webhook_secret=body.webhook_secret,
        check_interval_hours=body.check_interval_hours,
        is_active=True,
    )
    db.add(target)
    await db.commit()
    await db.refresh(target)

    eval_res = await evaluate_monitored_target(db, target, auditor=_auditor, osint_scanner=_osint)
    return {"message": "Added to Organization Live Watchlist.", "target": eval_res}


@router.post("/watchlist/{target_id}/check-now")
async def check_b2b_watchlist_now(
    target_id: str,
    org: Organization = Depends(require_b2b_scope("shield:monitor")),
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
            MonitoredTarget.org_id == org.id,
            MonitoredTarget.is_active == True,  # noqa: E712
        )
    )
    target = res.scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Monitored target not found.")

    return await evaluate_monitored_target(db, target, auditor=_auditor, osint_scanner=_osint)


@router.delete("/watchlist/{target_id}")
async def remove_from_b2b_watchlist(
    target_id: str,
    org: Organization = Depends(require_b2b_scope("shield:monitor")),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    try:
        tid = uuid.UUID(target_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid target_id.")

    res = await db.execute(
        select(MonitoredTarget).where(MonitoredTarget.id == tid, MonitoredTarget.org_id == org.id)
    )
    target = res.scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Monitored target not found.")

    target.is_active = False
    await db.commit()
    return {"message": "Organization target removed from watchlist."}


@router.get("/alerts")
async def list_b2b_alerts(
    limit: int = Query(50, ge=1, le=200),
    org: Organization = Depends(require_b2b_scope("alerts:read")),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    res = await db.execute(
        select(MonitorAlert)
        .where(MonitorAlert.org_id == org.id)
        .order_by(desc(MonitorAlert.created_at))
        .limit(limit)
    )
    alerts = res.scalars().all()
    return {
        "org_id": str(org.id),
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
        ],
    }


@router.post("/alerts/{alert_id}/ack")
async def ack_b2b_alert(
    alert_id: str,
    org: Organization = Depends(require_b2b_scope("alerts:read")),
    db: AsyncSession = Depends(get_db),
):
    await ensure_shield_tables(db)
    try:
        aid = uuid.UUID(alert_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid alert_id.")

    res = await db.execute(
        select(MonitorAlert).where(MonitorAlert.id == aid, MonitorAlert.org_id == org.id)
    )
    alert = res.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found.")
    alert.is_acknowledged = True
    await db.commit()
    return {"message": "Alert acknowledged.", "id": str(alert.id)}


@router.get("/alerts/export")
async def export_b2b_alerts(
    format: str = Query("stix", pattern="^(json|csv|stix)$"),
    org: Organization = Depends(require_b2b_scope("alerts:read")),
    db: AsyncSession = Depends(get_db),
):
    """Exports organization Shield alerts in SIEM-ready STIX 2.1, CSV, or JSON format."""
    await ensure_shield_tables(db)
    res = await db.execute(
        select(MonitorAlert)
        .where(MonitorAlert.org_id == org.id)
        .order_by(desc(MonitorAlert.created_at))
        .limit(200)
    )
    alerts = res.scalars().all()

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["id", "severity", "alert_type", "title", "summary", "acknowledged", "created_at"])
        for a in alerts:
            writer.writerow([
                str(a.id),
                a.severity,
                a.alert_type,
                a.title,
                a.summary,
                a.is_acknowledged,
                a.created_at.isoformat() if a.created_at else "",
            ])
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="rakshak_b2b_shield_alerts.csv"'},
        )

    if format == "stix":
        objects = [
            {
                "type": "indicator",
                "spec_version": "2.1",
                "id": f"indicator--{a.id}",
                "created": a.created_at.isoformat() if a.created_at else datetime.now(timezone.utc).isoformat(),
                "modified": a.created_at.isoformat() if a.created_at else datetime.now(timezone.utc).isoformat(),
                "name": a.title,
                "description": a.summary,
                "indicator_types": [a.alert_type.lower()],
                "confidence": 90 if a.severity == "CRITICAL" else 70,
                "pattern": f"[url:value = '{a.details_json.get('target_value', a.title)}']",
                "pattern_type": "stix",
                "valid_from": a.created_at.isoformat() if a.created_at else datetime.now(timezone.utc).isoformat(),
            }
            for a in alerts
        ]
        return {
            "type": "bundle",
            "id": f"bundle--{uuid.uuid4()}",
            "spec_version": "2.1",
            "objects": objects,
        }

    return {
        "org_id": str(org.id),
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "alerts": [
            {
                "id": str(a.id),
                "severity": a.severity,
                "alert_type": a.alert_type,
                "title": a.title,
                "summary": a.summary,
                "details": a.details_json,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in alerts
        ],
    }
