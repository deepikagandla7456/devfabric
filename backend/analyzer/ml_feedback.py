"""Online machine learning feedback loop for DevFabric analysis suggestions.

Implements a pure-Python, L2-regularized online logistic regression model
trained via stochastic gradient descent (SGD) on user acceptance/rejection
feedback. Predictions start with sensible severity priors, update immediately
on every feedback event, and periodically retrain on the rolling feedback
buffer while tracking accuracy, precision, recall, and Brier calibration score.
"""

from __future__ import annotations

import math
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Optional, Sequence

from backend.analyzer.registry import Finding
from backend.analyzer.rules import default_registry

FeedbackLabel = Literal["accepted", "rejected"]
PriorityTier = Literal["prioritize", "show", "low_priority"]

_KEYWORD_HINTS: tuple[str, ...] = (
    "security",
    "eval",
    "exec",
    "exception",
    "except",
    "type",
    "docstring",
    "print",
    "console",
    "mutable",
    "none",
    "null",
    "async",
    "sql",
)

_DEFAULT_WEIGHTS: dict[str, float] = {
    "bias": 0.1,
    "sev:error": 1.1,
    "sev:warning": 0.35,
    "sev:info": -0.35,
    "has_suggestion": 0.25,
    "has_line": 0.15,
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-min(x, 60.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(x, -60.0))
    return z / (1.0 + z)


def extract_finding_features(
    finding: Finding,
    language: str = "python",
) -> dict[str, float]:
    """Convert an analyzer ``Finding`` into a sparse numeric feature dict."""
    norm_lang = language.strip().lower() or "python"
    prefix = finding.rule_id.split(".", 1)[0] if "." in finding.rule_id else finding.rule_id
    text_lower = f"{finding.rule_id} {finding.message}".lower()

    features: dict[str, float] = {
        "bias": 1.0,
        f"sev:{finding.severity}": 1.0,
        f"lang:{norm_lang}": 1.0,
        f"rule:{finding.rule_id}": 1.0,
        f"prefix:{prefix}": 1.0,
    }
    if finding.suggestion and finding.suggestion.strip():
        features["has_suggestion"] = 1.0
    if finding.line is not None:
        features["has_line"] = 1.0
    for kw in _KEYWORD_HINTS:
        if kw in text_lower:
            features[f"kw:{kw}"] = 1.0
    return features


@dataclass(frozen=True)
class FeedbackExample:
    """Single labeled observation stored in the feedback buffer."""

    features: dict[str, float]
    label: int  # 1 = accepted, 0 = rejected
    rule_id: str
    language: str
    timestamp: str = field(default_factory=_utc_now_iso)


@dataclass(frozen=True)
class TrainingRun:
    """Summary of a full buffer retraining pass."""

    model_version: int
    examples_used: int
    epochs: int
    accuracy: float
    brier_score: float
    timestamp: str = field(default_factory=_utc_now_iso)


@dataclass(frozen=True)
class ScoredFinding:
    """Finding enriched with ML-predicted acceptance probability."""

    rule_id: str
    severity: str
    message: str
    line: Optional[int]
    suggestion: str
    acceptance_probability: float
    priority: PriorityTier
    model_version: int


@dataclass(frozen=True)
class ModelMetrics:
    """Live evaluation metrics and model metadata."""

    model_version: int
    total_examples: int
    accepted_count: int
    rejected_count: int
    accuracy: float
    precision: float
    recall: float
    brier_score: float
    retrain_interval: int
    training_runs: tuple[TrainingRun, ...]
    top_positive_weights: tuple[tuple[str, float], ...]
    top_negative_weights: tuple[tuple[str, float], ...]


class OnlineLogisticModel:
    """Pure-Python L2-regularized online logistic regression model."""

    def __init__(
        self,
        *,
        learning_rate: float = 0.25,
        l2_reg: float = 0.01,
        initial_weights: Optional[dict[str, float]] = None,
    ) -> None:
        self.learning_rate = learning_rate
        self.l2_reg = l2_reg
        self.weights: dict[str, float] = dict(initial_weights or _DEFAULT_WEIGHTS)

    def predict_proba(self, features: dict[str, float]) -> float:
        dot = sum(self.weights.get(k, 0.0) * v for k, v in features.items())
        return _sigmoid(dot)

    def partial_fit(self, features: dict[str, float], label: int) -> float:
        """Apply one SGD update step and return the pre-update probability."""
        prob = self.predict_proba(features)
        error = prob - float(label)
        lr = self.learning_rate
        reg = self.l2_reg

        for key, value in features.items():
            w = self.weights.get(key, 0.0)
            grad = error * value + (0.0 if key == "bias" else reg * w)
            self.weights[key] = max(-8.0, min(8.0, w - lr * grad))
        return prob

    def evaluate(self, examples: Sequence[FeedbackExample]) -> tuple[float, float, float, float]:
        """Return ``(accuracy, precision, recall, brier_score)`` on ``examples``."""
        if not examples:
            return 0.0, 0.0, 0.0, 0.0

        tp = fp = tn = fn = 0
        sq_err = 0.0
        for ex in examples:
            prob = self.predict_proba(ex.features)
            pred = 1 if prob >= 0.5 else 0
            sq_err += (prob - ex.label) ** 2
            if pred == 1 and ex.label == 1:
                tp += 1
            elif pred == 1 and ex.label == 0:
                fp += 1
            elif pred == 0 and ex.label == 0:
                tn += 1
            else:
                fn += 1

        n = len(examples)
        accuracy = (tp + tn) / n
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        brier = sq_err / n
        return round(accuracy, 4), round(precision, 4), round(recall, 4), round(brier, 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "learning_rate": self.learning_rate,
            "l2_reg": self.l2_reg,
            "weights": dict(self.weights),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OnlineLogisticModel":
        return cls(
            learning_rate=float(data.get("learning_rate", 0.25)),
            l2_reg=float(data.get("l2_reg", 0.01)),
            initial_weights={str(k): float(v) for k, v in dict(data.get("weights", {})).items()},
        )


class MLFeedbackLoop:
    """Thread-safe feedback loop orchestrating online updates and retraining."""

    def __init__(
        self,
        *,
        max_examples: int = 2000,
        retrain_interval: int = 10,
        learning_rate: float = 0.25,
        l2_reg: float = 0.01,
    ) -> None:
        if max_examples < 1:
            raise ValueError("max_examples must be positive.")
        if retrain_interval < 1:
            raise ValueError("retrain_interval must be positive.")
        self._max_examples = max_examples
        self._retrain_interval = retrain_interval
        self._learning_rate = learning_rate
        self._l2_reg = l2_reg
        self._model = OnlineLogisticModel(learning_rate=learning_rate, l2_reg=l2_reg)
        self._buffer: deque[FeedbackExample] = deque(maxlen=max_examples)
        self._training_runs: deque[TrainingRun] = deque(maxlen=25)
        self._model_version = 1
        self._since_retrain = 0
        self._accepted_total = 0
        self._rejected_total = 0
        self._lock = threading.Lock()

    def record_feedback(
        self,
        finding: Finding,
        label: FeedbackLabel,
        *,
        language: str = "python",
    ) -> tuple[float, bool, int]:
        """Record user acceptance/rejection and update the model immediately.

        Returns ``(pre_update_probability, retrained_now, model_version)``.
        """
        y = 1 if label == "accepted" else 0
        features = extract_finding_features(finding, language)
        example = FeedbackExample(
            features=features,
            label=y,
            rule_id=finding.rule_id,
            language=language.strip().lower() or "python",
        )

        with self._lock:
            pre_prob = self._model.partial_fit(features, y)
            self._buffer.append(example)
            if y == 1:
                self._accepted_total += 1
            else:
                self._rejected_total += 1
            self._since_retrain += 1

            retrained = False
            if self._since_retrain >= self._retrain_interval:
                self._retrain_locked(epochs=4)
                retrained = True
            return round(pre_prob, 4), retrained, self._model_version

    def _retrain_locked(self, epochs: int = 5) -> TrainingRun:
        examples = list(self._buffer)
        for _ in range(max(1, epochs)):
            for ex in examples:
                self._model.partial_fit(ex.features, ex.label)

        acc, _, _, brier = self._model.evaluate(examples)
        self._model_version += 1
        self._since_retrain = 0
        run = TrainingRun(
            model_version=self._model_version,
            examples_used=len(examples),
            epochs=epochs,
            accuracy=acc,
            brier_score=brier,
        )
        self._training_runs.append(run)
        return run

    def retrain(self, *, epochs: int = 5) -> TrainingRun:
        """Explicitly run a full retraining pass over the feedback buffer."""
        with self._lock:
            return self._retrain_locked(epochs=epochs)

    def score_findings(
        self,
        findings: Sequence[Finding],
        *,
        language: str = "python",
    ) -> list[ScoredFinding]:
        """Rank findings by predicted probability of user acceptance."""
        with self._lock:
            version = self._model_version
            scored: list[ScoredFinding] = []
            for f in findings:
                feats = extract_finding_features(f, language)
                prob = self._model.predict_proba(feats)
                if prob >= 0.72:
                    tier: PriorityTier = "prioritize"
                elif prob >= 0.40:
                    tier = "show"
                else:
                    tier = "low_priority"
                scored.append(
                    ScoredFinding(
                        rule_id=f.rule_id,
                        severity=f.severity,
                        message=f.message,
                        line=f.line,
                        suggestion=f.suggestion,
                        acceptance_probability=round(prob, 4),
                        priority=tier,
                        model_version=version,
                    )
                )
        scored.sort(key=lambda item: (-item.acceptance_probability, item.line or 0, item.rule_id))
        return scored

    def analyze_and_score(
        self,
        code: str,
        language: str = "python",
        *,
        query: str = "",
    ) -> list[ScoredFinding]:
        """Run built-in rules on ``code`` and rank results with the ML model."""
        norm_lang = language.strip().lower() or "python"
        findings = default_registry.run(code, language=norm_lang, query=query)
        return self.score_findings(findings, language=norm_lang)

    def get_metrics(self, *, top_k: int = 10) -> ModelMetrics:
        with self._lock:
            acc, prec, rec, brier = self._model.evaluate(list(self._buffer))
            sorted_weights = sorted(self._model.weights.items(), key=lambda kv: kv[1], reverse=True)
            pos = tuple((k, round(v, 4)) for k, v in sorted_weights[:top_k] if v > 0)
            neg = tuple((k, round(v, 4)) for k, v in reversed(sorted_weights[-top_k:]) if v < 0)
            return ModelMetrics(
                model_version=self._model_version,
                total_examples=len(self._buffer),
                accepted_count=self._accepted_total,
                rejected_count=self._rejected_total,
                accuracy=acc,
                precision=prec,
                recall=rec,
                brier_score=brier,
                retrain_interval=self._retrain_interval,
                training_runs=tuple(self._training_runs),
                top_positive_weights=pos,
                top_negative_weights=neg,
            )

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "model_version": self._model_version,
                "accepted_total": self._accepted_total,
                "rejected_total": self._rejected_total,
                "model": self._model.to_dict(),
            }

    def reset(self) -> None:
        with self._lock:
            self._model = OnlineLogisticModel(
                learning_rate=self._learning_rate,
                l2_reg=self._l2_reg,
            )
            self._buffer.clear()
            self._training_runs.clear()
            self._model_version = 1
            self._since_retrain = 0
            self._accepted_total = 0
            self._rejected_total = 0


default_ml_feedback_loop = MLFeedbackLoop()
