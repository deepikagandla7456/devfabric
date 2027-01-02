"""HTTP endpoint for comparing two DevFabric analysis results or code snapshots."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.comparison import (
    ComparisonResult,
    ComparisonStatus,
    compare_code_snapshots,
    compare_findings,
)
from backend.analyzer.registry import Finding

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class FindingInputModel(BaseModel):
    rule_id: str = Field(..., min_length=1, max_length=128)
    severity: Literal["info", "warning", "error"] = "warning"
    message: str = Field(..., min_length=1, max_length=2000)
    line: Optional[int] = Field(None, ge=1)
    suggestion: str = ""


class CompareAnalysisRequest(BaseModel):
    baseline_code: Optional[str] = None
    target_code: Optional[str] = None
    baseline_findings: Optional[list[FindingInputModel]] = None
    target_findings: Optional[list[FindingInputModel]] = None
    language: Language = "python"
    exclude_rule_ids: list[str] = Field(default_factory=list)

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class CompareAnalysisResponse(BaseModel):
    status: ComparisonStatus
    baseline_count: int
    target_count: int
    net_delta: int
    unchanged_count: int
    added: list[FindingInputModel]
    resolved: list[FindingInputModel]
    severity_deltas: dict[str, int]
    summary: str


def _to_response(result: ComparisonResult) -> CompareAnalysisResponse:
    def _map(items: tuple[Finding, ...]) -> list[FindingInputModel]:
        return [
            FindingInputModel(
                rule_id=f.rule_id,
                severity=f.severity,
                message=f.message,
                line=f.line,
                suggestion=f.suggestion,
            )
            for f in items
        ]

    return CompareAnalysisResponse(
        status=result.status,
        baseline_count=result.baseline_count,
        target_count=result.target_count,
        net_delta=result.net_delta,
        unchanged_count=result.unchanged_count,
        added=_map(result.added),
        resolved=_map(result.resolved),
        severity_deltas=dict(result.severity_deltas),
        summary=result.summary,
    )


def create_comparison_router(
    *,
    max_code_length: int,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/compare", response_model=CompareAnalysisResponse)
    def compare_endpoint(request: CompareAnalysisRequest) -> CompareAnalysisResponse:
        if request.baseline_findings is not None and request.target_findings is not None:
            base = [Finding(**f.model_dump()) for f in request.baseline_findings]
            target = [Finding(**f.model_dump()) for f in request.target_findings]
            return _to_response(compare_findings(base, target))

        if request.baseline_code is None or request.target_code is None:
            raise HTTPException(
                status_code=422,
                detail="Provide either baseline_code & target_code or baseline_findings & target_findings.",
            )
        if len(request.baseline_code) > max_code_length or len(request.target_code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code snapshots must not exceed {max_code_length} characters.",
            )
        return _to_response(
            compare_code_snapshots(
                request.baseline_code,
                request.target_code,
                request.language,
                exclude_rule_ids=request.exclude_rule_ids or None,
            )
        )

    return router
