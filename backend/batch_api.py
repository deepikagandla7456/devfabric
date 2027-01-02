"""HTTP endpoint for batch multi-file analysis."""

from __future__ import annotations

from typing import Any, Callable, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field

from backend.batch import BatchFileInput, BatchOperation, run_batch_analysis


class BatchFilePayload(BaseModel):
    """Single file item in a batch analysis request."""

    filename: str = Field(..., min_length=1, max_length=200)
    code: str = Field(..., description="File source code")
    language: Optional[str] = Field(None, description="Optional explicit language override")
    context: str = Field("", max_length=1000)
    framework: Optional[str] = Field(None, description="Optional test framework for generate-tests")


class BatchAnalysisRequest(BaseModel):
    """Request payload containing multiple files to analyze together."""

    operation: BatchOperation = "explain"
    files: list[BatchFilePayload] = Field(..., min_length=1, max_length=20)


class BatchFileOutcome(BaseModel):
    """Per-file result in a batch response."""

    filename: str
    language: Optional[str] = None
    status: str
    error: str = ""
    analysis: str = ""
    suggestions: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    tests: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class BatchAnalysisResponse(BaseModel):
    """Combined summary report for a batch analysis request."""

    operation: BatchOperation
    total_files: int
    succeeded: int
    failed: int
    total_issues: int
    total_tests: int
    languages: dict[str, int]
    results: list[BatchFileOutcome]


def create_batch_router(
    *,
    max_files: int,
    max_file_length: int,
    max_total_length: int,
    supported_languages: Sequence[str],
    normalize_path: Optional[Callable[[str], str]] = None,
    explain_fn: Optional[Callable[..., tuple[str, list[str], dict[str, Any]]]] = None,
    debug_fn: Optional[Callable[..., tuple[list[Any], dict[str, Any]]]] = None,
    generate_tests_fn: Optional[Callable[..., tuple[list[str], dict[str, Any]]]] = None,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the batch analysis router using the app's analyzers and limits."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/batch", response_model=BatchAnalysisResponse)
    def batch_analyze(request: BatchAnalysisRequest) -> BatchAnalysisResponse:
        """Analyze multiple files and return a combined summary report."""
        if len(request.files) > max_files:
            raise HTTPException(
                status_code=422,
                detail=f"Batch contains {len(request.files)} files; maximum allowed is {max_files}.",
            )
        try:
            report = run_batch_analysis(
                [
                    BatchFileInput(
                        filename=item.filename,
                        code=item.code,
                        language=item.language,
                        context=item.context,
                        framework=item.framework,
                    )
                    for item in request.files
                ],
                operation=request.operation,
                max_file_length=max_file_length,
                max_total_length=max_total_length,
                supported_languages=supported_languages,
                normalize_path=normalize_path,
                explain_fn=explain_fn,
                debug_fn=debug_fn,
                generate_tests_fn=generate_tests_fn,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return BatchAnalysisResponse(
            operation=report.operation,
            total_files=report.total_files,
            succeeded=report.succeeded,
            failed=report.failed,
            total_issues=report.total_issues,
            total_tests=report.total_tests,
            languages=report.languages,
            results=[
                BatchFileOutcome(
                    filename=entry.filename,
                    language=entry.language,
                    status=entry.status,
                    error=entry.error,
                    analysis=entry.analysis,
                    suggestions=entry.suggestions,
                    issues=entry.issues,
                    tests=entry.tests,
                    metadata=entry.metadata,
                )
                for entry in report.results
            ],
        )

    return router
