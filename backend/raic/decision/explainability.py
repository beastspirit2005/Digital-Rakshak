from typing import Dict, Any, List
from shared.contexts.execution_state import ExecutionState
from raic.decision._extract import extract_findings

class ExplainabilityEngine:
    """
    Builds human-readable and auditable decision reasons.
    """
    def generate_explanation(self, state: ExecutionState, decision_data: Dict[str, Any]) -> str:
        decision = decision_data.get("decision", "UNKNOWN")
        confidence = decision_data.get("confidence_threshold", 0.0)
        
        explanation = (
            f"Decision: {decision} reached with {confidence*100:.1f}% confidence. "
        )
        
        reasons = []
        for agent, res in state.ai_results.items():
            for finding in extract_findings(res):
                reasons.append(f"{agent} {finding}")
                
        if reasons:
            explanation += "Factors: " + "; ".join(reasons)
            
        return explanation
