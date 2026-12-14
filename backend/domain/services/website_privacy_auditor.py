"""
Website Safety & Data-Tracker Auditing Service
==============================================
Shared core engine used by BOTH:
  - Paid B2C Pro Shield (`/api/v1/pro-shield/*`)
  - Enterprise B2B Shield API (`/api/v1/b2b/shield/*`)
  - Companion Browser Guard Preflight Checks

Security controls:
  - Strict scheme allowlist (`http`, `https` only) & userinfo rejection
  - SSRF IP & hostname defense (`localhost`, `*.local`, `*.internal`,
    loopback, RFC 1918 private, link-local / cloud metadata `169.254.169.254`)
  - Manual redirect validation (<= 3 hops, re-validating each Location target)
  - Strict 5.0s network timeout and 1 MB HTML body read cap
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

from infrastructure.cache.agent_cache import agent_cache
from infrastructure.osint.scanner import OSINTScanner

logger = logging.getLogger(__name__)

_MAX_REDIRECTS = 3
_MAX_BODY_BYTES = 1_048_576  # 1 MB HTML scan limit
_HTTP_TIMEOUT_S = 5.0

_FORBIDDEN_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}

_FORBIDDEN_SUFFIXES = (".localhost", ".local", ".internal", ".arpa")

# Categorized tracker & telemetry signatures:
# (signature_pattern, label, category, risk_weight, plain_language_data_note)
_TRACKER_SIGNATURES: Tuple[Tuple[re.Pattern[str], str, str, int, str], ...] = (
    # Ad-Tech & Cross-Site Retargeting
    (
        re.compile(r"(connect\.facebook\.net|fbq\s*\(|facebook\.com/tr\b)", re.IGNORECASE),
        "Meta / Facebook Pixel",
        "ad_tech",
        16,
        "Tracks page visits, clicks, and conversions across sites for ad targeting.",
    ),
    (
        re.compile(r"(doubleclick\.net|googlesyndication\.com|googleadservices\.com)", re.IGNORECASE),
        "Google Ads / DoubleClick",
        "ad_tech",
        15,
        "Shares browsing behavior with cross-site advertising networks.",
    ),
    (
        re.compile(r"(analytics\.tiktok\.com|ttq\.load\b)", re.IGNORECASE),
        "TikTok Pixel",
        "ad_tech",
        16,
        "Sends page activity and conversion metadata to TikTok ad servers.",
    ),
    (
        re.compile(r"(criteo\.(?:com|net)|taboola\.com|outbrain\.com)", re.IGNORECASE),
        "Third-Party Retargeting Network",
        "ad_tech",
        15,
        "Builds cross-site behavioral ad profiles (Criteo / Taboola / Outbrain).",
    ),
    (
        re.compile(r"(snap\.licdn\.com|ads-twitter\.com|static\.ads-twitter\.com)", re.IGNORECASE),
        "Social Ad Conversion Tracker",
        "ad_tech",
        12,
        "Reports browsing events back to LinkedIn / X advertising platforms.",
    ),
    # Behavioral Analytics
    (
        re.compile(r"(googletagmanager\.com|google-analytics\.com|gtag\s*\(|gtag/js)", re.IGNORECASE),
        "Google Analytics / Tag Manager",
        "analytics",
        8,
        "Logs page views, session duration, device attributes, and script tags.",
    ),
    (
        re.compile(r"(mixpanel\.com|cdn\.mxpnl\.com|amplitude\.com|cdn\.segment\.com)", re.IGNORECASE),
        "Product Event Analytics (Mixpanel / Amplitude / Segment)",
        "analytics",
        10,
        "Captures granular user clicks, funnels, and behavioral telemetry.",
    ),
    # Session Replay & Device Fingerprinting
    (
        re.compile(r"(static\.hotjar\.com|clarity\.ms|fullstory\.com|cdn\.logrocket\.io|mouseflow\.com)", re.IGNORECASE),
        "Session Replay / Heatmap Recorder",
        "session_replay_fingerprinting",
        22,
        "Records mouse movements, scrolling, clicks, and page interactions in real time.",
    ),
    (
        re.compile(r"(fpjs\.io|fingerprintjs|openfpcdn\.io|clientjs)", re.IGNORECASE),
        "Browser Fingerprinting SDK",
        "session_replay_fingerprinting",
        24,
        "Collects hardware, canvas, and browser signatures to uniquely identify devices without cookies.",
    ),
    (
        re.compile(r"(toDataURL\s*\(|getParameter\s*\(\s*(?:37445|37446)|AudioContext)", re.IGNORECASE),
        "Canvas / WebGL / Audio Fingerprinting Heuristic",
        "session_replay_fingerprinting",
        20,
        "Script probes graphics/audio APIs typically used for covert device fingerprinting.",
    ),
)

_TRACKING_COOKIE_PREFIXES = (
    "_ga",
    "_gid",
    "_gat",
    "_gcl_",
    "_fbp",
    "_fbc",
    "fr=",
    "_tt_",
    "_hj",
    "__utm",
    "mp_",
    "ajs_",
    "amplitude_id",
)

_SCRIPT_SRC_RE = re.compile(r"<script[^>]+src=[\"']([^\"'>\s]+)[\"']", re.IGNORECASE)
_FORM_ACTION_RE = re.compile(r"<form[^>]+action=[\"']([^\"'>\s]+)[\"']", re.IGNORECASE)
_PIXEL_BEACON_RE = re.compile(r"<(?:img|iframe)[^>]+src=[\"']([^\"'>\s]+)[\"']", re.IGNORECASE)

_BRAND_KEYWORDS = (
    "sbi",
    "hdfc",
    "icici",
    "axis",
    "kotak",
    "paytm",
    "phonepe",
    "gpay",
    "npci",
    "uidai",
    "aadhaar",
    "rbi",
    "incometax",
    "irctc",
    "epfo",
)


class SSRFBlockedError(ValueError):
    """Raised when a target URL resolves to an internal, private, or disallowed network."""


def _is_forbidden_ip(raw_ip: str) -> bool:
    try:
        ip = ipaddress.ip_address(raw_ip.split("%", 1)[0])
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        return True


def normalize_target_url(raw_url: str) -> Tuple[str, str]:
    """Validates URL syntax/scheme and returns `(normalized_url, hostname)`."""
    candidate = (raw_url or "").strip()
    if not candidate:
        raise ValueError("URL or domain cannot be empty.")

    if "://" not in candidate:
        candidate = "https://" + candidate

    parsed = urllib.parse.urlsplit(candidate)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise SSRFBlockedError(f"Unsupported URL scheme '{scheme}'. Only http and https are allowed.")

    if parsed.username or parsed.password:
        raise SSRFBlockedError("Credentials embedded in URL are not allowed.")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or len(host) > 253:
        raise ValueError("Invalid target hostname.")

    if host in _FORBIDDEN_HOSTNAMES or any(host.endswith(suf) for suf in _FORBIDDEN_SUFFIXES):
        raise SSRFBlockedError(f"Blocked internal/reserved hostname '{host}'.")

    # If host is an IP literal, verify immediately
    try:
        ipaddress.ip_address(host)
        if _is_forbidden_ip(host):
            raise SSRFBlockedError(f"Blocked non-public IP target '{host}'.")
    except ValueError:
        pass

    normalized = urllib.parse.urlunsplit(
        (scheme, parsed.netloc.lower(), parsed.path or "/", parsed.query, "")
    )
    return normalized, host


async def _validate_host_dns_ssrf(host: str) -> None:
    """Resolves DNS asynchronously and blocks any private/loopback/metadata target."""
    try:
        ipaddress.ip_address(host)
        if _is_forbidden_ip(host):
            raise SSRFBlockedError(f"Blocked non-public IP '{host}'.")
        return
    except ValueError:
        pass

    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        # Unresolvable offline or non-existent domain — handled gracefully as static audit
        return

    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            resolved_ip = sockaddr[0]
            if _is_forbidden_ip(resolved_ip):
                raise SSRFBlockedError(
                    f"Target hostname '{host}' resolves to blocked internal IP range."
                )


def _detect_lookalike_brand(host: str, osint_scanner: OSINTScanner) -> Optional[str]:
    if not host:
        return None
    for good in osint_scanner.VERIFIED_LEGITIMATE_DOMAINS:
        if osint_scanner.matches_domain(host, good):
            return None
    for kw in _BRAND_KEYWORDS:
        if kw in host:
            return f"Hostname '{host}' contains protected brand/gov keyword '{kw}' outside official domain registry."
    if "xn--" in host:
        return f"Hostname '{host}' uses punycode/IDN encoding often seen in homograph phishing."
    return None


class WebsitePrivacyAuditor:
    """
    Audits any external website for phishing/safety threats AND third-party data
    tracking, cookies, fingerprinting, and missing privacy headers.
    """

    def __init__(self, osint_scanner: Optional[OSINTScanner] = None) -> None:
        self._osint = osint_scanner or OSINTScanner()

    async def _bounded_fetch(
        self,
        normalized_url: str,
        initial_host: str,
    ) -> Tuple[str, str, int, Dict[str, str], List[str], str, List[str]]:
        """
        Fetches response headers + up to 1 MB body safely with manual SSRF-validated redirects.
        Returns `(final_url, final_host, status_code, headers_lower, set_cookies, html_body, redirect_hosts)`
        or raises `SSRFBlockedError` if any redirect targets internal network.
        """
        current_url = normalized_url
        current_host = initial_host
        redirect_hosts: List[str] = []

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(_HTTP_TIMEOUT_S),
            follow_redirects=False,
            headers={
                "User-Agent": "DigitalRakshak-PrivacyShield/1.0 (+https://digitalrakshak.in)",
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            },
        ) as client:
            for _ in range(_MAX_REDIRECTS + 1):
                await _validate_host_dns_ssrf(current_host)
                resp = await client.get(current_url)

                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        break
                    joined = urllib.parse.urljoin(current_url, location)
                    next_url, next_host = normalize_target_url(joined)
                    if next_host != current_host:
                        redirect_hosts.append(next_host)
                    current_url = next_url
                    current_host = next_host
                    continue

                headers_lower = {k.lower(): v for k, v in resp.headers.items()}
                set_cookies = resp.headers.get_list("set-cookie")
                body_bytes = resp.content[:_MAX_BODY_BYTES]
                html_text = body_bytes.decode("utf-8", errors="replace")
                return (
                    current_url,
                    current_host,
                    resp.status_code,
                    headers_lower,
                    set_cookies,
                    html_text,
                    redirect_hosts,
                )

        raise ValueError("Too many HTTP redirects while inspecting target website.")

    def _analyze_html_and_headers(
        self,
        *,
        host: str,
        final_url: str,
        headers_lower: Dict[str, str],
        set_cookies: List[str],
        html: str,
    ) -> Dict[str, Any]:
        trackers: List[Dict[str, Any]] = []
        seen_tracker_names = set()
        penalty = 0

        # Extract third-party script & pixel targets for inspection alongside inline HTML
        ext_scripts: List[str] = []
        for match in _SCRIPT_SRC_RE.findall(html):
            ext_scripts.append(match)
        for match in _PIXEL_BEACON_RE.findall(html):
            ext_scripts.append(match)

        combined_surface = html + "\n" + "\n".join(ext_scripts)
        for pattern, name, category, weight, data_note in _TRACKER_SIGNATURES:
            if pattern.search(combined_surface) and name not in seen_tracker_names:
                seen_tracker_names.add(name)
                trackers.append(
                    {
                        "name": name,
                        "category": category,
                        "risk": "HIGH" if weight >= 18 else ("MODERATE" if weight >= 12 else "LOW"),
                        "data_collected": data_note,
                    }
                )
                penalty += weight

        # External third-party script host count (beyond primary host)
        third_party_hosts = set()
        for src in ext_scripts:
            if src.startswith(("http://", "https://", "//")):
                src_host = self._osint.extract_domain("https:" + src if src.startswith("//") else src)
                if src_host and not self._osint.matches_domain(src_host, host):
                    third_party_hosts.add(src_host)

        if len(third_party_hosts) >= 6:
            penalty += min(20, (len(third_party_hosts) - 4) * 3)

        # Cross-origin form exfiltration check
        external_form_hosts: List[str] = []
        for action in _FORM_ACTION_RE.findall(html):
            if action.startswith(("http://", "https://")):
                action_host = self._osint.extract_domain(action)
                if action_host and not self._osint.matches_domain(action_host, host):
                    external_form_hosts.append(action_host)
        if external_form_hosts:
            penalty += 18

        # Cookies inspection
        tracking_cookie_count = 0
        insecure_cookie_flags = 0
        for raw_cookie in set_cookies:
            cookie_l = raw_cookie.lower()
            name_part = cookie_l.split("=", 1)[0].strip()
            if any(name_part.startswith(pref.rstrip("=")) for pref in _TRACKING_COOKIE_PREFIXES):
                tracking_cookie_count += 1
            if "samesite=none" in cookie_l or "secure" not in cookie_l:
                insecure_cookie_flags += 1

        if tracking_cookie_count > 0:
            penalty += min(15, tracking_cookie_count * 4)
        if insecure_cookie_flags > 0 and final_url.startswith("https://"):
            penalty += min(8, insecure_cookie_flags * 2)

        # Privacy & Security headers
        sec_headers = {
            "hsts": "strict-transport-security" in headers_lower,
            "csp": "content-security-policy" in headers_lower,
            "referrer_policy": "referrer-policy" in headers_lower,
            "permissions_policy": "permissions-policy" in headers_lower,
            "x_frame_options": "x-frame-options" in headers_lower,
        }
        missing_privacy_headers = sum(
            1 for k in ("csp", "referrer_policy", "permissions_policy") if not sec_headers[k]
        )
        penalty += missing_privacy_headers * 3

        privacy_score = max(0, min(100, 100 - penalty))
        if privacy_score >= 80 and not external_form_hosts:
            tracking_risk = "LOW"
        elif privacy_score >= 55:
            tracking_risk = "MODERATE"
        elif privacy_score >= 30:
            tracking_risk = "HIGH"
        else:
            tracking_risk = "CRITICAL"

        return {
            "trackers_detected": trackers,
            "tracker_count": len(trackers),
            "third_party_script_hosts": sorted(third_party_hosts)[:20],
            "external_form_hosts": sorted(set(external_form_hosts)),
            "cookie_findings": {
                "total_cookies": len(set_cookies),
                "tracking_cookies": tracking_cookie_count,
                "weak_cookie_flags": insecure_cookie_flags,
            },
            "security_headers": sec_headers,
            "privacy_score": privacy_score,
            "tracking_risk": tracking_risk,
        }

    async def audit_website(
        self,
        raw_url: str,
        *,
        allow_live_fetch: bool = True,
        use_cache: bool = True,
    ) -> Dict[str, Any]:
        """Performs full SSRF-safe Safety + Data-Tracker audit on a target URL."""
        normalized_url, host = normalize_target_url(raw_url)
        await _validate_host_dns_ssrf(host)

        cache_key = f"{normalized_url}"
        if use_cache:
            cached = await agent_cache.get_cached_result("website_audit", cache_key)
            if isinstance(cached, dict) and cached.get("domain") == host:
                return dict(cached, cached=True)

        osint_res = self._osint.check_url(normalized_url)
        lookalike_warning = _detect_lookalike_brand(host, self._osint)

        fetch_status = "STATIC_ONLY"
        final_url = normalized_url
        final_host = host
        http_status: Optional[int] = None
        redirect_hosts: List[str] = []
        audit_details: Dict[str, Any] = {
            "trackers_detected": [],
            "tracker_count": 0,
            "third_party_script_hosts": [],
            "external_form_hosts": [],
            "cookie_findings": {"total_cookies": 0, "tracking_cookies": 0, "weak_cookie_flags": 0},
            "security_headers": {},
            "privacy_score": 85 if normalized_url.startswith("https://") else 55,
            "tracking_risk": "LOW" if normalized_url.startswith("https://") else "MODERATE",
        }

        if allow_live_fetch:
            try:
                (
                    final_url,
                    final_host,
                    http_status,
                    headers_lower,
                    set_cookies,
                    html_text,
                    redirect_hosts,
                ) = await self._bounded_fetch(normalized_url, host)
                fetch_status = "LIVE_INSPECTED"
                audit_details = self._analyze_html_and_headers(
                    host=final_host,
                    final_url=final_url,
                    headers_lower=headers_lower,
                    set_cookies=set_cookies,
                    html=html_text,
                )
            except SSRFBlockedError:
                raise
            except Exception as fetch_exc:
                logger.info("Live fetch fallback for %s: %s", host, fetch_exc)
                fetch_status = "UNREACHABLE_STATIC_AUDIT"

        # Combine OSINT safety verdict + TLS + external forms + lookalike + tracker risk
        advance_warnings: List[str] = []
        osint_status = str(osint_res.get("indicator_status") or "UNKNOWN_UNVERIFIED")
        is_https = final_url.startswith("https://")

        if not is_https:
            audit_details["privacy_score"] = max(0, audit_details["privacy_score"] - 25)
            advance_warnings.append("Unencrypted HTTP connection: traffic and form inputs can be intercepted.")

        if lookalike_warning:
            advance_warnings.append(lookalike_warning)

        if redirect_hosts:
            advance_warnings.append(
                f"Redirects across external domain(s): {', '.join(redirect_hosts[:3])}."
            )

        if audit_details["external_form_hosts"]:
            advance_warnings.append(
                f"Forms submit user data to external domain(s): {', '.join(audit_details['external_form_hosts'][:3])}."
            )

        if audit_details["tracker_count"] > 0:
            top_names = ", ".join(t["name"] for t in audit_details["trackers_detected"][:4])
            advance_warnings.append(
                f"Detected {audit_details['tracker_count']} active tracking script(s)/SDK(s): {top_names}."
            )

        if audit_details["cookie_findings"].get("tracking_cookies", 0) > 0:
            advance_warnings.append(
                f"Sets {audit_details['cookie_findings']['tracking_cookies']} third-party/analytics tracking cookie(s)."
            )

        if osint_status == "KNOWN_MALICIOUS":
            safety_verdict = "DANGEROUS_PHISHING"
            is_safe = False
            risk_level = "CRITICAL"
            advance_warnings.insert(0, str(osint_res.get("threat") or "Matched known phishing threat database."))
        elif osint_status == "SUSPICIOUS" or lookalike_warning or audit_details["external_form_hosts"]:
            safety_verdict = "SUSPICIOUS"
            is_safe = False
            risk_level = "HIGH"
            if osint_res.get("threat") and osint_res["threat"] not in advance_warnings:
                advance_warnings.insert(0, str(osint_res["threat"]))
        elif not is_https or audit_details["tracking_risk"] in ("HIGH", "CRITICAL"):
            safety_verdict = "UNSAFE_TRACKING" if is_https else "SUSPICIOUS"
            is_safe = False
            risk_level = audit_details["tracking_risk"] if is_https else "HIGH"
        elif osint_status == "VERIFIED_LEGITIMATE":
            safety_verdict = "SAFE_VERIFIED"
            is_safe = True
            risk_level = "LOW"
        else:
            safety_verdict = "CAUTION" if audit_details["tracker_count"] > 0 else "SAFE_VERIFIED"
            is_safe = True
            risk_level = audit_details["tracking_risk"]

        result = {
            "url": normalized_url,
            "final_url": final_url,
            "domain": final_host,
            "fetch_status": fetch_status,
            "http_status": http_status,
            "is_safe": is_safe,
            "safety_verdict": safety_verdict,
            "risk_level": risk_level,
            "indicator_status": osint_status,
            "https_enforced": is_https,
            "privacy_score": audit_details["privacy_score"],
            "tracking_risk": audit_details["tracking_risk"],
            "tracker_count": audit_details["tracker_count"],
            "trackers_detected": audit_details["trackers_detected"],
            "third_party_script_hosts": audit_details["third_party_script_hosts"],
            "external_form_hosts": audit_details["external_form_hosts"],
            "cookie_findings": audit_details["cookie_findings"],
            "security_headers": audit_details["security_headers"],
            "advance_warnings": advance_warnings,
            "audited_at": datetime.now(timezone.utc).isoformat(),
            "cached": False,
        }

        await agent_cache.set_cached_result("website_audit", cache_key, result, ttl_seconds=900)
        return result

    async def preflight_check_domain(self, url_or_domain: str) -> Dict[str, Any]:
        """
        Privacy-first fast advance check extracting domain/origin ONLY (stripping path/query).
        Used by the Browser Guard extension & B2B link gateways.
        """
        normalized_url, host = normalize_target_url(url_or_domain)
        origin_url = f"{urllib.parse.urlsplit(normalized_url).scheme}://{host}/"

        cached = await agent_cache.get_cached_result("shield_preflight", host)
        if isinstance(cached, dict) and cached.get("domain") == host:
            return dict(cached, cached=True)

        audit = await self.audit_website(origin_url, allow_live_fetch=True, use_cache=True)
        preflight = {
            "domain": host,
            "origin": origin_url,
            "is_safe": audit["is_safe"],
            "safety_verdict": audit["safety_verdict"],
            "risk_level": audit["risk_level"],
            "privacy_score": audit["privacy_score"],
            "tracking_risk": audit["tracking_risk"],
            "tracker_count": audit["tracker_count"],
            "top_trackers": [t["name"] for t in audit["trackers_detected"][:5]],
            "should_warn_in_advance": (not audit["is_safe"]) or audit["tracking_risk"] in ("HIGH", "CRITICAL"),
            "advance_warnings": audit["advance_warnings"][:4],
            "checked_at": audit["audited_at"],
            "cached": False,
        }
        await agent_cache.set_cached_result("shield_preflight", host, preflight, ttl_seconds=900)
        return preflight
