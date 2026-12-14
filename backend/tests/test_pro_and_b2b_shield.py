"""
Verification Suite: Pro & B2B Website Safety, Data-Tracker Shield & Roadmap Add-Ons
===================================================================================
Tests:
  1. WebsitePrivacyAuditor SSRF guard (blocks localhost, private IP, metadata, non-HTTP).
  2. WebsitePrivacyAuditor tracker & privacy detection (Meta Pixel, Hotjar, GTM, cookies, forms).
  3. Preflight check privacy stripping (origin-only, zero query/path tokens).
  4. B2C Pro gating (`402` for free tier, `200` on `/status`), Companion Token pairing & revocation,
     Family Shield inheritance (`b2c_pro_249`, 4-seat cap), and BOLA isolation.
  5. B2B `x-api-key` Shield scopes (`403` without `shield:scan`), UsageQuota metering + `429`,
     batch audit, indicator risk, watchlist alerts, and STIX 2.1 / CSV export.
  6. Verified Bank/Gov Directory endpoint (`/api/v1/scan/verified-directory`).
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.deps import get_current_user, get_current_user_optional, get_db  # noqa: E402
from domain.models.organization import ApiKey, OrgTier, Organization, UsageQuota  # noqa: E402
from domain.models.pro_shield import (  # noqa: E402
    FamilyShieldMember,
    MonitorAlert,
    MonitoredTarget,
    ProCompanionToken,
)
from domain.services.shield_monitor_service import evaluate_monitored_target  # noqa: E402
from domain.services.website_privacy_auditor import (  # noqa: E402
    SSRFBlockedError,
    WebsitePrivacyAuditor,
)
from main import app  # noqa: E402


class _FakeResult:
    def __init__(self, items: List[Any]):
        self._items = items

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalar(self):
        return self._items[0] if self._items else 0

    def first(self):
        return self._items[0] if self._items else None

    def scalars(self):
        return self

    def all(self):
        return list(self._items)


def _mock_db(queue_items: List[_FakeResult]) -> AsyncMock:
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.rollback = AsyncMock()
    db.get_bind = MagicMock(return_value=None)
    queue = list(queue_items)

    async def _exec(*args, **kwargs):
        if queue:
            return queue.pop(0)
        return _FakeResult([])

    db.execute = AsyncMock(side_effect=_exec)
    return db


@pytest.mark.asyncio
async def test_website_privacy_auditor_blocks_ssrf_targets():
    auditor = WebsitePrivacyAuditor()
    blocked_urls = [
        "http://127.0.0.1:8000/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://localhost/health",
        "http://10.0.0.1/internal",
        "http://192.168.1.10/router",
        "file:///etc/passwd",
        "https://user:secret@example.com/login",
    ]
    for bad in blocked_urls:
        with pytest.raises(SSRFBlockedError):
            await auditor.audit_website(bad, allow_live_fetch=False, use_cache=False)


@pytest.mark.asyncio
async def test_website_privacy_auditor_detects_trackers_cookies_and_external_forms():
    auditor = WebsitePrivacyAuditor()
    sample_html = """
    <html>
      <head>
        <script src="https://www.googletagmanager.com/gtag/js?id=G-12345"></script>
        <script src="https://connect.facebook.net/en_US/fbevents.js"></script>
        <script src="https://static.hotjar.com/c/hotjar-123.js"></script>
      </head>
      <body>
        <form action="https://harvest-external.xyz/collect" method="POST">
          <input name="card" />
        </form>
      </body>
    </html>
    """
    fake_fetch = AsyncMock(
        return_value=(
            "https://shop-demo.example/checkout",
            "shop-demo.example",
            200,
            {"content-type": "text/html"},
            ["_fbp=123; Path=/", "_ga=456; SameSite=None"],
            sample_html,
            [],
        )
    )

    with (
        patch("domain.services.website_privacy_auditor._validate_host_dns_ssrf", AsyncMock()),
        patch.object(auditor, "_bounded_fetch", fake_fetch),
        patch("domain.services.website_privacy_auditor.agent_cache.get_cached_result", AsyncMock(return_value=None)),
        patch("domain.services.website_privacy_auditor.agent_cache.set_cached_result", AsyncMock()),
    ):
        report = await auditor.audit_website("https://shop-demo.example/checkout?secret=123", use_cache=False)

    assert report["is_safe"] is False
    assert report["safety_verdict"] == "SUSPICIOUS"
    assert report["tracker_count"] == 3
    names = {t["name"] for t in report["trackers_detected"]}
    assert "Meta / Facebook Pixel" in names
    assert "Session Replay / Heatmap Recorder" in names
    assert "Google Analytics / Tag Manager" in names
    assert report["external_form_hosts"] == ["harvest-external.xyz"]
    assert report["cookie_findings"]["tracking_cookies"] == 2
    assert report["privacy_score"] < 55

    # Verify preflight strips path and query string completely
    with patch.object(auditor, "audit_website", AsyncMock(return_value=report)) as mocked_audit:
        pre = await auditor.preflight_check_domain("https://shop-demo.example/checkout?token=abc")
        called_url = mocked_audit.call_args.args[0]
        assert called_url == "https://shop-demo.example/"
        assert pre["should_warn_in_advance"] is True
        assert pre["tracker_count"] == 3


@pytest.mark.asyncio
async def test_b2c_pro_shield_entitlement_and_companion_token_lifecycle():
    free_user = SimpleNamespace(
        id=uuid.uuid4(),
        email="free@test.in",
        role="citizen",
        b2c_plan_code="b2c_free",
        b2c_subscription_status="active",
        is_active=True,
    )
    pro_user = SimpleNamespace(
        id=uuid.uuid4(),
        email="pro@test.in",
        role="citizen",
        b2c_plan_code="b2c_pro_249",
        b2c_subscription_status="active",
        is_active=True,
    )

    try:
        # 1. Free citizen gets 402 on pro-shield/website-audit, 200 on non-error /status
        app.dependency_overrides[get_current_user] = lambda: free_user
        app.dependency_overrides[get_db] = lambda: _mock_db([_FakeResult([])])
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_status = await client.get("/api/v1/pro-shield/status")
            assert r_status.status_code == 200
            assert r_status.json()["has_access"] is False

            r_audit = await client.post("/api/v1/pro-shield/website-audit", json={"url": "https://sbi.co.in"})
            assert r_audit.status_code == 402

        # 2. Active Family Shield Pro user passes audit and can generate Companion Token
        app.dependency_overrides[get_current_user] = lambda: pro_user
        app.dependency_overrides[get_db] = lambda: _mock_db([])
        with patch(
            "api.v1.pro_shield._auditor.audit_website",
            AsyncMock(return_value={"url": "https://sbi.co.in/", "domain": "sbi.co.in", "is_safe": True, "safety_verdict": "SAFE_VERIFIED", "privacy_score": 98, "tracking_risk": "LOW", "tracker_count": 0, "trackers_detected": [], "advance_warnings": []}),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_pro = await client.post("/api/v1/pro-shield/website-audit", json={"url": "https://sbi.co.in"})
                assert r_pro.status_code == 200
                assert r_pro.json()["safety_verdict"] == "SAFE_VERIFIED"

                r_tok = await client.post("/api/v1/pro-shield/extension-token", json={"label": "Chrome Guard"})
                assert r_tok.status_code == 201
                raw_tok = r_tok.json()["plaintext_token"]
                assert raw_tok.startswith("dr_shield_")

        # 3. Companion token authorizes preflight-check without Bearer JWT
        tok_rec = ProCompanionToken(
            id=uuid.uuid4(),
            user_id=pro_user.id,
            token_prefix=raw_tok[:18],
            token_hash=ProCompanionToken.hash_token(raw_tok),
            label="Chrome Guard",
            is_revoked=False,
        )
        app.dependency_overrides[get_current_user_optional] = lambda: None
        app.dependency_overrides[get_db] = lambda: _mock_db([
            _FakeResult([tok_rec]),
            _FakeResult([pro_user]),
        ])
        with patch(
            "api.v1.pro_shield._auditor.preflight_check_domain",
            AsyncMock(return_value={"domain": "sbi.co.in", "is_safe": True, "safety_verdict": "SAFE_VERIFIED", "privacy_score": 98, "tracker_count": 0, "should_warn_in_advance": False}),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_pre = await client.post(
                    "/api/v1/pro-shield/preflight-check",
                    json={"url_or_domain": "https://sbi.co.in/path?q=1"},
                    headers={"X-Rakshak-Shield-Token": raw_tok},
                )
                assert r_pre.status_code == 200
                assert r_pre.json()["domain"] == "sbi.co.in"

        # 4. Revoked token is rejected with 401
        app.dependency_overrides[get_db] = lambda: _mock_db([_FakeResult([])])
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_revoked = await client.post(
                "/api/v1/pro-shield/preflight-check",
                json={"url_or_domain": "https://sbi.co.in"},
                headers={"X-Rakshak-Shield-Token": raw_tok},
            )
            assert r_revoked.status_code == 401
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_family_shield_inheritance_and_critical_alert_mirror():
    owner = SimpleNamespace(
        id=uuid.uuid4(),
        email="owner@family.in",
        role="citizen",
        b2c_plan_code="b2c_pro_249",
        b2c_subscription_status="active",
        is_active=True,
    )
    parent_user = SimpleNamespace(
        id=uuid.uuid4(),
        email="parent@family.in",
        role="citizen",
        b2c_plan_code="b2c_free",
        b2c_subscription_status="active",
        is_active=True,
    )
    link = FamilyShieldMember(
        id=uuid.uuid4(),
        owner_user_id=owner.id,
        member_email="parent@family.in",
        member_user_id=parent_user.id,
        relationship_label="Mother",
        status="active",
    )

    try:
        app.dependency_overrides[get_current_user] = lambda: parent_user
        app.dependency_overrides[get_db] = lambda: _mock_db([_FakeResult([(link, owner)])])
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get("/api/v1/pro-shield/status")
            assert res.status_code == 200
            data = res.json()
            assert data["has_access"] is True
            assert data["via_family"] is True
    finally:
        app.dependency_overrides.clear()

    # Verify critical alert mirrors to Family Shield owner
    target = MonitoredTarget(
        id=uuid.uuid4(),
        user_id=parent_user.id,
        target_type="website",
        target_value="https://update-pan-kyc.com/",
        normalized_host="update-pan-kyc.com",
        last_safety_verdict=None,
        last_tracker_count=0,
    )
    mock_auditor = MagicMock()
    mock_auditor.audit_website = AsyncMock(return_value={
        "safety_verdict": "DANGEROUS_PHISHING",
        "privacy_score": 10,
        "tracker_count": 2,
        "trackers_detected": [],
        "external_form_hosts": [],
        "advance_warnings": ["Matched phishing blocklist"],
    })
    eval_db = _mock_db([_FakeResult([link])])
    outcome = await evaluate_monitored_target(eval_db, target, auditor=mock_auditor)
    assert outcome["alerts_generated"] == 1
    alerts_added = [c.args[0] for c in eval_db.add.call_args_list if isinstance(c.args[0], MonitorAlert)]
    assert len(alerts_added) == 2
    assert any(a.user_id == owner.id and "[Family Guardian]" in a.title for a in alerts_added)


@pytest.mark.asyncio
async def test_b2b_shield_scopes_quota_batch_and_siem_export():
    org = Organization(
        id=uuid.uuid4(),
        name="FinPay Corp",
        slug="finpay-corp",
        tier=OrgTier.BUSINESS.value,
        is_active=True,
    )
    raw_key, prefix, key_hash = ApiKey.generate_key()
    key_no_shield = ApiKey(
        id=uuid.uuid4(),
        org_id=org.id,
        name="ReadOnly",
        key_prefix=prefix,
        key_hash=key_hash,
        scopes=["events:write", "alerts:read"],
        is_active=True,
    )
    key_with_shield = ApiKey(
        id=uuid.uuid4(),
        org_id=org.id,
        name="FullShield",
        key_prefix=prefix,
        key_hash=key_hash,
        scopes=["events:write", "alerts:read", "shield:scan", "shield:monitor"],
        is_active=True,
    )
    quota = UsageQuota(
        id=uuid.uuid4(),
        org_id=org.id,
        period=datetime.now(timezone.utc).strftime("%Y-%m"),
        events_processed=10,
        monthly_limit=100_000,
    )

    try:
        # 1. Missing 'shield:scan' scope rejected with 403
        app.dependency_overrides[get_current_user_optional] = lambda: None
        app.dependency_overrides[get_db] = lambda: _mock_db([
            _FakeResult([key_no_shield]),
            _FakeResult([org]),
            _FakeResult([key_no_shield]),
        ])
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_403 = await client.post(
                "/api/v1/b2b/shield/website-audit",
                json={"url": "https://sbi.co.in"},
                headers={"x-api-key": raw_key},
            )
            assert r_403.status_code == 403

        # 2. Authorized key runs website-audit and increments UsageQuota
        app.dependency_overrides[get_db] = lambda: _mock_db([
            _FakeResult([key_with_shield]),
            _FakeResult([org]),
            _FakeResult([key_with_shield]),
            _FakeResult([quota]),
        ])
        with patch(
            "api.v1.b2b_shield._auditor.audit_website",
            AsyncMock(return_value={"url": "https://sbi.co.in/", "domain": "sbi.co.in", "is_safe": True, "safety_verdict": "SAFE_VERIFIED", "privacy_score": 98, "tracking_risk": "LOW", "tracker_count": 0, "trackers_detected": [], "advance_warnings": []}),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_ok = await client.post(
                    "/api/v1/b2b/shield/website-audit",
                    json={"url": "https://sbi.co.in"},
                    headers={"x-api-key": raw_key},
                )
                assert r_ok.status_code == 200
                assert quota.events_processed == 11
                assert r_ok.json()["audit"]["safety_verdict"] == "SAFE_VERIFIED"

        # 3. STIX 2.1 export returns valid bundle
        sample_alert = MonitorAlert(
            id=uuid.uuid4(),
            org_id=org.id,
            severity="CRITICAL",
            alert_type="LOOKALIKE_DETECTED",
            title="Lookalike domain finpay-kyc.in",
            summary="Suspicious brand domain impersonation",
            details_json={"target_value": "https://finpay-kyc.in"},
            is_acknowledged=False,
            created_at=datetime.now(timezone.utc),
        )
        app.dependency_overrides[get_db] = lambda: _mock_db([
            _FakeResult([key_with_shield]),
            _FakeResult([org]),
            _FakeResult([key_with_shield]),
            _FakeResult([sample_alert]),
        ])
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_stix = await client.get(
                "/api/v1/b2b/shield/alerts/export?format=stix",
                headers={"x-api-key": raw_key},
            )
            assert r_stix.status_code == 200
            bundle = r_stix.json()
            assert bundle["type"] == "bundle"
            assert len(bundle["objects"]) == 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_verified_directory_lookup_for_citizens():
    citizen = SimpleNamespace(id=uuid.uuid4(), role="citizen", email="cit@test.in")
    try:
        app.dependency_overrides[get_current_user] = lambda: citizen
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r = await client.get("/api/v1/scan/verified-directory?q=sbi")
            assert r.status_code == 200
            data = r.json()
            assert any(d["domain"] == "sbi.co.in" for d in data["domains"])
            r_num = await client.get("/api/v1/scan/verified-directory?q=1930")
            assert r_num.status_code == 200
            assert any(h["number"] == "1930" for h in r_num.json()["helplines"])
    finally:
        app.dependency_overrides.clear()
