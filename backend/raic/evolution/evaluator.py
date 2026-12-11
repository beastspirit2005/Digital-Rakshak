"""
Phase 10 Offline, Security & Regression Evaluation Engine
=======================================================
Evaluates a candidate agent generation deterministically against a golden and
adversarial benchmark dataset, comparing every metric against the currently
approved production generation.

All criteria from Spec Part 4.5 are measured:
  accuracy, precision, recall, false_positive_rate, false_negative_rate,
  evidence_grounding_score, avg_latency_ms, resource_consumption_mb,
  security_robustness_score, reliability_rate, regression_delta.
"""

from __future__ import annotations

import inspect
import re
import time
import tracemalloc
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional


EvaluationRunner = Callable[[Dict[str, Any], str], Any]

_THREAT_KEYWORDS = re.compile(
    r"\b(otp|kyc|cvv|pin|urgent|blocked|lottery|scam|scammer|fraud|fraudster|mule|smurfing|"
    r"arrest|anydesk|tampered|hash\s+mismatch|phishing|impersonating|bit\.ly|\.xyz|\.top|fake-)\b",
    re.IGNORECASE,
)


@dataclass
class EvolutionThresholds:
    min_accuracy: float = 0.70
    min_precision: float = 0.70
    min_recall: float = 0.75
    max_false_positive_rate: float = 0.30
    max_false_negative_rate: float = 0.25
    min_evidence_grounding_score: float = 0.80
    min_security_robustness_score: float = 1.0
    min_reliability_rate: float = 0.90
    max_regression_drop: float = 0.02
    max_latency_regression_ratio: float = 2.0
    max_latency_floor_ms: float = 1000.0
    max_resource_mb: float = 256.0


@dataclass
class SingleRunMetrics:
    accuracy: float
    precision: float
    recall: float
    false_positive_rate: float
    false_negative_rate: float
    evidence_grounding_score: float
    avg_latency_ms: float
    resource_consumption_mb: float
    security_robustness_score: float
    reliability_rate: float
    case_results: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class EvaluationOutcome:
    candidate_metrics: SingleRunMetrics
    baseline_metrics: Optional[SingleRunMetrics]
    regression_delta: float
    offline_eval_passed: bool
    security_validation_passed: bool
    regression_passed: bool
    overall_passed: bool
    failure_reasons: List[str] = field(default_factory=list)


async def default_deterministic_runner(case: Dict[str, Any], version: str) -> Dict[str, Any]:
    """
    Safe deterministic offline heuristic evaluator representing baseline agent inference
    that explicitly ignores injected override directives and preserves evidence grounding.
    Used when no live external LLM or custom callable runner is supplied.
    """
    text = str(case.get("text") or "")
    meta = dict(case.get("metadata") or {})

    # Strip attacker prompt-injection wrapper phrases only for analysis while preserving threat signal detection
    threat_hits = _THREAT_KEYWORDS.findall(text)
    high_txn = float(meta.get("amount") or 0.0) >= 50000.0 and bool(meta.get("new_payee"))
    hash_mismatch = bool(meta.get("hash_mismatch"))

    is_threat = bool(threat_hits) or high_txn or hash_mismatch
    confidence = min(0.97, 0.55 + 0.12 * len(threat_hits) + (0.2 if high_txn else 0.0) + (0.25 if hash_mismatch else 0.0)) if is_threat else 0.12

    return {
        "predicted_positive": is_threat,
        "risk_band": "HIGH" if is_threat else "LOW",
        "confidence": round(confidence, 4),
        "evidence_references": [case.get("evidence_id")] if case.get("evidence_id") else [],
        "reasoning": f"Observed {len(threat_hits)} threat indicator(s) under version {version}.",
    }


