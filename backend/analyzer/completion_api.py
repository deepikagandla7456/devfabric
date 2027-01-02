"""HTTP endpoint for context-aware code block completion suggestions."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.completion import (
    CompletionKind,
    CompletionReport,
    ContextFileSnippet,
    generate_completions,
)

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class ContextFileInput(BaseModel):
    path: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., max_length=20_000)


class CompletionRequest(BaseModel):
    prefix: str = Field(..., description="Source code before the cursor")
    suffix: str = Field("", description="Optional source code after the cursor")
    language: Language = Field("python", description="Source language")
    file_path: str = Field("", max_length=200, description="Optional project-relative file path")
    context_files: list[ContextFileInput] = Field(
        default_factory=list,
        description="Optional snippets from related files for cross-file context",
    )
    max_suggestions: int = Field(3, ge=1, le=5)
    use_provider: bool = Field(
        True,
        description="Use configured OpenAI-compatible provider when available, with local fallback",
    )

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class ContextSummaryModel(BaseModel):
    language: str
    file_path: str
    cursor_line: int
    indent: str
    detected_symbols: list[str]
    detected_imports: list[str]
    detected_frameworks: list[str]


class CompletionSuggestionModel(BaseModel):
    id: str
    title: str
    code: str
    kind: CompletionKind
    confidence: float
    source: Literal["llm", "local-context"]
    description: str = ""


class CompletionResponse(BaseModel):
    language: str
    provider: str
    model: Optional[str] = None
    fallback_used: bool
    context: ContextSummaryModel
    suggestions: list[CompletionSuggestionModel]
    metadata: dict[str, Any]


def _to_response(report: CompletionReport) -> CompletionResponse:
    return CompletionResponse(
        language=report.language,
        provider=report.provider,
        model=report.model,
        fallback_used=report.fallback_used,
        context=ContextSummaryModel(
            language=report.context.language,
            file_path=report.context.file_path,
            cursor_line=report.context.cursor_line,
            indent=report.context.indent,
            detected_symbols=list(report.context.detected_symbols),
            detected_imports=list(report.context.detected_imports),
            detected_frameworks=list(report.context.detected_frameworks),
        ),
        suggestions=[
            CompletionSuggestionModel(
                id=item.id,
                title=item.title,
                code=item.code,
                kind=item.kind,
                confidence=item.confidence,
                source=item.source,
                description=item.description,
            )
            for item in report.suggestions
        ],
        metadata=dict(report.metadata),
    )


def create_completion_router(
    *,
    max_code_length: int,
    max_context_files: int = 10,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the code completion router with limits and auth/rate-limit dependencies."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/complete", response_model=CompletionResponse)
    def complete_endpoint(request: CompletionRequest) -> CompletionResponse:
        """Suggest context-aware code blocks around the cursor."""
        if not request.prefix.strip():
            raise HTTPException(status_code=422, detail="Prefix code must not be empty.")
        if len(request.prefix) + len(request.suffix) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Combined prefix and suffix exceed {max_code_length} characters.",
            )
        if len(request.context_files) > max_context_files:
            raise HTTPException(
                status_code=422,
                detail=f"At most {max_context_files} context files can be provided.",
            )

        snippets = [
            ContextFileSnippet(path=item.path, content=item.content)
            for item in request.context_files
        ]
        report = generate_completions(
            request.prefix,
            request.suffix,
            language=request.language,
            file_path=request.file_path,
            context_files=snippets,
            max_suggestions=request.max_suggestions,
            use_provider=request.use_provider,
        )
        return _to_response(report)

    return router
