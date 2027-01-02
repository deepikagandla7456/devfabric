"""HTTP endpoint for exporting analysis results in JSON, Markdown, HTML, and PDF."""

from __future__ import annotations

from typing import Any, Literal, Sequence

from fastapi import APIRouter
from fastapi.params import Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.exporters import ExportFormat, export_analysis_result


class ExportRequest(BaseModel):
    """Payload to render and download an analysis report."""

    format: ExportFormat = Field(..., description="One of: json, markdown, html, pdf")
    title: str = Field("DevFabric Analysis Report", max_length=120)
    operation: Literal["explain", "debug", "generate-tests", "analyze-project"] = "explain"
    language: str = Field("python", max_length=32)
    analysis: str = Field("", max_length=100_000)
    suggestions: list[str] = Field(default_factory=list, max_length=200)
    issues: list[str] = Field(default_factory=list, max_length=500)
    tests: list[str] = Field(default_factory=list, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)


def create_export_router(*, dependencies: Sequence[Depends] = ()) -> APIRouter:
    """Build the multi-format export router."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/export")
    def export_report(request: ExportRequest) -> Response:
        """Export an analysis result as JSON, Markdown, HTML, or PDF."""
        content, media_type, filename = export_analysis_result(
            request.format,
            title=request.title,
            operation=request.operation,
            language=request.language,
            analysis=request.analysis,
            suggestions=request.suggestions,
            issues=request.issues,
            tests=request.tests,
            metadata=request.metadata,
        )
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return router
