"""HTTP endpoints for analysis result explainability."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.explainability import (
    analyze_with_explanations,
    list_rule_explanations,
)
from backend.analyzer.registry import RuleRegistry
from backend.analyzer.rules import default_registry

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class CodeEvidenceResponse(BaseModel):
    line: Optional[int] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    snippet: str = ""
    highlighted_line: str = ""
    matched_pattern: str = ""


class FindingExplanationResponse(BaseModel):
    rule_id: str
    category: str
    summary: str
    reasoning: str
    impact: str
    remediation: str
    confidence: float
    evidence: CodeEvidenceResponse
    references: list[str] = Field(default_factory=list)


class ExplainedFindingResponse(BaseModel):
    rule_id: str
    severity: Literal["info", "warning", "error"]
    message: str
    line: Optional[int] = None
    suggestion: str = ""
    explanation: FindingExplanationResponse


class ExplainAnalysisRequest(BaseModel):
    code: str = Field(..., description="Source code to analyze with explanations")
    language: Language = Field("python", description="Programming language of the source code")
    disabled_rules: list[str] = Field(default_factory=list, description="Rule IDs to skip")
    context_lines: int = Field(2, ge=0, le=10, description="Source context lines around each finding")

    @field_validator("code")
    @classmethod
    def _code_not_empty(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("code must not be empty")
        return value


class ExplainAnalysisResponse(BaseModel):
    findings: list[ExplainedFindingResponse]
    count: int
    language: str
    summary: dict[str, Any]


def create_explainability_router(
    *,
    registry: Optional[RuleRegistry] = None,
    max_code_length: int = 100_000,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Create the FastAPI router exposing explainable analysis endpoints."""
    router = APIRouter(
        prefix="/api/analyze/explain",
        tags=["explainability"],
        dependencies=list(dependencies),
    )

    @router.post("", response_model=ExplainAnalysisResponse)
    async def explain_analysis(request: ExplainAnalysisRequest) -> ExplainAnalysisResponse:
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=413,
                detail=f"Code exceeds maximum allowed length of {max_code_length} characters.",
            )
        explained, summary = analyze_with_explanations(
            request.code,
            request.language,
            registry=registry or default_registry,
            disabled_rules=request.disabled_rules,
            context_lines=request.context_lines,
        )
        return ExplainAnalysisResponse(
            findings=[ExplainedFindingResponse(**item.to_dict()) for item in explained],
            count=len(explained),
            language=request.language,
            summary=summary,
        )

    @router.get("/rules")
    async def get_explanation_rules() -> dict[str, Any]:
        rules = list_rule_explanations()
        return {"rules": rules, "count": len(rules)}

    return router
