"""Calibrated confidence scoring and uncertainty bounds for analysis findings."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence

from backend.analyzer.registry import Finding

ConfidenceLevel = Literal["high", "medium", "low"]
AnalysisMethod = Literal["ast", "parser", "regex", "heuristic", "provider"]


@dataclass(frozen=True)
class ConfidenceProfile:
    """Base confidence and uncertainty half-width for a rule or method (0.0–1.0)."""

    base_confidence: float
    uncertainty: float
    method: AnalysisMethod = "heuristic"
    rationale: str = ""

    def __post_init__(self) -> None:
        if not 0.0 <= self.base_confidence <= 1.0:
            raise ValueError("base_confidence must be between 0.0 and 1.0.")
        if not 0.0 <= self.uncertainty <= 0.5:
            raise ValueError("uncertainty must be between 0.0 and 0.5.")


@dataclass(frozen=True)
class ScoredConfidence:
    """A finding paired with a calibrated confidence score and uncertainty interval."""

    finding: Any
    confidence: float
    uncertainty: float
    lower_bound: float
    upper_bound: float
    level: ConfidenceLevel
    method: AnalysisMethod
    factors: tuple[str, ...] = field(default_factory=tuple)
    rule_id: str = ""
    path: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the confidence assessment into a JSON-compatible dictionary."""
        return {
            "rule_id": self.rule_id,
            "path": self.path,
            "severity": getattr(self.finding, "severity", ""),
            "message": getattr(self.finding, "message", ""),
            "line": getattr(self.finding, "line", None),
            "confidence": self.confidence,
            "uncertainty": self.uncertainty,
            "interval": [self.lower_bound, self.upper_bound],
            "level": self.level,
            "method": self.method,
            "factors": list(self.factors),
        }


DEFAULT_CONFIDENCE_PROFILES: dict[str, ConfidenceProfile] = {
    "python.syntax-error": ConfidenceProfile(
        base_confidence=0.99,
        uncertainty=0.01,
        method="ast",
        rationale="Raised directly by the Python parser.",
    ),
    "python.dangerous-eval-exec": ConfidenceProfile(
        base_confidence=0.93,
        uncertainty=0.05,
        method="ast",
        rationale="Exact AST call match on eval()/exec().",
    ),
    "python.bare-except": ConfidenceProfile(
        base_confidence=0.96,
        uncertainty=0.03,
        method="ast",
        rationale="Exact AST match on untyped ExceptHandler.",
    ),
    "python.silent-except": ConfidenceProfile(
        base_confidence=0.88,
        uncertainty=0.08,
        method="ast",
        rationale="Exact AST match; occasionally intentional in cleanup code.",
    ),
    "python.mutable-default-arg": ConfidenceProfile(
        base_confidence=0.92,
        uncertainty=0.05,
        method="ast",
        rationale="Exact AST match on mutable literal defaults.",
    ),
    "python.none-comparison": ConfidenceProfile(
        base_confidence=0.90,
        uncertainty=0.06,
        method="ast",
        rationale="AST match; rare custom __eq__ APIs may require == None.",
    ),
    "python.print-call": ConfidenceProfile(
        base_confidence=0.68,
        uncertainty=0.14,
        method="ast",
        rationale="Context-dependent; print() may be intentional in CLI scripts.",
    ),
    "generic.loose-equality": ConfidenceProfile(
        base_confidence=0.72,
        uncertainty=0.14,
        method="regex",
        rationale="Line-based regex can match comments or string literals.",
    ),
    "generic.eval-call": ConfidenceProfile(
        base_confidence=0.76,
        uncertainty=0.14,
        method="regex",
        rationale="Substring match may trigger inside strings or comments.",
    ),
    "generic.console-log": ConfidenceProfile(
        base_confidence=0.66,
        uncertainty=0.16,
        method="regex",
        rationale="Substring match; may be intentional in sample/debug scripts.",
    ),
}

_METHOD_FALLBACKS: dict[AnalysisMethod, ConfidenceProfile] = {
    "ast": ConfidenceProfile(base_confidence=0.90, uncertainty=0.06, method="ast"),
    "parser": ConfidenceProfile(base_confidence=0.88, uncertainty=0.07, method="parser"),
    "regex": ConfidenceProfile(base_confidence=0.70, uncertainty=0.15, method="regex"),
    "heuristic": ConfidenceProfile(base_confidence=0.60, uncertainty=0.18, method="heuristic"),
    "provider": ConfidenceProfile(base_confidence=0.65, uncertainty=0.20, method="provider"),
}


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


