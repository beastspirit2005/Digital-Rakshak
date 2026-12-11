from shared.contracts.agent import IAgent
from shared.contracts.capability import ICapability
from shared.contexts.investigation import AgentContext
from shared.results.agent_result import AgentResult

class BehaviourAgent(IAgent):
    def __init__(self, capability: ICapability):
        self._capability = capability

    async def execute(self, context: AgentContext) -> AgentResult:
        evidence = context.evidence_target
        text = evidence.raw_data

        if not text:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=["No raw_data provided in EvidenceContext for BehaviourAgent"]
            )

        meta = dict(getattr(evidence, "metadata", None) or {})
        task_type = str(meta.get("task_type") or "fraud_behaviour_analysis")

        try:
            cap_result = await self._capability.invoke({
                "text": text,
                "task_type": task_type,
            })
            mapped = list(cap_result.get("behaviors") or [])
            res_meta = dict(cap_result.get("metadata") or {})
            findings = [f"Detected {len(cap_result.get('raw_behaviors', []))} behavioural/social-engineering indicator(s)."]
            if mapped:
                findings.append("MITRE/Fraud tactics: " + "; ".join(mapped[:4]))

            return AgentResult(
                status="SUCCESS",
                confidence=cap_result.get("confidence", 0.0),
                execution_time_ms=cap_result.get("execution_time_ms", 0),
                findings=findings,
                evidence_links=mapped,
                metadata=res_meta,
            )
        except Exception as e:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=[f"BehaviourCapability execution failed: {str(e)}"]
            )
