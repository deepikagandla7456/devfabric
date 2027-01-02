"""HTTP endpoint for multi-modal code analysis."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.multimodal import (
    AlignmentStatus,
    CommitRecord,
    InsightSeverity,
    ModalityName,
    MultiModalAnalysisReport,
    analyze_multimodal,
)

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]

DEFAULT_MAX_DOC_LENGTH = 50_000
DEFAULT_MAX_COMMITS = 100


class CommitMessageInput(BaseModel):
    """Structured commit entry for multi-modal analysis."""

    message: str = Field(..., min_length=1, description="Commit message subject/body")
    sha: str = Field("", description="Optional commit SHA")
    author: str = Field("", description="Optional commit author")
    date: str = Field("", description="Optional commit date/timestamp")


class MultiModalAnalysisRequest(BaseModel):
    """Combined input across code, documentation, and commit history."""

    code: str = Field(..., description="Source code to analyze (comments are extracted automatically)")
    language: Language = Field("python", description="Source language")
    documentation: str = Field("", description="Optional external documentation (e.g., README or Markdown spec)")
    commit_messages: list[CommitMessageInput | str] = Field(
        default_factory=list,
        description="Optional commit messages as strings or structured objects",
    )
    query: str = Field("", description="Optional focus query for analysis")
    include_rule_findings: bool = Field(True, description="Include built-in static analyzer findings")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class SymbolInfoModel(BaseModel):
    name: str
    kind: Literal["function", "method", "class"]
    line: int
    has_docstring: bool
    is_public: bool
    is_async: bool
    params: list[str]
    docstring_preview: str


class FindingModel(BaseModel):
    rule_id: str
    severity: str
    message: str
    line: Optional[int] = None
    suggestion: str = ""


class CodeModalityModel(BaseModel):
    language: str
    total_lines: int
    code_lines: int
    blank_lines: int
    syntax_error: Optional[str] = None
    symbols: list[SymbolInfoModel]
    imports: list[str]
    findings: list[FindingModel]
    findings_by_severity: dict[str, int]


class CommentItemModel(BaseModel):
    line: int
    text: str
    kind: Literal["line", "block"]
    markers: list[str]


class CommentsModalityModel(BaseModel):
    total_comments: int
    comment_lines: int
    comment_ratio: float
    marker_counts: dict[str, int]
    items: list[CommentItemModel]


class DocumentationModalityModel(BaseModel):
    external_doc_present: bool
    external_doc_length: int
    headings: list[str]
    documented_symbols: list[str]
    undocumented_public_symbols: list[str]
    referenced_identifiers: list[str]
    unmatched_references: list[str]
    coverage_ratio: float


class CommitSummaryModel(BaseModel):
    sha: str
    author: str
    date: str
    subject: str
    commit_type: str
    scope: str
    breaking: bool
    issue_refs: list[str]
    mentioned_symbols: list[str]


class CommitHistoryModalityModel(BaseModel):
    commit_count: int
    type_counts: dict[str, int]
    breaking_changes: int
    fix_commits: int
    security_commits: int
    doc_commits: int
    issue_refs: list[str]
    mentioned_symbols: list[str]
    themes: list[str]
    commits: list[CommitSummaryModel]


class CrossModalInsightModel(BaseModel):
    category: str
    severity: InsightSeverity
    title: str
    message: str
    modalities: list[ModalityName]
    symbols: list[str]
    lines: list[int]
    suggestion: str


class MultiModalScoresModel(BaseModel):
    code_health: int
    comment_health: int
    documentation_coverage: int
    history_stability: int
    overall_score: int


class MultiModalAnalysisResponse(BaseModel):
    language: str
    alignment_status: AlignmentStatus
    summary: str
    modalities_present: list[ModalityName]
    scores: MultiModalScoresModel
    code: CodeModalityModel
    comments: CommentsModalityModel
    documentation: DocumentationModalityModel
    commit_history: CommitHistoryModalityModel
    insights: list[CrossModalInsightModel]
    metadata: dict[str, Any]


def _to_response(report: MultiModalAnalysisReport) -> MultiModalAnalysisResponse:
    return MultiModalAnalysisResponse(
        language=report.language,
        alignment_status=report.alignment_status,
        summary=report.summary,
        modalities_present=list(report.modalities_present),
        scores=MultiModalScoresModel(
            code_health=report.scores.code_health,
            comment_health=report.scores.comment_health,
            documentation_coverage=report.scores.documentation_coverage,
            history_stability=report.scores.history_stability,
            overall_score=report.scores.overall_score,
        ),
        code=CodeModalityModel(
            language=report.code.language,
            total_lines=report.code.total_lines,
            code_lines=report.code.code_lines,
            blank_lines=report.code.blank_lines,
            syntax_error=report.code.syntax_error,
            symbols=[
                SymbolInfoModel(
                    name=sym.name,
                    kind=sym.kind,
                    line=sym.line,
                    has_docstring=sym.has_docstring,
                    is_public=sym.is_public,
                    is_async=sym.is_async,
                    params=list(sym.params),
                    docstring_preview=sym.docstring_preview,
                )
                for sym in report.code.symbols
            ],
            imports=list(report.code.imports),
            findings=[
                FindingModel(
                    rule_id=f.rule_id,
                    severity=f.severity,
                    message=f.message,
                    line=f.line,
                    suggestion=f.suggestion,
                )
                for f in report.code.findings
            ],
            findings_by_severity=dict(report.code.findings_by_severity),
        ),
        comments=CommentsModalityModel(
            total_comments=report.comments.total_comments,
            comment_lines=report.comments.comment_lines,
            comment_ratio=report.comments.comment_ratio,
            marker_counts=dict(report.comments.marker_counts),
            items=[
                CommentItemModel(
                    line=item.line,
                    text=item.text,
                    kind=item.kind,
                    markers=list(item.markers),
                )
                for item in report.comments.items
            ],
        ),
        documentation=DocumentationModalityModel(
            external_doc_present=report.documentation.external_doc_present,
            external_doc_length=report.documentation.external_doc_length,
            headings=list(report.documentation.headings),
            documented_symbols=list(report.documentation.documented_symbols),
            undocumented_public_symbols=list(report.documentation.undocumented_public_symbols),
            referenced_identifiers=list(report.documentation.referenced_identifiers),
            unmatched_references=list(report.documentation.unmatched_references),
            coverage_ratio=report.documentation.coverage_ratio,
        ),
        commit_history=CommitHistoryModalityModel(
            commit_count=report.commit_history.commit_count,
            type_counts=dict(report.commit_history.type_counts),
            breaking_changes=report.commit_history.breaking_changes,
            fix_commits=report.commit_history.fix_commits,
            security_commits=report.commit_history.security_commits,
            doc_commits=report.commit_history.doc_commits,
            issue_refs=list(report.commit_history.issue_refs),
            mentioned_symbols=list(report.commit_history.mentioned_symbols),
            themes=list(report.commit_history.themes),
            commits=[
                CommitSummaryModel(
                    sha=c.sha,
                    author=c.author,
                    date=c.date,
                    subject=c.subject,
                    commit_type=c.commit_type,
                    scope=c.scope,
                    breaking=c.breaking,
                    issue_refs=list(c.issue_refs),
                    mentioned_symbols=list(c.mentioned_symbols),
                )
                for c in report.commit_history.commits
            ],
        ),
        insights=[
            CrossModalInsightModel(
                category=item.category,
                severity=item.severity,
                title=item.title,
                message=item.message,
                modalities=list(item.modalities),
                symbols=list(item.symbols),
                lines=list(item.lines),
                suggestion=item.suggestion,
            )
            for item in report.insights
        ],
        metadata=dict(report.metadata),
    )


def create_multimodal_router(
    *,
    max_code_length: int,
    max_doc_length: int = DEFAULT_MAX_DOC_LENGTH,
    max_commits: int = DEFAULT_MAX_COMMITS,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the router. The app passes its own limits, rate limit, and API key check."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/analyze-multimodal", response_model=MultiModalAnalysisResponse)
    def analyze_multimodal_endpoint(
        request: MultiModalAnalysisRequest,
    ) -> MultiModalAnalysisResponse:
        """Analyze code, comments, documentation, and commit history together."""
        if not request.code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code exceeds the maximum of {max_code_length} characters.",
            )
        if len(request.documentation) > max_doc_length:
            raise HTTPException(
                status_code=422,
                detail=f"Documentation exceeds the maximum of {max_doc_length} characters.",
            )
        if len(request.commit_messages) > max_commits:
            raise HTTPException(
                status_code=422,
                detail=f"At most {max_commits} commit messages can be analyzed at once.",
            )

        commits: list[CommitRecord | str] = []
        for entry in request.commit_messages:
            if isinstance(entry, CommitMessageInput):
                commits.append(
                    CommitRecord(
                        message=entry.message,
                        sha=entry.sha,
                        author=entry.author,
                        date=entry.date,
                    )
                )
            else:
                commits.append(entry)

        report = analyze_multimodal(
            request.code,
            request.language,
            documentation=request.documentation,
            commit_messages=commits,
            query=request.query,
            include_rule_findings=request.include_rule_findings,
        )
        return _to_response(report)

    return router
