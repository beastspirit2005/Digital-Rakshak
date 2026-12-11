import re
from typing import Any, Dict, List
from shared.contracts.capability import ICapability
from shared.contracts.runtime import IBehaviourRuntime

_SE_PATTERN_RULES = (
    ("Impersonation", re.compile(r"\b(?:sbi|hdfc|icici|rbi|trai|cbi|customs|fedex|police|bank officer|kyc team|income tax)\b", re.IGNORECASE)),
    ("Urgency", re.compile(r"\b(?:urgent|immediately|blocked|suspended|within\s+\d+\s*(?:hour|hr|min)|last warning|expire)\b", re.IGNORECASE)),
    ("Fear", re.compile(r"\b(?:arrest|warrant|narcotics|drugs|legal action|seize|freeze account|court notice)\b", re.IGNORECASE)),
    ("OTP Harvesting", re.compile(r"\b(?:otp|pin|cvv|mpin|share code|verify code|collect request)\b", re.IGNORECASE)),
    ("Remote Access", re.compile(r"\b(?:anydesk|teamviewer|quicksupport|rustdesk|\.apk|screen\s*share)\b", re.IGNORECASE)),
)
_NETWORK_BEHAVIOUR_RULES = (
    ("MULE_LAYERING", re.compile(r"\b(?:layered|split transfer|multiple accounts|mule|benami|shell account|rotate funds)\b", re.IGNORECASE)),
    ("MULE_RECRUITMENT", re.compile(r"\b(?:commission|rent account|telegram channel|usdt|agent fee|passbook)\b", re.IGNORECASE)),
)


class BehaviourCapability(ICapability):
    def __init__(self, runtime: IBehaviourRuntime):
        self._runtime = runtime

    async def invoke(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        text = payload.get("text")
        if not text:
            raise ValueError("BehaviourCapability requires 'text' in payload.")

        task_type = str(payload.get("task_type") or "fraud_behaviour_analysis")
        runtime_result = await self._runtime.infer({"text": text})
        detected_behaviors: List[str] = list(runtime_result.get("behaviors") or [])

        for label, pat in _SE_PATTERN_RULES:
            if label not in detected_behaviors and pat.search(str(text)):
                detected_behaviors.append(label)

        network_tactics: List[str] = []
        for net_label, pat in _NETWORK_BEHAVIOUR_RULES:
            if pat.search(str(text)):
                network_tactics.append(net_label)
                if net_label not in detected_behaviors:
                    detected_behaviors.append(net_label)

        mitre_mapping = {
            "Impersonation": "T1566: Phishing (Impersonation)",
            "Urgency": "T1484: Domain Policy (Urgency/Pressure)",
            "Fear": "T1659: Content Injection (Fear/Intimidation)",
            "OTP Harvesting": "T1111: 2FA Interception",
            "Remote Access": "T1219: Remote Access Software",
            "MULE_LAYERING": "AML-T101: Rapid Multi-Account Fund Layering",
            "MULE_RECRUITMENT": "AML-T102: Mule Account Recruitment Cues",
        }
        mapped_behaviors = [mitre_mapping.get(b, b) for b in detected_behaviors]
        confidence = min(0.92, 0.50 + 0.12 * len(mapped_behaviors)) if mapped_behaviors else 0.35

        return {
            "behaviors": mapped_behaviors,
            "raw_behaviors": detected_behaviors,
            "network_tactics": network_tactics,
            "confidence": round(confidence, 4),
            "execution_time_ms": runtime_result["execution_time_ms"],
            "metadata": {
                "engine": runtime_result["engine"],
                "version": runtime_result["version"],
                "task_type": task_type,
                "network_tactics": network_tactics,
            },
        }