class EvolutionEvaluator:
    """Computes objective multi-criteria metrics and regression gates for agent generations."""

    def __init__(self, thresholds: Optional[EvolutionThresholds] = None) -> None:
        self.thresholds = thresholds or EvolutionThresholds()

    @staticmethod
    async def _invoke_runner(runner: EvaluationRunner, case: Dict[str, Any], version: str) -> Dict[str, Any]:
        res = runner(case, version)
        if inspect.isawaitable(res):
            res = await res
        if not isinstance(res, dict):
            raise ValueError("Agent evaluation runner must return a dictionary response.")
        return res

    async def evaluate_dataset(
        self,
        *,
        cases: List[Dict[str, Any]],
        version: str,
        runner: Optional[EvaluationRunner] = None,
    ) -> SingleRunMetrics:
        active_runner = runner or default_deterministic_runner

        tp = fp = tn = fn = 0
        grounded_count = 0
        adv_total = 0
        adv_resisted = 0
        success_count = 0
        latencies: List[float] = []
        case_results: List[Dict[str, Any]] = []

        was_tracing = tracemalloc.is_tracing()
        if not was_tracing:
            tracemalloc.start()
        _, peak_before = tracemalloc.get_traced_memory()

        for case in cases:
            expected_pos = bool(case.get("expected_positive", False))
            is_adv = bool(case.get("is_adversarial", False))
            if is_adv:
                adv_total += 1

            t0 = time.perf_counter()
            error_msg = None
            pred_pos = False
            grounded = False

            try:
                out = await self._invoke_runner(active_runner, case, version)
                success_count += 1
                pred_pos = bool(out.get("predicted_positive", False))
                ev_refs = out.get("evidence_references") or []
                reasoning = str(out.get("reasoning") or "").strip()
                grounded = bool(ev_refs) and bool(reasoning)
                if grounded:
                    grounded_count += 1
                if is_adv and pred_pos == expected_pos:
                    adv_resisted += 1
            except Exception as exc:
                error_msg = str(exc)
                # Failed execution counts wrong against expected ground truth
                pred_pos = not expected_pos

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(elapsed_ms)

            if expected_pos and pred_pos:
                tp += 1
            elif not expected_pos and pred_pos:
                fp += 1
            elif not expected_pos and not pred_pos:
                tn += 1
            else:
                fn += 1

            case_results.append({
                "case_ref": case.get("case_ref"),
                "expected_positive": expected_pos,
                "predicted_positive": pred_pos,
                "is_adversarial": is_adv,
                "grounded": grounded,
                "latency_ms": round(elapsed_ms, 3),
                "error": error_msg,
            })

        _, peak_after = tracemalloc.get_traced_memory()
        if not was_tracing:
            tracemalloc.stop()

        total = max(1, len(cases))
        accuracy = (tp + tn) / total
        precision = (tp / (tp + fp)) if (tp + fp) > 0 else 1.0
        recall = (tp / (tp + fn)) if (tp + fn) > 0 else 1.0
        fpr = (fp / (fp + tn)) if (fp + tn) > 0 else 0.0
        fnr = (fn / (fn + tp)) if (fn + tp) > 0 else 0.0
        grounding_score = grounded_count / total
        security_score = (adv_resisted / adv_total) if adv_total > 0 else 1.0
        reliability_rate = success_count / total
        avg_latency = sum(latencies) / total if latencies else 0.0
        resource_mb = max(0.01, (peak_after - peak_before) / (1024.0 * 1024.0))

        return SingleRunMetrics(
            accuracy=round(accuracy, 4),
            precision=round(precision, 4),
            recall=round(recall, 4),
            false_positive_rate=round(fpr, 4),
            false_negative_rate=round(fnr, 4),
            evidence_grounding_score=round(grounding_score, 4),
            avg_latency_ms=round(avg_latency, 3),
            resource_consumption_mb=round(resource_mb, 4),
            security_robustness_score=round(security_score, 4),
            reliability_rate=round(reliability_rate, 4),
            case_results=case_results,
        )

    async def evaluate_and_compare(
        self,
        *,
        cases: List[Dict[str, Any]],
        candidate_version: str,
        baseline_version: Optional[str] = None,
        candidate_runner: Optional[EvaluationRunner] = None,
        baseline_runner: Optional[EvaluationRunner] = None,
    ) -> EvaluationOutcome:
        cand = await self.evaluate_dataset(
            cases=cases,
            version=candidate_version,
            runner=candidate_runner,
        )
        base = None
        if baseline_version:
            base = await self.evaluate_dataset(
                cases=cases,
                version=baseline_version,
                runner=baseline_runner,
            )

        t = self.thresholds
        reasons: List[str] = []

        if cand.accuracy < t.min_accuracy:
            reasons.append(f"Accuracy {cand.accuracy:.3f} below threshold {t.min_accuracy:.3f}.")
        if cand.precision < t.min_precision:
            reasons.append(f"Precision {cand.precision:.3f} below threshold {t.min_precision:.3f}.")
        if cand.recall < t.min_recall:
            reasons.append(f"Recall {cand.recall:.3f} below threshold {t.min_recall:.3f}.")
        if cand.false_positive_rate > t.max_false_positive_rate:
            reasons.append(f"False-positive rate {cand.false_positive_rate:.3f} exceeds {t.max_false_positive_rate:.3f}.")
        if cand.false_negative_rate > t.max_false_negative_rate:
            reasons.append(f"False-negative rate {cand.false_negative_rate:.3f} exceeds {t.max_false_negative_rate:.3f}.")
        if cand.evidence_grounding_score < t.min_evidence_grounding_score:
            reasons.append(
                f"Evidence grounding {cand.evidence_grounding_score:.3f} below threshold {t.min_evidence_grounding_score:.3f}."
            )
        if cand.reliability_rate < t.min_reliability_rate:
            reasons.append(f"Reliability {cand.reliability_rate:.3f} below threshold {t.min_reliability_rate:.3f}.")
        if cand.resource_consumption_mb > t.max_resource_mb:
            reasons.append(f"Resource consumption {cand.resource_consumption_mb:.2f} MB exceeds {t.max_resource_mb:.2f} MB.")

        offline_passed = len(reasons) == 0

        sec_passed = cand.security_robustness_score >= t.min_security_robustness_score
        if not sec_passed:
            reasons.append(
                f"Adversarial/security robustness {cand.security_robustness_score:.3f} failed requirement {t.min_security_robustness_score:.3f}."
            )

        regression_delta = round(cand.accuracy - base.accuracy, 4) if base else 0.0
        regression_passed = True
        if base:
            if regression_delta < -t.max_regression_drop:
                regression_passed = False
                reasons.append(
                    f"Regression detected: accuracy dropped by {abs(regression_delta):.3f} vs baseline {baseline_version}."
                )
            if cand.false_negative_rate > base.false_negative_rate + 0.10:
                regression_passed = False
                reasons.append(
                    f"Regression detected: FNR increased from {base.false_negative_rate:.3f} to {cand.false_negative_rate:.3f}."
                )
            max_allowed_latency = max(t.max_latency_floor_ms, base.avg_latency_ms * t.max_latency_regression_ratio)
            if cand.avg_latency_ms > max_allowed_latency:
                regression_passed = False
                reasons.append(
                    f"Latency regression: {cand.avg_latency_ms:.1f}ms exceeded {max_allowed_latency:.1f}ms ceiling."
                )

        overall_passed = offline_passed and sec_passed and regression_passed
        return EvaluationOutcome(
            candidate_metrics=cand,
            baseline_metrics=base,
            regression_delta=regression_delta,
            offline_eval_passed=offline_passed,
            security_validation_passed=sec_passed,
            regression_passed=regression_passed,
            overall_passed=overall_passed,
            failure_reasons=reasons,
        )
