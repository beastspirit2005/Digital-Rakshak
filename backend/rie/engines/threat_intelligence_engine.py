import ipaddress
import re
from typing import Any, Dict, List
from urllib.parse import urlparse
from shared.contracts.engine import IEngine
from rie.runtime_registry import RuntimeRegistry

_URL_SHORTENERS = {
    "bit.ly", "tinyurl.com", "t.co", "is.gd", "cutt.ly",
    "shorturl.at", "rb.gy", "ow.ly", "goo.gl", "tiny.cc",
}
_SUSPICIOUS_TLDS = {
    ".xyz", ".top", ".click", ".tk", ".ml", ".ga",
    ".cf", ".gq", ".buzz", ".work", ".support", ".zip",
}
_PROTECTED_INDIAN_BRANDS = {
    "sbi": ("sbi.co.in", "onlinesbi.sbi"),
    "hdfc": ("hdfcbank.com",),
    "icici": ("icicibank.com",),
    "axis": ("axisbank.com",),
    "paytm": ("paytm.com",),
    "phonepe": ("phonepe.com",),
    "rbi": ("rbi.org.in",),
    "npci": ("npci.org.in",),
    "uidai": ("uidai.gov.in",),
    "aadhaar": ("uidai.gov.in",),
    "parivahan": ("parivahan.gov.in",),
    "epfo": ("epfindia.gov.in",),
    "incometax": ("incometax.gov.in",),
}
_LURE_PATH_TOKENS = ("kyc", "verify", "update", "pan", "aadhaar", "reward", "refund", "login", ".apk", "suspend")
_IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b")


def analyze_urls_and_iocs(text: str) -> Dict[str, Any]:
    """
    Passive, deterministic threat-intel analyzer for Swarm 05 & Swarm 02.
    Never performs active outbound network lookups against suspect domains.
    """
    from raic.drio.case_understanding import CaseUnderstandingEngine

    entities = CaseUnderstandingEngine.extract_entities(text)
    urls = entities.get("urls", [])
    domains: List[str] = []
    flagged_urls: List[Dict[str, Any]] = []
    ips = sorted(set(_IPV4_RE.findall(text)))

    max_url_risk = 0.0
    for url in urls:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().strip(".")
        if not host:
            continue
        if host not in domains:
            domains.append(host)

        flags: List[str] = []
        risk = 0.25

        try:
            ipaddress.ip_address(host)
            flags.append("ip_hosted_url")
            risk += 0.45
        except ValueError:
            pass

        if host.startswith("xn--") or ".xn--" in host:
            flags.append("idn_punycode_homograph")
            risk += 0.40

        if host in _URL_SHORTENERS or any(host.endswith(f".{s}") for s in _URL_SHORTENERS):
            flags.append("url_shortener_obfuscation")
            risk += 0.30

        if any(host.endswith(tld) for tld in _SUSPICIOUS_TLDS):
            flags.append("suspicious_tld")
            risk += 0.30

        for brand, official_domains in _PROTECTED_INDIAN_BRANDS.items():
            if brand in host and not any(host == d or host.endswith(f".{d}") for d in official_domains):
                flags.append(f"brand_impersonation:{brand}")
                risk += 0.40

        path_q = f"{parsed.path or ''}?{parsed.query or ''}".lower()
        matched_lures = [tok for tok in _LURE_PATH_TOKENS if tok in path_q]
        if matched_lures:
            flags.append(f"lure_path:{','.join(matched_lures[:3])}")
            risk += 0.20

        if parsed.scheme == "http":
            flags.append("insecure_http")
            risk += 0.10

        url_risk = round(min(0.99, risk), 3)
        max_url_risk = max(max_url_risk, url_risk)
        if flags:
            flagged_urls.append({
                "url": url,
                "host": host,
                "flags": flags,
                "risk_score": url_risk,
            })

    total_iocs = (
        len(domains)
        + len(ips)
        + len(entities.get("upi_ids", []))
        + len(entities.get("phones", []))
    )

    return {
        "url_analysis": {
            "urls_inspected": len(urls),
            "flagged_urls": flagged_urls,
            "max_url_risk": max_url_risk,
        },
        "ioc_summary": {
            "domains": domains,
            "ips": ips,
            "upi_ids": entities.get("upi_ids", []),
            "phones": entities.get("phones", []),
            "utr_refs": entities.get("utr_refs", []),
            "total_iocs": total_iocs,
        },
    }


class ThreatIntelligenceEngine(IEngine):
    """
    Threat Intelligence Domain Engine.
    Uses ThreatRuntime/ReasoningRuntime plus passive URL, domain & IOC intelligence.
    """
    def __init__(self, registry: RuntimeRegistry):
        self._registry = registry

    @property
    def engine_name(self) -> str:
        return "ThreatIntelligenceEngine"

    async def analyze(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        text = payload.get("text")
        if not text:
            raise ValueError(f"{self.engine_name} requires 'text' in payload.")

        task_type = str(payload.get("task_type") or "threat_classification")
        passive_intel = analyze_urls_and_iocs(str(text))

        runtimes_used = []
        runtime_result: Dict[str, Any] = {}
        try:
            runtime = self._registry.get_runtime("threat_runtime")
            runtimes_used.append("threat_runtime")
            runtime_result = await runtime.infer({"text": text})
        except Exception:
            try:
                runtime = self._registry.get_runtime("reasoning_runtime")
                runtimes_used.append("reasoning_runtime")
                runtime_result = await runtime.infer({"text": text, "prompt": text})
            except Exception:
                runtime_result = {"threat_class": "UNKNOWN", "confidence": 0.0, "execution_time_ms": 0}

        threat_class = runtime_result.get("threat_class")
        if not threat_class and isinstance(runtime_result.get("response"), dict):
            threat_class = runtime_result["response"].get("decision") or runtime_result["response"].get("threat_class")

        base_conf = float(runtime_result.get("confidence", 0.0))
        url_risk = float(passive_intel["url_analysis"]["max_url_risk"])
        if passive_intel["url_analysis"]["flagged_urls"]:
            base_conf = max(base_conf, url_risk)
            if not threat_class or str(threat_class).lower() in ("unknown", "safe"):
                threat_class = "Phishing / Brand Impersonation"

        return {
            "threat_class": threat_class or "UNKNOWN",
            "confidence": round(min(0.99, base_conf), 4),
            "execution_time_ms": runtime_result.get("execution_time_ms", 0),
            "metadata": {
                "engine": self.engine_name,
                "task_type": task_type,
                "runtimes_used": runtimes_used,
                "version": runtime_result.get("version", "unknown"),
                **passive_intel,
            },
        }
