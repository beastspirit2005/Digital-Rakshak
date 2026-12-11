from typing import Any, Dict, List
from shared.contracts.capability import ICapability
from shared.contracts.runtime import IEmbeddingRuntime, INERRuntime
import asyncio
import math
import re


_IOC_SIGNAL_RE = re.compile(
    r"(https?://\S+|\b[a-zA-Z0-9.\-_]{2,64}@[a-zA-Z]{2,24}\b|(?:\+91[\-\s]?)?[6-9]\d{9}|\b(?:UTR|RRN)[:\s#-]*[A-Za-z0-9]{8,24}\b)",
    re.IGNORECASE,
)


def _cosine_sim(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return round(max(0.0, min(1.0, dot / (na * nb))), 4) if na > 0.0 and nb > 0.0 else 0.0


class CampaignCapability(ICapability):
    def __init__(self, embedding_runtime: IEmbeddingRuntime, ner_runtime: INERRuntime):
        self._embedding_runtime = embedding_runtime
        self._ner_runtime = ner_runtime

    async def invoke(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        text = payload.get("text")
        if not text:
            raise ValueError("CampaignCapability requires 'text' in payload.")

        task_type = str(payload.get("task_type") or "campaign_correlation")
        case_id = str(payload.get("case_id") or "")
        candidates = payload.get("candidate_incidents") or []

        # Run runtimes concurrently
        emb_task = self._embedding_runtime.infer({"text": text})
        ner_task = self._ner_runtime.infer({"text": text})

        emb_result, ner_result = await asyncio.gather(emb_task, ner_task)

        entities = ner_result.get("entities") or {}
        entity_count = sum(len(v) if isinstance(v, list) else 1 for v in entities.values()) if isinstance(entities, dict) else len(entities)
        ioc_matches = _IOC_SIGNAL_RE.findall(text)
        query_emb = list(emb_result.get("embeddings") or [])
        has_embedding = bool(query_emb)

        # Evaluate cross-case similarity leads against candidate incidents (never matching self!)
        similarity_leads: List[Dict[str, Any]] = []
        for cand in candidates:
            cand_id = str(cand.get("case_id") or cand.get("id") or "")
            if case_id and cand_id == case_id:
                continue
            cand_text = str(cand.get("narrative") or cand.get("scam_text") or "")
            sim = 0.0
            if cand.get("embedding") and has_embedding:
                sim = _cosine_sim(query_emb, list(cand["embedding"]))
            elif cand_text and has_embedding:
                c_emb = await self._embedding_runtime.infer({"text": cand_text})
                sim = _cosine_sim(query_emb, list(c_emb.get("embeddings") or []))
            if sim >= 0.70:
                similarity_leads.append({
                    "case_id": cand_id,
                    "similarity": sim,
                    "lead_type": "ANALYTICAL_LEAD_ONLY",
                })

        similarity_leads.sort(key=lambda item: item["similarity"], reverse=True)

        # Deterministic signal-density + similarity confidence rather than hardcoded mock values
        signal_strength = entity_count + len(ioc_matches)
        if similarity_leads:
            confidence = round(min(0.88, max(0.70, similarity_leads[0]["similarity"])), 4)
        elif signal_strength >= 3 and has_embedding:
            confidence = 0.85
        elif signal_strength >= 1 and has_embedding:
            confidence = 0.68
        elif has_embedding:
            confidence = 0.48
        else:
            confidence = 0.25

        return {
            "embeddings": query_emb,
            "entities": entities,
            "ioc_signal_count": len(ioc_matches),
            "similarity_leads": similarity_leads,
            "confidence": confidence,
            "execution_time_ms": emb_result["execution_time_ms"] + ner_result["execution_time_ms"],
            "metadata": {
                "task_type": task_type,
                "embedding_engine": emb_result["engine"],
                "ner_engine": ner_result["engine"],
                "entity_count": entity_count,
                "ioc_signal_count": len(ioc_matches),
                "similarity_leads": similarity_leads,
                "lead_type": "ANALYTICAL_LEAD_ONLY",
                "requires_corroboration": True,
                "attribution_safeguard": "Semantic/campaign matches are investigative leads, not standalone proof of common threat actor.",
            },
        }
