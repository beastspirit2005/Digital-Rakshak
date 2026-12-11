"""DR-DAE (Digital Rakshak Deception & Adversary Engagement Engine) Package."""

from deception.analysis_swarm import DeceptionAnalysisResult, DeceptionAnalysisSwarm
from deception.collector import InteractionCollector
from deception.isolation import (
    ALLOWED_DEFENSIVE_RESPONSES,
    CANARY_TOKEN_PREFIX,
    DeceptionIsolationViolation,
    SYNTHETIC_CASE_PREFIX,
    assert_isolated_boundary_policy,
    build_synthetic_canary_document,
    build_synthetic_case_records,
    generate_canary_token,
    passive_fingerprint_payload,
)
from deception.service import DeceptionService

__all__ = [
    "DeceptionService",
    "InteractionCollector",
    "DeceptionAnalysisSwarm",
    "DeceptionAnalysisResult",
    "DeceptionIsolationViolation",
    "ALLOWED_DEFENSIVE_RESPONSES",
    "CANARY_TOKEN_PREFIX",
    "SYNTHETIC_CASE_PREFIX",
    "assert_isolated_boundary_policy",
    "build_synthetic_case_records",
    "build_synthetic_canary_document",
    "generate_canary_token",
    "passive_fingerprint_payload",
]
