"""A/B testing framework for comparing DevFabric analysis rule sets.

Supports deterministic SHA-256 traffic bucketing, side-by-side batch
comparison, outcome tracking (accepted, dismissed, fixed), two-proportion
z-test significance scoring, and custom JSON rule variants.
"""

from __future__ import annotations

import hashlib
import math
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Optional, Sequence
from uuid import uuid4

from backend.analyzer.custom_rules import parse_rules
from backend.analyzer.registry import Finding, RuleRegistry
from backend.analyzer.rules import BUILTIN_RULES

ExperimentStatus = Literal["active", "paused", "completed"]
OutcomeType = Literal["accepted", "dismissed", "fixed"]
Winner = Literal["A", "B", "inconclusive"]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def assign_variant(experiment_id: str, subject_key: str, traffic_split: float = 0.5) -> Literal["A", "B"]:
    """Deterministically bucket ``subject_key`` into variant ``A`` or ``B``."""
    if not (0.0 <= traffic_split <= 1.0):
        raise ValueError("traffic_split must be between 0.0 and 1.0.")
    digest = hashlib.sha256(f"{experiment_id}:{subject_key}".encode("utf-8")).digest()
    bucket = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
    return "B" if bucket < traffic_split else "A"


def _two_proportion_z(success_a: int, total_a: int, success_b: int, total_b: int) -> tuple[float, float]:
    """Return ``(z_score, approx_confidence)`` for two independent proportions."""
    if total_a == 0 or total_b == 0:
        return 0.0, 0.0
    p_a = success_a / total_a
    p_b = success_b / total_b
    pooled = (success_a + success_b) / (total_a + total_b)
    variance = pooled * (1.0 - pooled) * ((1.0 / total_a) + (1.0 / total_b))
    if variance <= 0.0:
        return 0.0, 0.0
    z = (p_b - p_a) / math.sqrt(variance)
    # Two-sided normal CDF approximation using math.erf.
    confidence = math.erf(abs(z) / math.sqrt(2.0))
    return round(z, 3), round(confidence, 3)


@dataclass(frozen=True)
class RuleVariantSpec:
    """Configuration defining an analysis rule-set variant."""

    name: str
    description: str = ""
    include_rule_ids: Optional[tuple[str, ...]] = None
    exclude_rule_ids: tuple[str, ...] = ()
    custom_rules: Optional[dict[str, Any]] = None
    include_builtin: bool = True

    def build_registry(self) -> RuleRegistry:
        rules = list(BUILTIN_RULES) if self.include_builtin else []
        if self.custom_rules is not None:
            rules.extend(parse_rules(self.custom_rules))
        base = RuleRegistry(rules)
        if self.include_rule_ids is not None or self.exclude_rule_ids:
            return base.compose(
                rule_ids=self.include_rule_ids,
                exclude_rule_ids=self.exclude_rule_ids,
            )
        return base


@dataclass
class VariantMetrics:
    """Accumulated metrics for one experiment variant."""

    variant_name: str
    exposures: int = 0
    total_findings: int = 0
    errors: int = 0
    warnings: int = 0
    info: int = 0
    total_duration_ms: float = 0.0
    accepted: int = 0
    dismissed: int = 0
    fixed: int = 0
    rule_counts: dict[str, int] = field(default_factory=dict)

    @property
    def total_outcomes(self) -> int:
        return self.accepted + self.dismissed + self.fixed

    @property
    def positive_outcomes(self) -> int:
        return self.accepted + self.fixed

    @property
    def avg_findings_per_sample(self) -> float:
        return round(self.total_findings / self.exposures, 3) if self.exposures else 0.0

    @property
    def avg_duration_ms(self) -> float:
        return round(self.total_duration_ms / self.exposures, 3) if self.exposures else 0.0

    @property
    def acceptance_rate(self) -> float:
        return round(self.positive_outcomes / self.total_outcomes, 3) if self.total_outcomes else 0.0

    @property
    def dismissal_rate(self) -> float:
        return round(self.dismissed / self.total_outcomes, 3) if self.total_outcomes else 0.0

    @property
    def quality_score(self) -> float:
        """Composite 0-100 effectiveness score."""
        if self.total_outcomes > 0:
            score = (self.acceptance_rate * 75.0) + ((1.0 - self.dismissal_rate) * 25.0)
            return round(max(0.0, min(100.0, score)), 2)
        if self.exposures == 0:
            return 0.0
        # Before outcomes arrive, score modestly on severity signal captured.
        signal = min(40.0, (self.errors * 8 + self.warnings * 3) / max(1, self.exposures))
        return round(50.0 + signal, 2)


@dataclass(frozen=True)
class SampleInput:
    """Single code sample evaluated in a comparison run."""

    sample_id: str
    code: str
    language: str = "python"


@dataclass(frozen=True)
class ComparisonSummary:
    """Result of running both variants side-by-side over code samples."""

    experiment_id: str
    sample_count: int
    findings_a: int
    findings_b: int
    shared_count: int
    unique_to_a: tuple[Finding, ...]
    unique_to_b: tuple[Finding, ...]
    avg_duration_ms_a: float
    avg_duration_ms_b: float


