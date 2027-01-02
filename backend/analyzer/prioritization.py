"""Deterministic prioritization scoring for static analysis findings."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence

from backend.analyzer.registry import Finding

PriorityTier = Literal["critical", "high", "medium", "low"]
_TIER_ORDER: dict[str, int] = {"critical": 4, "high": 3, "medium": 2, "low": 1}


@dataclass(frozen=True)
class PriorityWeights:
    """Weights combining impact, risk, business value, and remediation effort.

    Effort is inverted internally (``100 - effort``) so lower-effort quick wins
    rank ahead of equally impactful high-effort fixes.
    """

    impact: float = 0.35
    risk: float = 0.30
    business_value: float = 0.20
    effort: float = 0.15

    def __post_init__(self) -> None:
        values = (self.impact, self.risk, self.business_value, self.effort)
        if any(value < 0 for value in values):
            raise ValueError("Priority weights must be non-negative.")
        if sum(values) <= 0:
            raise ValueError("At least one priority weight must be greater than zero.")

    def normalized(self) -> tuple[float, float, float, float]:
        """Return ``(impact, risk, business_value, effort)`` summing to 1.0."""
        total = self.impact + self.risk + self.business_value + self.effort
        return (
            self.impact / total,
            self.risk / total,
            self.business_value / total,
            self.effort / total,
        )


@dataclass(frozen=True)
class RuleProfile:
    """Base prioritization dimensions for a rule or severity fallback (0–100)."""

    impact: float
    effort: float
    risk: float
    business_value: float
    category: str = "quality"
    rationale: str = ""

    def __post_init__(self) -> None:
        for name, value in (
            ("impact", self.impact),
            ("effort", self.effort),
            ("risk", self.risk),
            ("business_value", self.business_value),
        ):
            if not 0.0 <= value <= 100.0:
                raise ValueError(f"{name} must be between 0 and 100, got {value}.")


@dataclass(frozen=True)
class PrioritizedFinding:
    """A finding annotated with deterministic priority dimensions and rank."""

    finding: Any
    score: float
    tier: PriorityTier
    impact: float
    effort: float
    risk: float
    business_value: float
    category: str
    reason: str
    rule_id: str = ""
    path: Optional[str] = None
    rank: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the prioritized finding into a JSON-compatible dictionary."""
        return {
            "rank": self.rank,
            "score": self.score,
            "tier": self.tier,
            "category": self.category,
            "rule_id": self.rule_id,
            "path": self.path,
            "severity": getattr(self.finding, "severity", ""),
            "message": getattr(self.finding, "message", ""),
            "line": getattr(self.finding, "line", None),
            "suggestion": getattr(self.finding, "suggestion", ""),
            "impact": self.impact,
            "effort": self.effort,
            "risk": self.risk,
            "business_value": self.business_value,
            "reason": self.reason,
        }


DEFAULT_RULE_PROFILES: dict[str, RuleProfile] = {
    "python.dangerous-eval-exec": RuleProfile(
        impact=95.0,
        effort=45.0,
        risk=98.0,
        business_value=92.0,
        category="security",
        rationale="Dynamic code execution enables arbitrary code execution.",
    ),
    "generic.eval-call": RuleProfile(
        impact=95.0,
        effort=45.0,
        risk=98.0,
        business_value=92.0,
        category="security",
        rationale="Dynamic eval() exposes the application to code injection.",
    ),
    "python.syntax-error": RuleProfile(
        impact=98.0,
        effort=20.0,
        risk=90.0,
        business_value=95.0,
        category="correctness",
        rationale="Syntax errors prevent execution and block delivery.",
    ),
    "python.mutable-default-arg": RuleProfile(
        impact=72.0,
        effort=18.0,
        risk=68.0,
        business_value=66.0,
        category="correctness",
        rationale="Shared mutable defaults introduce subtle cross-call state bugs.",
    ),
    "python.bare-except": RuleProfile(
        impact=65.0,
        effort=22.0,
        risk=74.0,
        business_value=60.0,
        category="reliability",
        rationale="Bare except clauses swallow system exits and mask root causes.",
    ),
    "python.silent-except": RuleProfile(
        impact=62.0,
        effort=25.0,
        risk=70.0,
        business_value=58.0,
        category="reliability",
        rationale="Silent exception handlers hide failures during production incidents.",
    ),
    "generic.loose-equality": RuleProfile(
        impact=50.0,
        effort=10.0,
        risk=48.0,
        business_value=45.0,
        category="correctness",
        rationale="Loose equality causes unexpected type coercion bugs.",
    ),
    "python.none-comparison": RuleProfile(
        impact=28.0,
        effort=8.0,
        risk=24.0,
        business_value=30.0,
        category="style",
        rationale="Identity checks with None follow PEP 8 and avoid custom __eq__ traps.",
    ),
    "python.print-call": RuleProfile(
        impact=25.0,
        effort=15.0,
        risk=20.0,
        business_value=32.0,
        category="observability",
        rationale="Replacing print() with structured logging improves observability.",
    ),
    "generic.console-log": RuleProfile(
        impact=22.0,
        effort=10.0,
        risk=18.0,
        business_value=28.0,
        category="observability",
        rationale="Removing debug console logs keeps production telemetry clean.",
    ),
}

