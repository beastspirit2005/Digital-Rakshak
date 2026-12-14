"""
Shared Shield Watchlist Evaluation & Alert Service
==================================================
Coordinates scheduled and on-demand monitoring checks across BOTH B2C Pro users
and B2B enterprise organizations without duplicating auditing or alerting logic.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from domain.models.case import Case
from domain.models.pro_shield import (
    FamilyShieldMember,
    MonitorAlert,
    MonitoredTarget,
    ProCompanionToken,
)
from domain.models.user import User
from domain.services.website_privacy_auditor import (
    SSRFBlockedError,
    WebsitePrivacyAuditor,
    _validate_host_dns_ssrf,
    normalize_target_url,
)
from infrastructure.event_bus.alert_broadcaster import tenant_alert_broadcaster
from infrastructure.osint.scanner import OSINTScanner

logger = logging.getLogger(__name__)

_SHIELD_TABLES_VERIFIED = False

_LOOKALIKE_SUFFIXES = (
    "-kyc.in",
    "-support.xyz",
    "-verify.top",
    "-helpdesk.click",
    "-care.in",
)


async def ensure_shield_tables(db: AsyncSession) -> None:
    """
    Idempotently creates new Shield tables once per process when running against a
    real SQLAlchemy async connection without a prior migration run (no-op on mocks).
    """
    global _SHIELD_TABLES_VERIFIED
    if _SHIELD_TABLES_VERIFIED:
        return
    try:
        bind = db.get_bind()
    except Exception:
        return
    if bind is None:
        return

    try:
        from infrastructure.db.session import engine

        tables = [
            MonitoredTarget.__table__,
            MonitorAlert.__table__,
            ProCompanionToken.__table__,
            FamilyShieldMember.__table__,
        ]
        async with engine.begin() as conn:
            await conn.run_sync(lambda sync_conn: [t.create(sync_conn, checkfirst=True) for t in tables])
        _SHIELD_TABLES_VERIFIED = True
    except Exception as exc:
        logger.debug("Shield table auto-sync skipped: %s", exc)


async def _dispatch_b2b_signed_webhook(target: MonitoredTarget, alert: MonitorAlert) -> bool:
    """Dispatches an SSRF-validated HMAC-SHA256 signed webhook for B2B alerts."""
    if not target.webhook_url:
        return False
    try:
        normalized_webhook, host = normalize_target_url(target.webhook_url)
        await _validate_host_dns_ssrf(host)
    except Exception as exc:
        logger.warning("Blocked unsafe webhook URL on target %s: %s", target.id, exc)
        return False

    body_dict = {
        "event": "digital_rakshak.shield_alert",
        "alert_id": str(alert.id),
        "target_id": str(target.id),
        "target_value": target.target_value,
        "severity": alert.severity,
        "alert_type": alert.alert_type,
        "title": alert.title,
        "summary": alert.summary,
        "details": alert.details_json,
        "timestamp": alert.created_at.isoformat() if alert.created_at else datetime.now(timezone.utc).isoformat(),
    }
    raw_body = json.dumps(body_dict, separators=(",", ":"), default=str).encode("utf-8")
    secret = (target.webhook_secret or str(target.id)).encode("utf-8")
    sig = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(4.0), follow_redirects=False) as client:
            resp = await client.post(
                normalized_webhook,
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Rakshak-Signature": f"sha256={sig}",
                    "X-Rakshak-Event": "shield_alert",
                },
            )
        return 200 <= resp.status_code < 300
    except Exception as exc:
        logger.warning("Webhook delivery failed for target %s: %s", target.id, exc)
        return False


def _generate_lookalike_candidates(host: str) -> List[str]:
    clean = (host or "").lower().strip()
    if clean.startswith("www."):
        clean = clean[4:]
    root = clean.split(".", 1)[0]
    if not root or len(root) < 2:
        return []
    return [f"{root}{suf}" for suf in _LOOKALIKE_SUFFIXES] + [f"secure-{root}.com"]


async def _count_anonymized_case_mentions(db: AsyncSession, indicator: str) -> int:
    """Counts anonymized case text matches (returns integer count only, zero PII)."""
    term = (indicator or "").strip()
    if len(term) < 4:
        return 0
    try:
        res = await db.execute(
            select(func.count(Case.id)).where(Case.scam_text.ilike(f"%{term}%"))
        )
        return int(res.scalar() or 0)
    except Exception:
        return 0


async def evaluate_monitored_target(
    db: AsyncSession,
    target: MonitoredTarget,
    *,
    auditor: Optional[WebsitePrivacyAuditor] = None,
    osint_scanner: Optional[OSINTScanner] = None,
) -> Dict[str, Any]:
    """
    Evaluates one `MonitoredTarget` cleanly (website, brand_domain, upi, phone, or email),
    updates its snapshot columns, creates `MonitorAlert` rows on regressions/exposures,
    mirrors critical alerts to Family Shield owners, and emits B2B SSE / webhooks.
    """
    aud = auditor or WebsitePrivacyAuditor()
    osint = osint_scanner or OSINTScanner()
    now = datetime.now(timezone.utc)
    alerts_created: List[MonitorAlert] = []
    audit_snapshot: Dict[str, Any] = {}

    prev_verdict = target.last_safety_verdict
    prev_trackers = int(target.last_tracker_count or 0)

    ttype = (target.target_type or "website").lower()
    if ttype in ("website", "brand_domain"):
        audit_snapshot = await aud.audit_website(
            target.target_value,
            allow_live_fetch=True,
            use_cache=False,
        )
        new_verdict = audit_snapshot["safety_verdict"]
        new_score = int(audit_snapshot["privacy_score"])
        new_trackers = int(audit_snapshot["tracker_count"])

        # Trigger alert when site turns unsafe OR is flagged unsafe on initial check
        unsafe_verdicts = {"DANGEROUS_PHISHING", "SUSPICIOUS", "UNSAFE_TRACKING"}
        if new_verdict in unsafe_verdicts and prev_verdict != new_verdict:
            sev = "CRITICAL" if new_verdict == "DANGEROUS_PHISHING" else "WARNING"
            alerts_created.append(
                MonitorAlert(
                    id=uuid.uuid4(),
                    user_id=target.user_id,
                    org_id=target.org_id,
                    target_id=target.id,
                    severity=sev,
                    alert_type="SITE_BECAME_UNSAFE",
                    title=f"Advance Safety Warning: {target.normalized_host or target.target_value}",
                    summary="; ".join(audit_snapshot["advance_warnings"][:3])
                    or f"Target transitioned to '{new_verdict}' status.",
                    details_json={
                        "safety_verdict": new_verdict,
                        "privacy_score": new_score,
                        "tracker_count": new_trackers,
                        "external_form_hosts": audit_snapshot.get("external_form_hosts", []),
                    },
                )
            )
        elif new_trackers > prev_trackers and (prev_verdict is not None or new_trackers >= 2):
            top_names = ", ".join(t["name"] for t in audit_snapshot.get("trackers_detected", [])[:4])
            alerts_created.append(
                MonitorAlert(
                    id=uuid.uuid4(),
                    user_id=target.user_id,
                    org_id=target.org_id,
                    target_id=target.id,
                    severity="WARNING",
                    alert_type="NEW_TRACKERS_DETECTED",
                    title=f"Data Tracking Increase on {target.normalized_host or target.target_value}",
                    summary=f"Detected {new_trackers} tracking SDK(s) (previously {prev_trackers}): {top_names}.",
                    details_json={
                        "previous_tracker_count": prev_trackers,
                        "tracker_count": new_trackers,
                        "privacy_score": new_score,
                        "trackers": [t["name"] for t in audit_snapshot.get("trackers_detected", [])],
                    },
                )
            )

        if ttype == "brand_domain":
            lookalikes = _generate_lookalike_candidates(target.normalized_host or target.target_value)
            matched_lookalikes: List[Dict[str, Any]] = []
            for cand in lookalikes:
                o_chk = osint.check_url(f"https://{cand}")
                mentions = await _count_anonymized_case_mentions(db, cand)
                if o_chk.get("indicator_status") == "KNOWN_MALICIOUS" or mentions > 0:
                    matched_lookalikes.append({"domain": cand, "case_mentions": mentions, "status": o_chk.get("indicator_status")})
            if matched_lookalikes:
                alerts_created.append(
                    MonitorAlert(
                        id=uuid.uuid4(),
                        user_id=target.user_id,
                        org_id=target.org_id,
                        target_id=target.id,
                        severity="CRITICAL",
                        alert_type="LOOKALIKE_DETECTED",
                        title=f"Brand Lookalike Threat Detected for {target.normalized_host}",
                        summary=f"Suspicious lookalike domain(s) detected: {', '.join(m['domain'] for m in matched_lookalikes[:3])}.",
                        details_json={"lookalikes": matched_lookalikes},
                    )
                )

        target.last_safety_verdict = new_verdict
        target.last_privacy_score = new_score
        target.last_tracker_count = new_trackers
        target.last_checked_at = now
    else:
        # Personal handle / indicator exposure monitoring (upi, phone, email)
        val = target.target_value.strip()
        flagged = False
        threat_msg = "No malicious flags found."
        if ttype == "upi":
            res = osint.scan_upi(val)
            flagged = bool(res.get("flagged"))
            threat_msg = str(res.get("threat") or threat_msg)
        elif ttype == "phone":
            res = osint.scan_phone(val)
            flagged = bool(res.get("flagged"))
            threat_msg = str(res.get("threat") or threat_msg)

        mentions = await _count_anonymized_case_mentions(db, val)
        new_verdict = "EXPOSURE_DETECTED" if (flagged or mentions > 0) else "CLEAR"
        if (flagged or mentions > 0) and prev_verdict != new_verdict:
            alerts_created.append(
                MonitorAlert(
                    id=uuid.uuid4(),
                    user_id=target.user_id,
                    org_id=target.org_id,
                    target_id=target.id,
                    severity="CRITICAL" if flagged else "WARNING",
                    alert_type="IDENTITY_EXPOSURE",
                    title=f"Exposure Alert for Monitored {ttype.upper()}",
                    summary=f"{threat_msg} Anonymized scam pattern matches: {mentions}.",
                    details_json={"target_type": ttype, "anonymized_match_count": mentions, "flagged": flagged},
                )
            )
        target.last_safety_verdict = new_verdict
        target.last_privacy_score = 40 if (flagged or mentions > 0) else 95
        target.last_tracker_count = mentions
        target.last_checked_at = now
        audit_snapshot = {
            "target_type": ttype,
            "safety_verdict": new_verdict,
            "privacy_score": target.last_privacy_score,
            "anonymized_match_count": mentions,
            "advance_warnings": [threat_msg] if (flagged or mentions > 0) else [],
        }

    for al in alerts_created:
        db.add(al)

    # Mirror CRITICAL alerts to Family Shield Guardian owner if this user is a protected member
    if target.user_id and any(a.severity == "CRITICAL" for a in alerts_created):
        try:
            fam_res = await db.execute(
                select(FamilyShieldMember).where(
                    FamilyShieldMember.member_user_id == target.user_id,
                    FamilyShieldMember.status == "active",
                )
            )
            links = fam_res.scalars().all()
            for link in links:
                for al in alerts_created:
                    if al.severity == "CRITICAL":
                        db.add(
                            MonitorAlert(
                                id=uuid.uuid4(),
                                user_id=link.owner_user_id,
                                org_id=None,
                                target_id=target.id,
                                severity="CRITICAL",
                                alert_type=al.alert_type,
                                title=f"[Family Guardian] {al.title}",
                                summary=f"Triggered on protected family member ({link.relationship_label}): {al.summary}",
                                details_json={**al.details_json, "family_member_email": link.member_email},
                            )
                        )
        except Exception as fam_exc:
            logger.debug("Family mirror skipped: %s", fam_exc)

    await db.commit()

    # Best-effort B2C notifications & B2B SSE / Signed Webhook emission
    if target.user_id and alerts_created:
        try:
            from domain.services.notification_service import NotificationService

            for al in alerts_created[:2]:
                await NotificationService.create_notification(
                    db,
                    user_id=target.user_id,
                    title=al.title,
                    message=al.summary,
                    type="pro_shield_warning",
                )
        except Exception as n_exc:
            logger.debug("In-app notification note: %s", n_exc)

    if target.org_id and alerts_created:
        for al in alerts_created:
            try:
                await tenant_alert_broadcaster.broadcast_to_tenant(
                    tenant_id=str(target.org_id),
                    event_type="shield_warning",
                    data={
                        "alert_id": str(al.id),
                        "target_id": str(target.id),
                        "target_value": target.target_value,
                        "severity": al.severity,
                        "alert_type": al.alert_type,
                        "title": al.title,
                        "summary": al.summary,
                        "details": al.details_json,
                        "timestamp": now.isoformat(),
                    },
                )
            except Exception as sse_exc:
                logger.debug("Tenant SSE broadcast skipped: %s", sse_exc)
            await _dispatch_b2b_signed_webhook(target, al)

    return {
        "target_id": str(target.id),
        "target_value": target.target_value,
        "target_type": ttype,
        "safety_verdict": target.last_safety_verdict,
        "privacy_score": target.last_privacy_score,
        "tracker_count": target.last_tracker_count,
        "alerts_generated": len(alerts_created),
        "audit": audit_snapshot,
    }
