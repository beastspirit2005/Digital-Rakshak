"""Phase 10 Agent Evolution Framework package."""

from raic.evolution.datasets import (
    CANONICAL_EVALUATION_DATASETS,
    get_canonical_dataset_for_agent,
    list_canonical_datasets,
)
from raic.evolution.evaluator import (
    EvaluationOutcome,
    EvolutionEvaluator,
    EvolutionThresholds,
    SingleRunMetrics,
    default_deterministic_runner,
)
from raic.evolution.service import (
    AgentEvolutionService,
    EvolutionGovernanceError,
    EvolutionNotFoundError,
    agent_evolution_service,
)

__all__ = [
    "CANONICAL_EVALUATION_DATASETS",
    "get_canonical_dataset_for_agent",
    "list_canonical_datasets",
    "EvaluationOutcome",
    "EvolutionEvaluator",
    "EvolutionThresholds",
    "SingleRunMetrics",
    "default_deterministic_runner",
    "AgentEvolutionService",
    "EvolutionGovernanceError",
    "EvolutionNotFoundError",
    "agent_evolution_service",
]