DEFAULT_SEVERITY_PROFILES: dict[str, RuleProfile] = {
    "error": RuleProfile(
        impact=85.0,
        effort=40.0,
        risk=82.0,
        business_value=80.0,
        category="correctness",
        rationale="Error-severity finding requires prompt attention.",
    ),
    "warning": RuleProfile(
        impact=55.0,
        effort=25.0,
        risk=55.0,
        business_value=50.0,
        category="reliability",
        rationale="Warning-severity finding increases defect likelihood.",
    ),
    "info": RuleProfile(
        impact=25.0,
        effort=12.0,
        risk=20.0,
        business_value=28.0,
        category="quality",
        rationale="Informational finding improves long-term maintainability.",
    ),
}

DEFAULT_PATH_BOOSTS: dict[str, float] = {
    "auth": 10.0,
    "security": 12.0,
    "payment": 12.0,
    "billing": 10.0,
    "crypto": 12.0,
    "secret": 12.0,
    "core": 6.0,
    "api": 6.0,
}

_MESSAGE_KEYWORD_BOOSTS: tuple[tuple[tuple[str, ...], str, float], ...] = (
    (("eval(", "exec(", "arbitrary code", "injection", "security", "xss", "sql"), "security", 15.0),
    (("syntaxerror", "syntax error"), "correctness", 12.0),
    (("bare `except`", "silently ignores", "swallow"), "reliability", 8.0),
    (("mutable default",), "correctness", 6.0),
)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