class ConfidenceScorer:
    """Estimate calibrated confidence and uncertainty bounds for analyzer findings."""

    def __init__(
        self,
        *,
        rule_profiles: Optional[Mapping[str, ConfidenceProfile]] = None,
        high_threshold: float = 0.80,
        medium_threshold: float = 0.55,
    ) -> None:
        if not 0.0 <= medium_threshold <= high_threshold <= 1.0:
            raise ValueError("Thresholds must satisfy 0.0 <= medium <= high <= 1.0.")
        self.rule_profiles = dict(DEFAULT_CONFIDENCE_PROFILES)
        if rule_profiles:
            self.rule_profiles.update(rule_profiles)
        self.high_threshold = high_threshold
        self.medium_threshold = medium_threshold

    def _classify(self, confidence: float) -> ConfidenceLevel:
        if confidence >= self.high_threshold:
            return "high"
        if confidence >= self.medium_threshold:
            return "medium"
        return "low"

    def score(
        self,
        finding: Any,
        *,
        method: Optional[AnalysisMethod] = None,
        path: Optional[str] = None,
        corroborations: int = 0,
        has_syntax_error: bool = False,
        is_test_file: bool = False,
        is_comment_or_string_risk: bool = False,
    ) -> ScoredConfidence:
        """Compute confidence score, uncertainty interval, and contributing factors."""
        if corroborations < 0:
            raise ValueError("corroborations must be non-negative.")

        rule_id = str(getattr(finding, "rule_id", "") or "")
        effective_path = path if path is not None else getattr(finding, "path", None)
        line = getattr(finding, "line", None)
        message = str(getattr(finding, "message", "") or "")

        if rule_id in self.rule_profiles:
            profile = self.rule_profiles[rule_id]
        else:
            profile = _METHOD_FALLBACKS[method or "heuristic"]

        confidence = profile.base_confidence
        uncertainty = profile.uncertainty
        factors: list[str] = []
        if profile.rationale:
            factors.append(profile.rationale)
        else:
            factors.append(f"Baseline derived from {profile.method} analysis.")

        if line is None:
            confidence -= 0.10
            uncertainty += 0.05
            factors.append("Missing line number lowers localization certainty.")

        if corroborations > 0:
            boost = min(0.08, 0.04 * corroborations)
            confidence += boost
            uncertainty = max(0.01, uncertainty - 0.02 * min(corroborations, 2))
            factors.append(f"Corroborated by {corroborations} additional signal(s).")

        if has_syntax_error and rule_id != "python.syntax-error":
            confidence -= 0.18
            uncertainty += 0.10
            factors.append("Source contains syntax errors that widen uncertainty.")

        if is_comment_or_string_risk and profile.method in {"regex", "heuristic"}:
            confidence -= 0.15
            uncertainty += 0.08
            factors.append("Line-based rule may have matched a comment or string literal.")

        lower_path = (effective_path or "").lower().replace("\\", "/")
        if is_test_file or "/tests/" in lower_path or lower_path.startswith("tests/") or lower_path.endswith("_test.py") or "/test_" in lower_path:
            if rule_id in {"python.print-call", "generic.console-log", "python.dangerous-eval-exec"}:
                confidence -= 0.12
                uncertainty += 0.06
                factors.append("Finding resides in a test file where pattern may be intentional.")

        if len(message.strip()) < 8:
            confidence -= 0.05
            uncertainty += 0.03
            factors.append("Short finding message provides limited diagnostic context.")

        confidence = round(_clamp(confidence), 3)
        uncertainty = round(_clamp(uncertainty, 0.01, 0.5), 3)
        lower_bound = round(_clamp(confidence - uncertainty), 3)
        upper_bound = round(_clamp(confidence + uncertainty), 3)
        level = self._classify(confidence)

        return ScoredConfidence(
            finding=finding,
            confidence=confidence,
            uncertainty=uncertainty,
            lower_bound=lower_bound,
            upper_bound=upper_bound,
            level=level,
            method=profile.method,
            factors=tuple(factors),
            rule_id=rule_id,
            path=effective_path,
        )

    def score_many(
        self,
        findings: Iterable[Finding | Any],
        *,
        method: Optional[AnalysisMethod] = None,
        path: Optional[str] = None,
        min_confidence: float = 0.0,
        has_syntax_error: bool = False,
    ) -> list[ScoredConfidence]:
        """Score, filter, and sort findings from highest to lowest confidence."""
        if not 0.0 <= min_confidence <= 1.0:
            raise ValueError("min_confidence must be between 0.0 and 1.0.")

        items = list(findings)
        by_line = Counter(
            getattr(item, "line", None) for item in items if getattr(item, "line", None) is not None
        )
        scored: list[ScoredConfidence] = []
        for item in items:
            line = getattr(item, "line", None)
            extra_on_line = max(0, by_line[line] - 1) if line is not None else 0
            result = self.score(
                item,
                method=method,
                path=path,
                corroborations=extra_on_line,
                has_syntax_error=has_syntax_error,
            )
            if result.confidence >= min_confidence:
                scored.append(result)

        scored.sort(
            key=lambda s: (
                -s.confidence,
                s.uncertainty,
                s.path or "",
                s.rule_id,
                getattr(s.finding, "line", None) or 0,
            )
        )
        return scored

    @staticmethod
    def summarize(scored: Sequence[ScoredConfidence]) -> dict[str, Any]:
        """Aggregate confidence statistics across a batch of scored findings."""
        by_level = Counter(item.level for item in scored)
        mean_conf = (
            round(sum(item.confidence for item in scored) / len(scored), 3) if scored else 0.0
        )
        mean_unc = (
            round(sum(item.uncertainty for item in scored) / len(scored), 3) if scored else 0.0
        )
        return {
            "total": len(scored),
            "mean_confidence": mean_conf,
            "mean_uncertainty": mean_unc,
            "by_level": {level: by_level.get(level, 0) for level in ("high", "medium", "low")},
        }


default_confidence_scorer = ConfidenceScorer()


def score_confidence(
    finding: Any,
    *,
    method: Optional[AnalysisMethod] = None,
    path: Optional[str] = None,
    corroborations: int = 0,
    has_syntax_error: bool = False,
) -> ScoredConfidence:
    """Score confidence for a single finding using the default scorer."""
    return default_confidence_scorer.score(
        finding,
        method=method,
        path=path,
        corroborations=corroborations,
        has_syntax_error=has_syntax_error,
    )


def score_findings_confidence(
    findings: Iterable[Finding | Any],
    *,
    method: Optional[AnalysisMethod] = None,
    path: Optional[str] = None,
    min_confidence: float = 0.0,
    has_syntax_error: bool = False,
) -> list[ScoredConfidence]:
    """Score and rank findings by confidence using the default scorer."""
    return default_confidence_scorer.score_many(
        findings,
        method=method,
        path=path,
        min_confidence=min_confidence,
        has_syntax_error=has_syntax_error,
    )
