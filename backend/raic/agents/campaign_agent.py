from shared.contracts.agent import IAgent
from shared.contracts.capability import ICapability
from shared.contexts.investigation import AgentContext
from shared.results.agent_result import AgentResult

class CampaignAgent(IAgent):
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
                errors=["No raw_data provided in EvidenceContext for CampaignAgent"]
            )

        meta = dict(getattr(evidence, "metadata", None) or {})
        task_type = str(meta.get("task_type") or "campaign_correlation")

        try:
            cap_result = await self._capability.invoke({
                "text": text,
                "task_type": task_type,
                "case_id": context.investigation_id,
                "candidate_incidents": meta.get("candidate_incidents") or [],
            })

            entities = cap_result.get("entities") or {}
            flat_links = []
            if isinstance(entities, dict):
                for ent_type, vals in entities.items():
                    if isinstance(vals, list):
                        for v in vals:
                            flat_links.append(f"{ent_type}:{v}")
            elif isinstance(entities, list):
                flat_links = [str(x) for x in entities]

            sim_leads = cap_result.get("similarity_leads") or []
            res_meta = dict(cap_result.get("metadata") or {})
            res_meta["entities"] = entities
            res_meta["ioc_signal_count"] = cap_result.get("ioc_signal_count", len(flat_links))

            findings = [
                "Generated 384-dimensional vector embedding (analytical lead only)",
                f"Evaluated {len(flat_links)} entity link(s) across campaign indicators.",
            ]
            if sim_leads:
                findings.append(
                    f"Identified {len(sim_leads)} semantically similar incident lead(s) (top similarity={sim_leads[0]['similarity']:.2f}; requires human corroboration)."
                )

            return AgentResult(
                status="SUCCESS",
                confidence=cap_result.get("confidence", 0.0),
                execution_time_ms=cap_result.get("execution_time_ms", 0),
                findings=findings,
                evidence_links=flat_links,
                metadata=res_meta,
            )
        except Exception as e:
            return AgentResult(
                status="FAILED",
                confidence=0.0,
                execution_time_ms=0,
                errors=[f"CampaignCapability execution failed: {str(e)}"]
            )
