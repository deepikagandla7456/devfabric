"""HTTP endpoints for the online ML feedback loop."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.ml_feedback import (
    FeedbackLabel,
    MLFeedbackLoop,
    PriorityTier,
    default_ml_feedback_loop,
)
from backend.analyzer.registry import Finding

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class FindingInput(BaseModel):
    rule_id: str = Field(..., min_length=1, max_length=128)
    severity: Literal["info", "warning", "error"] = "warning"
    message: str = Field(..., min_length=1, max_length=2000)
    line: Optional[int] = Field(None, ge=1)
    suggestion: str = ""


class MLFeedbackRequest(BaseModel):
    finding: FindingInput
    label: FeedbackLabel
    language: Language = "python"

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class MLFeedbackResponse(BaseModel):
    recorded: bool
    label: FeedbackLabel
    pre_update_probability: float
    retrained: bool
    model_version: int


class RetrainRequest(BaseModel):
    epochs: int = Field(5, ge=1, le=50)


class ScoreRequest(BaseModel):
    code: Optional[str] = Field(None, description="Source code to analyze and score")
    language: Language = "python"
    query: str = ""
    findings: Optional[list[FindingInput]] = Field(
        None, description="Optional pre-computed findings to score directly"
    )

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class ScoredFindingModel(BaseModel):
    rule_id: str
    severity: str
    message: str
    line: Optional[int] = None
    suggestion: str
    acceptance_probability: float
    priority: PriorityTier
    model_version: int


class ScoreResponse(BaseModel):
    model_version: int
    count: int
    findings: list[ScoredFindingModel]


def create_ml_feedback_router(
    *,
    max_code_length: int,
    loop: MLFeedbackLoop = default_ml_feedback_loop,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the ML feedback loop router with limits and auth/rate-limit dependencies."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ml/feedback", response_model=MLFeedbackResponse)
    def submit_ml_feedback(request: MLFeedbackRequest) -> MLFeedbackResponse:
        finding = Finding(
            rule_id=request.finding.rule_id,
            severity=request.finding.severity,
            message=request.finding.message,
            line=request.finding.line,
            suggestion=request.finding.suggestion,
        )
        pre_prob, retrained, version = loop.record_feedback(
            finding, request.label, language=request.language
        )
        return MLFeedbackResponse(
            recorded=True,
            label=request.label,
            pre_update_probability=pre_prob,
            retrained=retrained,
            model_version=version,
        )

    @router.post("/api/ml/retrain")
    def retrain_model(request: RetrainRequest = RetrainRequest()) -> dict[str, Any]:
        run = loop.retrain(epochs=request.epochs)
        return {
            "model_version": run.model_version,
            "examples_used": run.examples_used,
            "epochs": run.epochs,
            "accuracy": run.accuracy,
            "brier_score": run.brier_score,
            "timestamp": run.timestamp,
        }

    @router.post("/api/ml/score", response_model=ScoreResponse)
    def score_code_or_findings(request: ScoreRequest) -> ScoreResponse:
        if request.findings is not None:
            findings = [
                Finding(
                    rule_id=item.rule_id,
                    severity=item.severity,
                    message=item.message,
                    line=item.line,
                    suggestion=item.suggestion,
                )
                for item in request.findings
            ]
            scored = loop.score_findings(findings, language=request.language)
        else:
            if not request.code or not request.code.strip():
                raise HTTPException(
                    status_code=422, detail="Either non-empty 'code' or 'findings' is required."
                )
            if len(request.code) > max_code_length:
                raise HTTPException(
                    status_code=422,
                    detail=f"Code exceeds maximum length of {max_code_length} characters.",
                )
            scored = loop.analyze_and_score(
                request.code, request.language, query=request.query
            )

        version = scored[0].model_version if scored else loop.get_metrics().model_version
        return ScoreResponse(
            model_version=version,
            count=len(scored),
            findings=[
                ScoredFindingModel(
                    rule_id=item.rule_id,
                    severity=item.severity,
                    message=item.message,
                    line=item.line,
                    suggestion=item.suggestion,
                    acceptance_probability=item.acceptance_probability,
                    priority=item.priority,
                    model_version=item.model_version,
                )
                for item in scored
            ],
        )

    @router.get("/api/ml/metrics")
    def get_ml_metrics() -> dict[str, Any]:
        metrics = loop.get_metrics()
        return {
            "model_version": metrics.model_version,
            "total_examples": metrics.total_examples,
            "accepted_count": metrics.accepted_count,
            "rejected_count": metrics.rejected_count,
            "accuracy": metrics.accuracy,
            "precision": metrics.precision,
            "recall": metrics.recall,
            "brier_score": metrics.brier_score,
            "retrain_interval": metrics.retrain_interval,
            "training_runs": [
                {
                    "model_version": r.model_version,
                    "examples_used": r.examples_used,
                    "epochs": r.epochs,
                    "accuracy": r.accuracy,
                    "brier_score": r.brier_score,
                    "timestamp": r.timestamp,
                }
                for r in metrics.training_runs
            ],
            "top_positive_weights": [
                {"feature": k, "weight": v} for k, v in metrics.top_positive_weights
            ],
            "top_negative_weights": [
                {"feature": k, "weight": v} for k, v in metrics.top_negative_weights
            ],
        }

    @router.post("/api/ml/reset")
    def reset_ml_model() -> dict[str, Any]:
        loop.reset()
        return {"reset": True, "model_version": loop.get_metrics().model_version}

    return router