@dataclass(frozen=True)
class ExperimentSummary:
    """Statistical and qualitative summary comparing variant A vs B."""

    experiment_id: str
    name: str
    description: str
    status: ExperimentStatus
    traffic_split: float
    variant_a: VariantMetrics
    variant_b: VariantMetrics
    winner: Winner
    lift_pct: float
    z_score: float
    confidence: float
    recommendation: str
    created_at: str


@dataclass
class Experiment:
    """Stateful A/B testing experiment."""

    experiment_id: str
    name: str
    description: str
    variant_a: RuleVariantSpec
    variant_b: RuleVariantSpec
    traffic_split: float = 0.5
    status: ExperimentStatus = "active"
    created_at: str = field(default_factory=_utc_now_iso)
    metrics_a: VariantMetrics = field(default_factory=lambda: VariantMetrics("A"))
    metrics_b: VariantMetrics = field(default_factory=lambda: VariantMetrics("B"))
    _registry_a: RuleRegistry = field(init=False, repr=False)
    _registry_b: RuleRegistry = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._registry_a = self.variant_a.build_registry()
        self._registry_b = self.variant_b.build_registry()
        self.metrics_a.variant_name = self.variant_a.name
        self.metrics_b.variant_name = self.variant_b.name


def _record_run(metrics: VariantMetrics, findings: Sequence[Finding], duration_ms: float) -> None:
    metrics.exposures += 1
    metrics.total_findings += len(findings)
    metrics.total_duration_ms += duration_ms
    counts = Counter(f.severity for f in findings)
    metrics.errors += counts.get("error", 0)
    metrics.warnings += counts.get("warning", 0)
    metrics.info += counts.get("info", 0)
    for f in findings:
        metrics.rule_counts[f.rule_id] = metrics.rule_counts.get(f.rule_id, 0) + 1


def summarize_experiment(exp: Experiment) -> ExperimentSummary:
    """Compute winner, lift, z-score, confidence, and recommendation."""
    ma = exp.metrics_a
    mb = exp.metrics_b

    if ma.total_outcomes > 0 and mb.total_outcomes > 0:
        z_score, confidence = _two_proportion_z(
            ma.positive_outcomes, ma.total_outcomes, mb.positive_outcomes, mb.total_outcomes
        )
        base = ma.acceptance_rate
        lift_pct = round(((mb.acceptance_rate - base) / base) * 100.0, 2) if base > 0 else round(mb.acceptance_rate * 100.0, 2)
        if confidence >= 0.8 and mb.acceptance_rate > ma.acceptance_rate:
            winner: Winner = "B"
            recommendation = (
                f"Promote variant B (`{exp.variant_b.name}`): higher positive outcome rate "
                f"({mb.acceptance_rate:.1%} vs {ma.acceptance_rate:.1%}, confidence {confidence:.0%})."
            )
        elif confidence >= 0.8 and ma.acceptance_rate > mb.acceptance_rate:
            winner = "A"
            recommendation = (
                f"Keep variant A (`{exp.variant_a.name}`): higher positive outcome rate "
                f"({ma.acceptance_rate:.1%} vs {mb.acceptance_rate:.1%}, confidence {confidence:.0%})."
            )
        else:
            winner = "inconclusive"
            recommendation = (
                "No statistically decisive winner yet; continue collecting accept/dismiss/fix outcomes."
            )
    else:
        z_score, confidence = 0.0, 0.0
        base_score = ma.quality_score
        lift_pct = round(((mb.quality_score - base_score) / base_score) * 100.0, 2) if base_score > 0 else 0.0
        winner = "inconclusive"
        recommendation = "Record user outcomes (`accepted`, `dismissed`, `fixed`) to measure true rule effectiveness."

    return ExperimentSummary(
        experiment_id=exp.experiment_id,
        name=exp.name,
        description=exp.description,
        status=exp.status,
        traffic_split=exp.traffic_split,
        variant_a=ma,
        variant_b=mb,
        winner=winner,
        lift_pct=lift_pct,
        z_score=z_score,
        confidence=confidence,
        recommendation=recommendation,
        created_at=exp.created_at,
    )


