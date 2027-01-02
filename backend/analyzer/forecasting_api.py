"""HTTP endpoint for analysis result forecasting."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.forecasting import (
    ConfidenceLevel,
    ForecastReport,
    HistoricalSnapshot,
    RiskLevel,
    TeamVelocity,
    TrendDirection,
    forecast_issues,
)

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class HistoricalSnapshotInput(BaseModel):
    period: str = Field(..., min_length=1, max_length=64, description="Period label, e.g. '2026-W50'")
    findings_total: int = Field(..., ge=0)
    errors: int = Field(0, ge=0)
    warnings: int = Field(0, ge=0)
    lines_of_code: int = Field(0, ge=0)
    rule_counts: dict[str, int] = Field(default_factory=dict)


class TeamVelocityInput(BaseModel):
    commits_per_period: float = Field(10.0, ge=0.0)
    avg_files_changed_per_commit: float = Field(2.0, ge=0.0)
    fix_rate_per_period: float = Field(0.0, ge=0.0)
    review_coverage: float = Field(0.8, ge=0.0, le=1.0)
    contributors: int = Field(1, ge=1)


class ForecastRequest(BaseModel):
    code: str = Field(..., description="Current source code to analyze and forecast from")
    language: Language = Field("python", description="Source language")
    history: list[HistoricalSnapshotInput] = Field(
        default_factory=list,
        description="Optional historical snapshots ordered oldest to newest",
    )
    velocity: Optional[TeamVelocityInput] = Field(
        None, description="Optional team delivery velocity metrics"
    )
    horizon_periods: int = Field(4, ge=1, le=24, description="Number of future periods to forecast")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class CurrentCodeMetricsModel(BaseModel):
    language: str
    lines_of_code: int
    findings_total: int
    errors: int
    warnings: int
    info: int
    branch_count: int
    marker_count: int
    risk_score: int
    top_rules: list[str]


class TrendSummaryModel(BaseModel):
    direction: TrendDirection
    slope_per_period: float
    r_squared: float
    confidence: ConfidenceLevel
    data_points: int


class PeriodProjectionModel(BaseModel):
    period_index: int
    label: str
    predicted_findings: float
    predicted_errors: float
    predicted_warnings: float
    lower_bound: float
    upper_bound: float
    risk_level: RiskLevel


class PredictedIssueModel(BaseModel):
    category: str
    likelihood: float
    risk_level: RiskLevel
    title: str
    evidence: str
    recommendation: str


class ForecastResponse(BaseModel):
    language: str
    horizon_periods: int
    current: CurrentCodeMetricsModel
    trend: TrendSummaryModel
    velocity_factor: float
    overall_risk: RiskLevel
    projections: list[PeriodProjectionModel]
    predicted_issues: list[PredictedIssueModel]
    recommendations: list[str]
    summary: str
    metadata: dict[str, Any]


def _to_response(report: ForecastReport) -> ForecastResponse:
    return ForecastResponse(
        language=report.language,
        horizon_periods=report.horizon_periods,
        current=CurrentCodeMetricsModel(
            language=report.current.language,
            lines_of_code=report.current.lines_of_code,
            findings_total=report.current.findings_total,
            errors=report.current.errors,
            warnings=report.current.warnings,
            info=report.current.info,
            branch_count=report.current.branch_count,
            marker_count=report.current.marker_count,
            risk_score=report.current.risk_score,
            top_rules=list(report.current.top_rules),
        ),
        trend=TrendSummaryModel(
            direction=report.trend.direction,
            slope_per_period=report.trend.slope_per_period,
            r_squared=report.trend.r_squared,
            confidence=report.trend.confidence,
            data_points=report.trend.data_points,
        ),
        velocity_factor=report.velocity_factor,
        overall_risk=report.overall_risk,
        projections=[
            PeriodProjectionModel(
                period_index=p.period_index,
                label=p.label,
                predicted_findings=p.predicted_findings,
                predicted_errors=p.predicted_errors,
                predicted_warnings=p.predicted_warnings,
                lower_bound=p.lower_bound,
                upper_bound=p.upper_bound,
                risk_level=p.risk_level,
            )
            for p in report.projections
        ],
        predicted_issues=[
            PredictedIssueModel(
                category=item.category,
                likelihood=item.likelihood,
                risk_level=item.risk_level,
                title=item.title,
                evidence=item.evidence,
                recommendation=item.recommendation,
            )
            for item in report.predicted_issues
        ],
        recommendations=list(report.recommendations),
        summary=report.summary,
        metadata=dict(report.metadata),
    )


def create_forecasting_router(
    *,
    max_code_length: int,
    max_history: int = 100,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the forecasting router with limits and auth/rate-limit dependencies."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/forecast", response_model=ForecastResponse)
    def forecast_endpoint(request: ForecastRequest) -> ForecastResponse:
        """Predict future analysis issues from code state, history, and team velocity."""
        if not request.code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code exceeds the maximum of {max_code_length} characters.",
            )
        if len(request.history) > max_history:
            raise HTTPException(
                status_code=422,
                detail=f"At most {max_history} historical snapshots can be provided.",
            )

        history = [
            HistoricalSnapshot(
                period=item.period,
                findings_total=item.findings_total,
                errors=item.errors,
                warnings=item.warnings,
                lines_of_code=item.lines_of_code,
                rule_counts=dict(item.rule_counts),
            )
            for item in request.history
        ]
        velocity = (
            TeamVelocity(
                commits_per_period=request.velocity.commits_per_period,
                avg_files_changed_per_commit=request.velocity.avg_files_changed_per_commit,
                fix_rate_per_period=request.velocity.fix_rate_per_period,
                review_coverage=request.velocity.review_coverage,
                contributors=request.velocity.contributors,
            )
            if request.velocity is not None
            else None
        )

        try:
            report = forecast_issues(
                request.code,
                request.language,
                history=history,
                velocity=velocity,
                horizon_periods=request.horizon_periods,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return _to_response(report)

    return router
