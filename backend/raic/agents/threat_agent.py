from shared.contracts.agent import IAgent
from shared.contracts.capability import ICapability
from shared.contexts.investigation import AgentContext
from shared.results.agent_result import AgentResult

class ThreatAgent(IAgent):
    """
    Canonical Threat Intelligence Agent for SWARM_02_PHISHING & SWARM_05_THREAT_INTEL.
    Supports `threat_classification`, `phishing_url_analysis`, and `ioc_matching`.
    """
    def __init__(self, capability: ICapability):
        self._capability = capability

    async def execute(self, context: AgentContext) -> AgentResult:
        evidence = context.evidence_target
        text = evidence.raw_data if evidence else None

        if not text:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=["No raw_data provided in EvidenceContext for ThreatAgent"]
            )

        meta = dict(getattr(evidence, "metadata", None) or {})
        task_type = str(meta.get("task_type") or "threat_classification")

        try:
            cap_result = await self._capability.invoke({
                "text": text,
                "task_type": task_type,
            })

            findings = [f"Detected Threat Class: {cap_result['threat_class']}"]
            res_meta = dict(cap_result.get("metadata") or {})
            url_intel = res_meta.get("url_analysis") or {}
            ioc_intel = res_meta.get("ioc_summary") or {}

            if url_intel.get("flagged_urls"):
                findings.append(
                    f"Flagged suspicious URLs ({len(url_intel['flagged_urls'])}): "
                    + "; ".join(f"{u['url']} [{','.join(u['flags'])}]" for u in url_intel["flagged_urls"][:3])
                )
            if ioc_intel.get("total_iocs", 0) > 0:
                findings.append(
                    f"Extracted IOCs: domains={len(ioc_intel.get('domains', []))}, "
                    f"ips={len(ioc_intel.get('ips', []))}, "
                    f"upis={len(ioc_intel.get('upi_ids', []))}, "
                    f"phones={len(ioc_intel.get('phones', []))}"
                )

            return AgentResult(
                status="SUCCESS",
                confidence=cap_result.get("confidence", 0.0),
                execution_time_ms=cap_result.get("execution_time_ms", 0),
                findings=findings,
                evidence_links=[evidence.evidence_id],
                metadata=res_meta,
            )
        except Exception as e:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=[f"ThreatCapability execution failed: {str(e)}"]
            )
