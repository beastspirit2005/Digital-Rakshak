from typing import Any, Dict
from shared.contracts.engine import IEngine
from rie.runtime_registry import RuntimeRegistry

class KnowledgeIntelligenceEngine(IEngine):
    def __init__(self, registry: RuntimeRegistry):
        self._registry = registry

    @property
    def engine_name(self) -> str:
        return "KnowledgeIntelligenceEngine"

    async def analyze(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        query = payload.get("query") or payload.get("text")
        if not query:
            raise ValueError(f"{self.engine_name} requires 'query' or 'text' in payload.")

        runtimes_used = []
        runtime_result: Dict[str, Any] = {"execution_time_ms": 0}
        try:
            runtime = self._registry.get_runtime("embedding_runtime")
            runtime_result = await runtime.infer({"text": query})
            runtimes_used.append("embedding_runtime")
        except Exception:
            runtime_result = {"embeddings": [], "execution_time_ms": 0}

        insights = []
        laws = []
        patterns = []
        db_session = payload.get("db_session")
        if db_session is not None:
            from infrastructure.db.knowledge import KnowledgeBase

            kb = KnowledgeBase()
            laws = await kb.search_relevant_laws(db_session, query, top_k=2)
            patterns = await kb.search_fraud_patterns(db_session, query, top_k=2)
            for law in laws:
                insights.append(f"Legal/Regulatory: {law.get('title')} ({law.get('source')})")
            for pat in patterns:
                insights.append(f"Matched Pattern: {pat.get('pattern')}")

        confidence = 0.85 if insights else (0.55 if runtimes_used else 0.25)
        return {
            "insights": insights,
            "laws": laws,
            "patterns": patterns,
            "embedding_dim": len(runtime_result.get("embeddings") or []),
            "confidence": confidence,
            "execution_time_ms": runtime_result.get("execution_time_ms", 0),
            "metadata": {
                "engine": self.engine_name,
                "runtimes_used": runtimes_used,
                "kb_queried": db_session is not None,
            },
        }
