"""Analysis result forecasting based on code state, history, and team velocity.

Uses ordinary least-squares (OLS) trend estimation, deterministic code-risk
heuristics, and velocity-pressure adjustment to project future finding counts
and surface proactive recommendations. Runs locally with zero external APIs.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence

from backend.analyzer.rules import default_registry

TrendDirection = Literal["improving", "stable", "degrading"]
RiskLevel = Literal["low", "moderate", "high", "critical"]
ConfidenceLevel = Literal["high", "medium", "low"]

_BRANCH_RE = re.compile(r"\b(if|elif|for|while|except|catch|case|switch|&&|\|\|)\b")
_MARKER_RE = re.compile(r"\b(TODO|FIXME|HACK|BUG|XXX|SECURITY)\b", re.IGNORECASE)


@dataclass(frozen=True)
class HistoricalSnapshot:
    """One historical observation of analysis metrics for a period (e.g. week/sprint)."""

    period: str
    findings_total: int
    errors: int = 0
    warnings: int = 0
    lines_of_code: int = 0
    rule_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class TeamVelocity:
    """Optional team delivery metrics that adjust forecast risk."""

    commits_per_period: float = 10.0
    avg_files_changed_per_commit: float = 2.0
    fix_rate_per_period: float = 0.0
    review_coverage: float = 0.8  # 0.0 (none) to 1.0 (all changes reviewed)
    contributors: int = 1


@dataclass(frozen=True)
class CurrentCodeMetrics:
    """Baseline metrics extracted from the submitted source code."""

    language: str
    lines_of_code: int
    findings_total: int
    errors: int
    warnings: int
    info: int
    branch_count: int
    marker_count: int
    risk_score: int  # 0-100
    top_rules: tuple[str, ...]


@dataclass(frozen=True)
class TrendSummary:
    """Linear trend fitted over historical finding totals."""

    direction: TrendDirection
    slope_per_period: float
    r_squared: float
    confidence: ConfidenceLevel
    data_points: int


@dataclass(frozen=True)
class PeriodProjection:
    """Forecasted metrics for a single future period."""

    period_index: int
    label: str
    predicted_findings: float
    predicted_errors: float
    predicted_warnings: float
    lower_bound: float
    upper_bound: float
    risk_level: RiskLevel


@dataclass(frozen=True)
class PredictedIssue:
    """A specific potential future issue with likelihood and proactive advice."""

    category: str
    likelihood: float  # 0.0-1.0
    risk_level: RiskLevel
    title: str
    evidence: str
    recommendation: str


@dataclass(frozen=True)
class ForecastReport:
    """Complete forecasting report for a codebase."""

    language: str
    horizon_periods: int
    current: CurrentCodeMetrics
    trend: TrendSummary
    velocity_factor: float
    overall_risk: RiskLevel
    projections: tuple[PeriodProjection, ...]
    predicted_issues: tuple[PredictedIssue, ...]
    recommendations: tuple[str, ...]
    summary: str
    metadata: dict[str, object] = field(default_factory=dict)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _risk_level_from_score(score: float) -> RiskLevel:
    if score >= 75:
        return "critical"
    if score >= 50:
        return "high"
    if score >= 25:
        return "moderate"
    return "low"


def _compute_current_metrics(code: str, language: str) -> CurrentCodeMetrics:
    norm_lang = language.strip().lower() or "python"
    lines = [ln for ln in code.splitlines() if ln.strip()]
    loc = len(lines)

    findings = default_registry.run(code, language=norm_lang)
    sev = Counter(f.severity for f in findings)
    rule_counts = Counter(f.rule_id for f in findings)

    branch_count = len(_BRANCH_RE.findall(code))
    marker_count = len(_MARKER_RE.findall(code))

    raw_risk = (
        sev.get("error", 0) * 18
        + sev.get("warning", 0) * 7
        + sev.get("info", 0) * 2
        + marker_count * 4
        + min(20.0, branch_count * 1.2)
    )
    risk_score = round(_clamp(raw_risk, 0.0, 100.0))

    return CurrentCodeMetrics(
        language=norm_lang,
        lines_of_code=loc,
        findings_total=len(findings),
        errors=sev.get("error", 0),
        warnings=sev.get("warning", 0),
        info=sev.get("info", 0),
        branch_count=branch_count,
        marker_count=marker_count,
        risk_score=risk_score,
        top_rules=tuple(rule for rule, _ in rule_counts.most_common(5)),
    )


def _fit_linear_trend(values: Sequence[float]) -> tuple[float, float, float]:
    """Return ``(intercept, slope, r_squared)`` using ordinary least squares."""
    n = len(values)
    if n < 2:
        return (values[0] if values else 0.0), 0.0, 0.0

    xs = list(range(n))
    mean_x = sum(xs) / n
    mean_y = sum(values) / n
    ss_xx = sum((x - mean_x) ** 2 for x in xs)
    if ss_xx == 0:
        return mean_y, 0.0, 0.0

    ss_xy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values))
    slope = ss_xy / ss_xx
    intercept = mean_y - slope * mean_x

    ss_tot = sum((y - mean_y) ** 2 for y in values)
    ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, values))
    r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 1.0
    return intercept, slope, _clamp(r_squared, 0.0, 1.0)


def _compute_velocity_factor(velocity: Optional[TeamVelocity]) -> float:
    """Compute a multiplicative pressure factor from team velocity metrics."""
    if velocity is None:
        return 1.0

    # Higher commit churn increases pressure gently; review coverage offsets it.
    churn = max(0.0, velocity.commits_per_period) * max(1.0, velocity.avg_files_changed_per_commit)
    churn_pressure = min(0.45, churn / 120.0)
    review_gap = max(0.0, 1.0 - _clamp(velocity.review_coverage, 0.0, 1.0)) * 0.35
    coordination_overhead = min(0.2, max(0, velocity.contributors - 1) * 0.03)
    return round(_clamp(1.0 + churn_pressure + review_gap + coordination_overhead, 0.8, 1.9), 3)


def _build_trend(history: Sequence[HistoricalSnapshot], current: CurrentCodeMetrics) -> TrendSummary:
    if history:
        series = [float(snap.findings_total) for snap in history] + [float(current.findings_total)]
    else:
        series = [float(current.findings_total)]

    _, slope, r_sq = _fit_linear_trend(series)
    if len(series) < 2 or abs(slope) < 0.15:
        direction: TrendDirection = "stable"
    elif slope > 0:
        direction = "degrading"
    else:
        direction = "improving"

    if len(series) >= 5 and r_sq >= 0.7:
        confidence: ConfidenceLevel = "high"
    elif len(series) >= 3 and r_sq >= 0.4:
        confidence = "medium"
    else:
        confidence = "low"

    return TrendSummary(
        direction=direction,
        slope_per_period=round(slope, 3),
        r_squared=round(r_sq, 3),
        confidence=confidence,
        data_points=len(series),
    )


def _build_predicted_issues(
    current: CurrentCodeMetrics,
    history: Sequence[HistoricalSnapshot],
    velocity: Optional[TeamVelocity],
    trend: TrendSummary,
    projections: Sequence[PeriodProjection],
) -> list[PredictedIssue]:
    issues: list[PredictedIssue] = []
    final_proj = projections[-1] if projections else None

    # 1. Growing defect/finding backlog
    if trend.direction == "degrading" and final_proj is not None:
        likelihood = _clamp(0.45 + min(0.45, trend.slope_per_period * 0.12) + trend.r_squared * 0.1, 0.0, 0.98)
        issues.append(
            PredictedIssue(
                category="backlog-growth",
                likelihood=round(likelihood, 2),
                risk_level="high" if likelihood >= 0.7 else "moderate",
                title="Findings backlog projected to grow",
                evidence=(
                    f"Historical slope is +{trend.slope_per_period:.2f} findings/period "
                    f"(R²={trend.r_squared:.2f}); projected {final_proj.predicted_findings:.1f} "
                    f"findings by {final_proj.label}."
                ),
                recommendation="Allocate dedicated remediation capacity before backlog growth compounds.",
            )
        )

    # 2. Recurring rule hotspot across history
    rule_totals: Counter[str] = Counter()
    for snap in history:
        rule_totals.update(snap.rule_counts)
    if rule_totals:
        top_rule, top_count = rule_totals.most_common(1)[0]
        if top_count >= 3:
            issues.append(
                PredictedIssue(
                    category="recurring-hotspot",
                    likelihood=round(_clamp(0.5 + top_count * 0.06, 0.0, 0.95), 2),
                    risk_level="high" if top_count >= 6 else "moderate",
                    title=f"Recurring hotspot for rule `{top_rule}`",
                    evidence=f"Rule `{top_rule}` appeared {top_count} time(s) across historical snapshots.",
                    recommendation=f"Add automated checks or a focused refactoring pass targeting `{top_rule}`.",
                )
            )

    # 3. High-velocity low-review regression risk
    if velocity is not None and velocity.review_coverage < 0.7 and velocity.commits_per_period >= 8:
        gap_pct = round((1.0 - velocity.review_coverage) * 100)
        issues.append(
            PredictedIssue(
                category="review-gap-regression",
                likelihood=round(_clamp(0.45 + (1.0 - velocity.review_coverage) * 0.5, 0.0, 0.95), 2),
                risk_level="high" if velocity.review_coverage < 0.5 else "moderate",
                title="High delivery velocity with incomplete review coverage",
                evidence=(
                    f"{velocity.commits_per_period:.1f} commits/period with only "
                    f"{round(velocity.review_coverage * 100)}% review coverage ({gap_pct}% unreviewed)."
                ),
                recommendation="Require code review or automated static checks on every pull request.",
            )
        )

    # 4. Latent technical debt from inline markers
    if current.marker_count >= 2:
        issues.append(
            PredictedIssue(
                category="latent-marker-debt",
                likelihood=round(_clamp(0.4 + current.marker_count * 0.08, 0.0, 0.92), 2),
                risk_level="moderate" if current.marker_count < 5 else "high",
                title="Unresolved TODO/FIXME/HACK markers signal latent defects",
                evidence=f"Detected {current.marker_count} inline action marker(s) in current code.",
                recommendation="Triage inline markers into tracked issues and resolve high-risk FIXME/BUG items.",
            )
        )

    # 5. Complexity & error-density risk
    if current.errors >= 1 or current.branch_count >= 12:
        evidence_parts: list[str] = []
        if current.errors >= 1:
            evidence_parts.append(f"{current.errors} active error-severity finding(s)")
        if current.branch_count >= 12:
            evidence_parts.append(f"high branching density ({current.branch_count} branch tokens)")
        issues.append(
            PredictedIssue(
                category="complexity-defect-risk",
                likelihood=round(_clamp(0.5 + current.errors * 0.1 + current.branch_count * 0.01, 0.0, 0.95), 2),
                risk_level="critical" if current.errors >= 3 else "high",
                title="Elevated defect risk from current errors or branching complexity",
                evidence=", ".join(evidence_parts) + ".",
                recommendation="Fix error-severity findings immediately and decompose deeply branched logic.",
            )
        )

    issues.sort(key=lambda item: item.likelihood, reverse=True)
    return issues


def forecast_issues(
    code: str,
    language: str = "python",
    *,
    history: Sequence[HistoricalSnapshot] = (),
    velocity: Optional[TeamVelocity] = None,
    horizon_periods: int = 4,
) -> ForecastReport:
    """Forecast future analysis findings and proactive recommendations."""
    if horizon_periods < 1 or horizon_periods > 24:
        raise ValueError("horizon_periods must be between 1 and 24.")

    current = _compute_current_metrics(code, language)
    trend = _build_trend(history, current)
    velocity_factor = _compute_velocity_factor(velocity)
    fix_relief = max(0.0, velocity.fix_rate_per_period) if velocity is not None else 0.0

    # Derive error/warning shares from current state (or history if current is clean).
    base_total = current.findings_total
    if base_total > 0:
        err_share = current.errors / base_total
        warn_share = current.warnings / base_total
    elif history:
        hist_total = sum(h.findings_total for h in history)
        err_share = sum(h.errors for h in history) / hist_total if hist_total else 0.2
        warn_share = sum(h.warnings for h in history) / hist_total if hist_total else 0.5
    else:
        err_share, warn_share = 0.2, 0.5

    # Spread grows smoothly with horizon and lower R² confidence.
    uncertainty_base = max(0.5, (1.0 - trend.r_squared) * max(1.0, base_total * 0.25))

    projections: list[PeriodProjection] = []
    for step in range(1, horizon_periods + 1):
        drift = trend.slope_per_period * velocity_factor - fix_relief
        raw_pred = max(0.0, base_total + drift * step)
        spread = uncertainty_base * math.sqrt(step)
        lower = round(max(0.0, raw_pred - spread), 2)
        upper = round(raw_pred + spread, 2)
        pred = round(raw_pred, 2)
        proj_risk_score = _clamp(
            pred * 6.0 + (pred * err_share) * 14.0 + current.marker_count * 2.0,
            0.0,
            100.0,
        )
        projections.append(
            PeriodProjection(
                period_index=step,
                label=f"T+{step}",
                predicted_findings=pred,
                predicted_errors=round(pred * err_share, 2),
                predicted_warnings=round(pred * warn_share, 2),
                lower_bound=lower,
                upper_bound=upper,
                risk_level=_risk_level_from_score(proj_risk_score),
            )
        )

    predicted_issues = _build_predicted_issues(current, history, velocity, trend, projections)

    recommendations: list[str] = []
    for issue in predicted_issues:
        if issue.recommendation not in recommendations:
            recommendations.append(issue.recommendation)
    if not recommendations:
        recommendations.append(
            "Current code and trends look healthy; keep automated checks and reviews enabled."
        )

    final_proj = projections[-1]
    peak_risk_score = max(current.risk_score, final_proj.predicted_findings * 6.0 + final_proj.predicted_errors * 14.0)
    overall_risk = _risk_level_from_score(peak_risk_score)

    summary = (
        f"Forecast over {horizon_periods} period(s) for {current.language}: "
        f"trend is {trend.direction} ({trend.slope_per_period:+.2f}/period, {trend.confidence} confidence), "
        f"projected findings move from {current.findings_total} to {final_proj.predicted_findings:.1f} "
        f"(overall risk: {overall_risk})."
    )

    return ForecastReport(
        language=current.language,
        horizon_periods=horizon_periods,
        current=current,
        trend=trend,
        velocity_factor=velocity_factor,
        overall_risk=overall_risk,
        projections=tuple(projections),
        predicted_issues=tuple(predicted_issues),
        recommendations=tuple(recommendations),
        summary=summary,
        metadata={
            "provider": "local-forecasting-engine",
            "history_points": len(history),
            "velocity_provided": velocity is not None,
            "horizon_periods": horizon_periods,
        },
    )
