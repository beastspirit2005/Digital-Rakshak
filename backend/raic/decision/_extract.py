"""Shared helpers to normalize AgentResult and dict outputs inside RAIC Decision Core."""

from __future__ import annotations

from typing import Any, List, Optional


def extract_confidence(res: Any) -> Optional[float]:
    """Extracts a float confidence score from an AgentResult or dict."""
    if isinstance(res, dict):
        if "confidence" in res and res["confidence"] is not None:
            return float(res["confidence"])
        return None
    status = getattr(res, "status", None)
    if status == "FAILED":
        return None
    conf = getattr(res, "confidence", None)
    return float(conf) if conf is not None else None


def extract_findings(res: Any) -> List[str]:
    if isinstance(res, dict):
        if "findings" in res and isinstance(res["findings"], list):
            return [str(x) for x in res["findings"]]
        out: List[str] = []
        if "threat_class" in res:
            out.append(f"detected {res['threat_class']}")
        if "behaviour_flags" in res:
            out.append(f"flagged: {', '.join(res['behaviour_flags'])}")
        return out
    findings = getattr(res, "findings", None)
    return [str(x) for x in findings] if isinstance(findings, list) else []
