"""HTTP endpoint for deterministic code quality scoring."""

from __future__ import annotations

from typing import Any, Literal, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.quality_score import Grade, score_code_quality

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class QualityScoreRequest(BaseModel):
    code: str = Field(..., description="Source code to score")
    language: Language = Field("python", description="Source language")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class DimensionScoreModel(BaseModel):
    name: str
    score: int
    weight: float
    grade: Grade
    notes: str


class QualityScoreResponse(BaseModel):
    language: str
    overall_score: int
    grade: Grade
    lines_of_code: int
    finding_count: int
    dimensions: list[DimensionScoreModel]
    recommendations: list[str]
    summary: str


def create_quality_score_router(
    *,
    max_code_length: int,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the code quality scoring router."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/quality-score", response_model=QualityScoreResponse)
    def quality_score_endpoint(request: QualityScoreRequest) -> QualityScoreResponse:
        if not request.code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code exceeds maximum length of {max_code_length} characters.",
            )
        report = score_code_quality(request.code, request.language)
        return QualityScoreResponse(
            language=report.language,
            overall_score=report.overall_score,
            grade=report.grade,
            lines_of_code=report.lines_of_code,
            finding_count=report.finding_count,
            dimensions=[
                DimensionScoreModel(
                    name=d.name,
                    score=d.score,
                    weight=d.weight,
                    grade=d.grade,
                    notes=d.notes,
                )
                for d in report.dimensions
            ],
            recommendations=list(report.recommendations),
            summary=report.summary,
        )

    return router
