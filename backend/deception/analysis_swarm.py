"""
DR-DAE Deception Analysis Swarm (Part 5.2 D)
============================================
Analyses decoy interactions passively (without executing payloads) across:
  - Behaviour Analysis (credential stuffing, SQLi/XSS/LFI probing, enumeration)
  - Interaction Sequence correlation per attacker session
  - IOC Extraction (reusing ThreatIntelligenceEngine URL/IOC helpers)
  - Threat Classification & Campaign Overlap
  - Strictly Defensive Automated Response Plan (ZERO retaliation/offense)
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from deception.isolation import ALLOWED_DEFENSIVE_RESPONSES
from domain.models.deception import DeceptionInteraction
from rie.engines.threat_intelligence_engine import analyze_urls_and_iocs

_SQLI_RE = re.compile(r"(?:\bunion\b\s+\bselect\b|\bor\s+1\s*=\s*1\b|;\s*drop\s+table|\bpg_sleep\()", re.IGNORECASE)
_TRAVERSAL_RE = re.compile(r"(?:\.\./|\.\.\\|/etc/passwd|c:\\windows\\)", re.IGNORECASE)
_SCRIPT_RE = re.compile(r"(?:<script|javascript:|onerror\s*=)", re.IGNORECASE)


@dataclass
class DeceptionAnalysisResult:
    threat_category: str
    severity: str
    confidence_score: float
    behavior_tags: List[str] = field(default_factory=list)
    extracted_indicators: List[Dict[str, Any]] = field(default_factory=list)
    defensive_actions: List[str] = field(default_factory=list)
    summary: str = ""
    notify_guardian: bool = False


class DeceptionAnalysisSwarm:
    """
    Correlates interaction sequence, passive payload fingerprints, and Threat Intelligence IOCs
    to generate attributable DeceptionIncidents and validated ThreatIndicators.
    """

    def analyze(
        self,
        *,
        interaction: DeceptionInteraction,
        session_history: Sequence[DeceptionInteraction] = (),
        raw_payload_text: str = "",
        rate_exceeded: bool = False,
    ) -> DeceptionAnalysisResult:
        tags: List[str] = []
        indicators: List[Dict[str, Any]] = []
        actions: List[str] = ["CREATE_SECURITY_INCIDENT"]

        ep = (interaction.endpoint_path or "").lower()
        body_probe = f"{interaction.attempted_resource} {raw_payload_text or ''}"

        # 1. Behaviour & Exploit Signature Inspection (strictly passive regex)
        if interaction.canary_triggered:
            tags.append("CANARY_TOKEN_PRESENTATION")
        if "/auth" in ep or "login" in ep or "token" in ep:
            tags.append("DECOY_AUTH_PROBE")
        if "/export" in ep or "cases" in ep:
            tags.append("SYNTHETIC_DATA_ENUMERATION")
        if _SQLI_RE.search(body_probe):
            tags.append("SQLI_PROBE")
        if _TRAVERSAL_RE.search(body_probe):
            tags.append("PATH_TRAVERSAL_PROBE")
        if _SCRIPT_RE.search(body_probe):
            tags.append("XSS_INJECTION_PROBE")

        seq_len = max(int(interaction.sequence_number or 1), len(session_history) + 1)
        if seq_len >= 3:
            tags.append("MULTI_STEP_ENUMERATION_SEQUENCE")
        if rate_exceeded:
            tags.append("BURST_RATE_EXCEEDED")

        # 2. Reuse Threat Intelligence IOC extractor cleanly
        if raw_payload_text:
            passive = analyze_urls_and_iocs(raw_payload_text)
            ioc = passive.get("ioc_summary") or {}
            for dom in ioc.get("domains", []):
                indicators.append({"type": "DOMAIN", "value": dom, "confidence": 0.85})
            for ip in ioc.get("ips", []):
                indicators.append({"type": "IP_ADDRESS", "value": ip, "confidence": 0.85})
            for upi in ioc.get("upi_ids", []):
                indicators.append({"type": "UPI_ID", "value": upi, "confidence": 0.80})

        if interaction.network_indicator:
            indicators.append({"type": "IP_ADDRESS", "value": interaction.network_indicator, "confidence": 0.88})
        if interaction.payload_sha256:
            indicators.append({"type": "PAYLOAD_SHA256", "value": interaction.payload_sha256, "confidence": 0.90})

        # 3. Threat Category & Severity Classification
        if interaction.canary_triggered:
            category = "CANARY_TOKEN_MISUSE"
            severity = "CRITICAL"
            confidence = 0.96
            actions.extend(["REVOKE_CANARY_SESSION", "BLOCK_SOURCE_INDICATOR", "NOTIFY_ADMIN_AND_GUARDIAN"])
            notify_guardian = True
        elif "SQLI_PROBE" in tags or "PATH_TRAVERSAL_PROBE" in tags or "XSS_INJECTION_PROBE" in tags:
            category = "EXPLOIT_PROBE"
            severity = "HIGH"
            confidence = 0.91
            actions.extend(["RATE_LIMIT_SESSION", "BLOCK_SOURCE_INDICATOR", "NOTIFY_ADMIN_AND_GUARDIAN"])
            notify_guardian = True
        elif "DECOY_AUTH_PROBE" in tags and (seq_len >= 2 or rate_exceeded):
            category = "CREDENTIAL_STUFFING"
            severity = "HIGH"
            confidence = 0.88
            actions.extend(["RATE_LIMIT_SESSION", "NOTIFY_ADMIN_AND_GUARDIAN"])
            notify_guardian = True
        elif "SYNTHETIC_DATA_ENUMERATION" in tags:
            category = "DATA_EXFILTRATION_PROBE"
            severity = "MEDIUM" if seq_len < 3 else "HIGH"
            confidence = 0.84
            actions.append("RATE_LIMIT_SESSION")
            notify_guardian = severity == "HIGH"
        else:
            category = "RECONNAISSANCE"
            severity = "MEDIUM" if seq_len >= 2 else "LOW"
            confidence = 0.72
            if rate_exceeded:
                actions.append("RATE_LIMIT_SESSION")
            notify_guardian = False

        # Defensive policy filter — never emit non-allowlisted / offensive responses
        safe_actions = [a for a in dict.fromkeys(actions) if a in ALLOWED_DEFENSIVE_RESPONSES]

        summary = (
            f"DR-DAE detected {category} (severity={severity}, seq={seq_len}) "
            f"at decoy '{interaction.endpoint_path}'. Observed tactics: {', '.join(tags) or 'NONE'}. "
            f"Extracted {len(indicators)} defensive threat indicator(s)."
        )

        return DeceptionAnalysisResult(
            threat_category=category,
            severity=severity,
            confidence_score=confidence,
            behavior_tags=tags,
            extracted_indicators=indicators,
            defensive_actions=safe_actions,
            summary=summary,
            notify_guardian=notify_guardian,
        )