class FindingPrioritizer:
    """Rank analyzer findings deterministically by impact, effort, risk, and value."""

    def __init__(
        self,
        *,
        weights: Optional[PriorityWeights] = None,
        rule_profiles: Optional[Mapping[str, RuleProfile]] = None,
        severity_profiles: Optional[Mapping[str, RuleProfile]] = None,
        path_boosts: Optional[Mapping[str, float]] = None,
        critical_threshold: float = 80.0,
        high_threshold: float = 60.0,
        medium_threshold: float = 40.0,
    ) -> None:
        if not (0.0 <= medium_threshold <= high_threshold <= critical_threshold <= 100.0):
            raise ValueError(
                "Thresholds must satisfy 0 <= medium <= high <= critical <= 100."
            )
        self.weights = weights or PriorityWeights()
        self.rule_profiles = dict(DEFAULT_RULE_PROFILES)
        if rule_profiles:
            self.rule_profiles.update(rule_profiles)
        self.severity_profiles = dict(DEFAULT_SEVERITY_PROFILES)
        if severity_profiles:
            self.severity_profiles.update(severity_profiles)
        self.path_boosts = (
            dict(DEFAULT_PATH_BOOSTS) if path_boosts is None else dict(path_boosts)
        )
        self.critical_threshold = critical_threshold
        self.high_threshold = high_threshold
        self.medium_threshold = medium_threshold

    def _classify_tier(self, score: float) -> PriorityTier:
        if score >= self.critical_threshold:
            return "critical"
        if score >= self.high_threshold:
            return "high"
        if score >= self.medium_threshold:
            return "medium"
        return "low"

    def _resolve_profile(self, rule_id: str, severity: str, message: str) -> tuple[RuleProfile, bool]:
        if rule_id and rule_id in self.rule_profiles:
            return self.rule_profiles[rule_id], True
        base = self.severity_profiles.get(
            severity.strip().lower(),
            self.severity_profiles["info"],
        )
        msg_lower = message.lower()
        for keywords, category, boost in _MESSAGE_KEYWORD_BOOSTS:
            if any(keyword in msg_lower for keyword in keywords):
                return (
                    RuleProfile(
                        impact=_clamp(base.impact + boost),
                        effort=base.effort,
                        risk=_clamp(base.risk + boost),
                        business_value=_clamp(base.business_value + boost * 0.75),
                        category=category,
                        rationale=f"Matched {category} risk signal in finding message.",
                    ),
                    False,
                )
        return base, False

    def _path_business_boost(self, path: Optional[str]) -> tuple[float, Optional[str]]:
        if not path:
            return 0.0, None
        lowered = path.lower().replace("\\", "/")
        best_token: Optional[str] = None
        best_boost = 0.0
        for token, boost in self.path_boosts.items():
            if token.lower() in lowered and boost > best_boost:
                best_boost = boost
                best_token = token
        return best_boost, best_token

    def score_finding(
        self,
        finding: Any,
        *,
        path: Optional[str] = None,
    ) -> PrioritizedFinding:
        """Compute priority score, tier, and breakdown for a single finding."""
        rule_id = str(getattr(finding, "rule_id", "") or "")
        severity = str(getattr(finding, "severity", "info") or "info")
        message = str(getattr(finding, "message", "") or "")
        effective_path = path if path is not None else getattr(finding, "path", None)

        profile, _ = self._resolve_profile(rule_id, severity, message)
        path_boost, matched_token = self._path_business_boost(effective_path)

        impact = _clamp(profile.impact + path_boost * 0.4)
        risk = _clamp(profile.risk + path_boost * 0.6)
        business_value = _clamp(profile.business_value + path_boost)
        effort = _clamp(profile.effort)

        w_impact, w_risk, w_value, w_effort = self.weights.normalized()
        quick_win_value = 100.0 - effort
        raw_score = (
            w_impact * impact
            + w_risk * risk
            + w_value * business_value
            + w_effort * quick_win_value
        )
        score = round(_clamp(raw_score), 2)
        tier = self._classify_tier(score)

        reasons: list[str] = []
        if profile.rationale:
            reasons.append(profile.rationale)
        if matched_token:
            reasons.append(f"Located in high-value '{matched_token}' path.")
        if effort <= 20.0:
            reasons.append("Low remediation effort (quick win).")

        return PrioritizedFinding(
            finding=finding,
            score=score,
            tier=tier,
            impact=round(impact, 2),
            effort=round(effort, 2),
            risk=round(risk, 2),
            business_value=round(business_value, 2),
            category=profile.category,
            reason=" ".join(reasons),
            rule_id=rule_id,
            path=effective_path,
        )

    def prioritize(
        self,
        findings: Iterable[Finding | Any],
        *,
        paths: Optional[Sequence[Optional[str]]] = None,
        min_tier: Optional[PriorityTier] = None,
        limit: Optional[int] = None,
    ) -> list[PrioritizedFinding]:
        """Score, filter, and deterministically rank a collection of findings."""
        finding_list = list(findings)
        if paths is not None and len(paths) != len(finding_list):
            raise ValueError("paths length must match findings length.")
        if limit is not None and limit < 0:
            raise ValueError("limit must be non-negative.")

        scored = [
            self.score_finding(
                item,
                path=(paths[idx] if paths is not None else None),
            )
            for idx, item in enumerate(finding_list)
        ]

        if min_tier is not None:
            min_rank = _TIER_ORDER[min_tier]
            scored = [item for item in scored if _TIER_ORDER[item.tier] >= min_rank]

        scored.sort(
            key=lambda item: (
                -item.score,
                -item.impact,
                item.effort,
                item.path or "",
                item.rule_id,
                getattr(item.finding, "line", None) or 0,
                getattr(item.finding, "message", ""),
            )
        )

        if limit is not None:
            scored = scored[:limit]

        return [
            PrioritizedFinding(
                finding=item.finding,
                score=item.score,
                tier=item.tier,
                impact=item.impact,
                effort=item.effort,
                risk=item.risk,
                business_value=item.business_value,
                category=item.category,
                reason=item.reason,
                rule_id=item.rule_id,
                path=item.path,
                rank=rank,
            )
            for rank, item in enumerate(scored, start=1)
        ]

    @staticmethod
    def summarize(prioritized: Sequence[PrioritizedFinding]) -> dict[str, Any]:
        """Build an aggregate summary of prioritized findings."""
        tier_counts = Counter(item.tier for item in prioritized)
        category_counts = Counter(item.category for item in prioritized)
        avg_score = (
            round(sum(item.score for item in prioritized) / len(prioritized), 2)
            if prioritized
            else 0.0
        )
        quick_wins = [
            item
            for item in prioritized
            if item.effort <= 25.0 and item.tier in {"critical", "high", "medium"}
        ]
        return {
            "total": len(prioritized),
            "average_score": avg_score,
            "by_tier": {
                tier: tier_counts.get(tier, 0)
                for tier in ("critical", "high", "medium", "low")
            },
            "by_category": dict(sorted(category_counts.items())),
            "quick_win_count": len(quick_wins),
        }


default_prioritizer = FindingPrioritizer()


def score_finding(finding: Any, *, path: Optional[str] = None) -> PrioritizedFinding:
    """Score a single finding using the default prioritizer."""
    return default_prioritizer.score_finding(finding, path=path)


def prioritize_findings(
    findings: Iterable[Finding | Any],
    *,
    paths: Optional[Sequence[Optional[str]]] = None,
    min_tier: Optional[PriorityTier] = None,
    limit: Optional[int] = None,
    weights: Optional[PriorityWeights] = None,
) -> list[PrioritizedFinding]:
    """Prioritize findings with optional custom weights, tier filter, and limit."""
    prioritizer = (
        default_prioritizer if weights is None else FindingPrioritizer(weights=weights)
    )
    return prioritizer.prioritize(
        findings,
        paths=paths,
        min_tier=min_tier,
        limit=limit,
    )