class ExperimentStore:
    """Thread-safe, bounded in-memory registry for analysis rule A/B tests."""

    def __init__(self, max_experiments: int = 100) -> None:
        if max_experiments < 1:
            raise ValueError("max_experiments must be a positive integer.")
        self._max = max_experiments
        self._experiments: OrderedDict[str, Experiment] = OrderedDict()
        self._lock = threading.Lock()

    def _require(self, experiment_id: str) -> Experiment:
        exp = self._experiments.get(experiment_id)
        if exp is None:
            raise KeyError(f"Experiment '{experiment_id}' not found.")
        self._experiments.move_to_end(experiment_id)
        return exp

    def create(
        self,
        *,
        name: str,
        variant_a: RuleVariantSpec,
        variant_b: RuleVariantSpec,
        description: str = "",
        traffic_split: float = 0.5,
    ) -> Experiment:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Experiment name must not be empty.")
        if not (0.0 <= traffic_split <= 1.0):
            raise ValueError("traffic_split must be between 0.0 and 1.0.")

        exp = Experiment(
            experiment_id=uuid4().hex[:12],
            name=clean_name,
            description=description.strip(),
            variant_a=variant_a,
            variant_b=variant_b,
            traffic_split=traffic_split,
        )
        with self._lock:
            self._experiments[exp.experiment_id] = exp
            self._experiments.move_to_end(exp.experiment_id)
            while len(self._experiments) > self._max:
                self._experiments.popitem(last=False)
        return exp

    def get(self, experiment_id: str) -> Optional[Experiment]:
        with self._lock:
            return self._experiments.get(experiment_id)

    def list_all(self) -> list[Experiment]:
        with self._lock:
            return list(reversed(self._experiments.values()))

    def delete(self, experiment_id: str) -> bool:
        with self._lock:
            return self._experiments.pop(experiment_id, None) is not None

    def assign_and_run(
        self,
        experiment_id: str,
        *,
        subject_key: str,
        code: str,
        language: str = "python",
    ) -> tuple[Literal["A", "B"], str, list[Finding]]:
        with self._lock:
            exp = self._require(experiment_id)
            variant_key = assign_variant(exp.experiment_id, subject_key, exp.traffic_split)
            registry = exp._registry_b if variant_key == "B" else exp._registry_a
            metrics = exp.metrics_b if variant_key == "B" else exp.metrics_a
            variant_name = exp.variant_b.name if variant_key == "B" else exp.variant_a.name

        start = time.perf_counter()
        findings = registry.run(code, language=language.strip().lower() or "python")
        duration_ms = (time.perf_counter() - start) * 1000.0

        with self._lock:
            _record_run(metrics, findings, duration_ms)
        return variant_key, variant_name, findings

    def compare_samples(
        self,
        experiment_id: str,
        samples: Sequence[SampleInput],
    ) -> ComparisonSummary:
        if not samples:
            raise ValueError("At least one code sample is required.")
        with self._lock:
            exp = self._require(experiment_id)
            reg_a, reg_b = exp._registry_a, exp._registry_b
            ma, mb = exp.metrics_a, exp.metrics_b

        all_a: list[Finding] = []
        all_b: list[Finding] = []
        dur_a = 0.0
        dur_b = 0.0
        shared_count = 0
        unique_a: list[Finding] = []
        unique_b: list[Finding] = []

        for sample in samples:
            lang = sample.language.strip().lower() or "python"
            t0 = time.perf_counter()
            fa = reg_a.run(sample.code, language=lang)
            da = (time.perf_counter() - t0) * 1000.0

            t1 = time.perf_counter()
            fb = reg_b.run(sample.code, language=lang)
            db = (time.perf_counter() - t1) * 1000.0

            dur_a += da
            dur_b += db
            all_a.extend(fa)
            all_b.extend(fb)

            with self._lock:
                _record_run(ma, fa, da)
                _record_run(mb, fb, db)

            keys_a = Counter((f.rule_id, f.line, f.message) for f in fa)
            keys_b = Counter((f.rule_id, f.line, f.message) for f in fb)
            shared_count += sum((keys_a & keys_b).values())

            rem_b = Counter(keys_b)
            for f in fa:
                k = (f.rule_id, f.line, f.message)
                if rem_b[k] > 0:
                    rem_b[k] -= 1
                else:
                    unique_a.append(f)

            rem_a = Counter(keys_a)
            for f in fb:
                k = (f.rule_id, f.line, f.message)
                if rem_a[k] > 0:
                    rem_a[k] -= 1
                else:
                    unique_b.append(f)

        n = len(samples)
        return ComparisonSummary(
            experiment_id=experiment_id,
            sample_count=n,
            findings_a=len(all_a),
            findings_b=len(all_b),
            shared_count=shared_count,
            unique_to_a=tuple(unique_a),
            unique_to_b=tuple(unique_b),
            avg_duration_ms_a=round(dur_a / n, 3),
            avg_duration_ms_b=round(dur_b / n, 3),
        )

    def record_outcome(
        self,
        experiment_id: str,
        *,
        variant: Literal["A", "B"],
        outcome: OutcomeType,
        count: int = 1,
    ) -> ExperimentSummary:
        if count < 1:
            raise ValueError("count must be >= 1.")
        with self._lock:
            exp = self._require(experiment_id)
            metrics = exp.metrics_b if variant == "B" else exp.metrics_a
            if outcome == "accepted":
                metrics.accepted += count
            elif outcome == "dismissed":
                metrics.dismissed += count
            elif outcome == "fixed":
                metrics.fixed += count
            return summarize_experiment(exp)


default_experiment_store = ExperimentStore()
