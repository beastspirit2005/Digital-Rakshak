from typing import Dict, Any, List
from shared.contexts.execution_state import ExecutionState
from raic.decision._extract import extract_confidence

class EvidenceFusion:
    """
    Merges evidence streams and AI results into a fused feature set.
    """
    def fuse(self, state: ExecutionState) -> Dict[str, Any]:
        # Merge individual AI results into a single view
        fused_features = {}
        for agent, result in state.ai_results.items():
            conf = extract_confidence(result)
            if conf is not None:
                fused_features[f"{agent}_confidence"] = conf
        return fused_features
