"""HTTP endpoints for Git version control analysis integration."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field

from backend.analyzer.vcs import (
    AnnotatedFinding,
    GitRefInfo,
    TrendDirection,
    VcsError,
    analyze_file_at_ref,
    analyze_file_history,
    compare_refs,
    list_refs,
)


class BlameInfoModel(BaseModel):
    sha: str
    short_sha: str
    author: str
    email: str
    date: str
    summary: str = ""


class GitRefModel(BaseModel):
    name: str
    kind: Literal["branch", "tag"]
    commit_sha: str
    date: str = ""


class AnnotatedFindingModel(BaseModel):
    rule_id: str
    severity: str
    message: str
    line: Optional[int] = None
    suggestion: str = ""
    blame: Optional[BlameInfoModel] = None


class CommitAnalysisPointModel(BaseModel):
    sha: str
    short_sha: str
    author: str
    date: str
    subject: str
    findings_total: int
    errors: int
    warnings: int
    info: int
    delta_from_previous: int
    rule_counts: dict[str, int]


class AnalyzeRefRequest(BaseModel):
    file_path: str = Field(..., min_length=1, description="Repository-relative path")
    ref: str = Field("HEAD", description="Commit SHA, branch name, or tag")
    language: Optional[str] = Field(None, description="Optional language override")
    include_blame: bool = Field(True, description="Attach git blame attribution per finding")


class AnalyzeRefResponse(BaseModel):
    file_path: str
    ref: str
    language: str
    count: int
    findings: list[AnnotatedFindingModel]


class HistoryRequest(BaseModel):
    file_path: str = Field(..., min_length=1, description="Repository-relative path")
    ref: str = Field("HEAD", description="Starting commit SHA, branch, or tag")
    language: Optional[str] = Field(None, description="Optional language override")
    max_commits: int = Field(20, ge=1, le=100)
    include_blame: bool = Field(True)


class HistoryResponse(BaseModel):
    file_path: str
    language: str
    ref: str
    commit_count: int
    trend: TrendDirection
    points: list[CommitAnalysisPointModel]
    latest_findings: list[AnnotatedFindingModel]
    refs: list[GitRefModel]


class CompareRefsRequest(BaseModel):
    file_path: str = Field(..., min_length=1, description="Repository-relative path")
    base_ref: str = Field(..., min_length=1, description="Base commit, branch, or tag")
    head_ref: str = Field("HEAD", min_length=1, description="Head commit, branch, or tag")
    language: Optional[str] = Field(None, description="Optional language override")
    include_blame: bool = Field(True)


class CompareRefsResponse(BaseModel):
    file_path: str
    language: str
    base_ref: str
    head_ref: str
    base_count: int
    head_count: int
    net_delta: int
    unchanged_count: int
    introduced: list[AnnotatedFindingModel]
    resolved: list[AnnotatedFindingModel]


def _ref_to_model(item: GitRefInfo) -> GitRefModel:
    return GitRefModel(
        name=item.name,
        kind=item.kind,
        commit_sha=item.commit_sha,
        date=item.date,
    )


def _finding_to_model(item: AnnotatedFinding) -> AnnotatedFindingModel:
    blame = (
        BlameInfoModel(
            sha=item.blame.sha,
            short_sha=item.blame.short_sha,
            author=item.blame.author,
            email=item.blame.email,
            date=item.blame.date,
            summary=item.blame.summary,
        )
        if item.blame is not None
        else None
    )
    return AnnotatedFindingModel(
        rule_id=item.rule_id,
        severity=item.severity,
        message=item.message,
        line=item.line,
        suggestion=item.suggestion,
        blame=blame,
    )


def create_vcs_router(
    *,
    repo_path: str | Path,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the read-only Git VCS analysis router bound to ``repo_path``."""
    router = APIRouter(dependencies=list(dependencies))
    resolved_repo = Path(repo_path).resolve()

    @router.get("/api/vcs/refs", response_model=list[GitRefModel])
    def get_refs() -> list[GitRefModel]:
        """List local branches and tags in the repository."""
        try:
            return [_ref_to_model(r) for r in list_refs(resolved_repo)]
        except VcsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/vcs/analyze-ref", response_model=AnalyzeRefResponse)
    def analyze_ref_endpoint(request: AnalyzeRefRequest) -> AnalyzeRefResponse:
        """Analyze a file at a specific commit, branch, or tag with optional blame."""
        try:
            lang, findings = analyze_file_at_ref(
                resolved_repo,
                request.file_path,
                ref=request.ref,
                language=request.language,
                include_blame=request.include_blame,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except VcsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return AnalyzeRefResponse(
            file_path=request.file_path,
            ref=request.ref,
            language=lang,
            count=len(findings),
            findings=[_finding_to_model(f) for f in findings],
        )

    @router.post("/api/vcs/history", response_model=HistoryResponse)
    def history_endpoint(request: HistoryRequest) -> HistoryResponse:
        """Track analysis findings for a file across commit history."""
        try:
            report = analyze_file_history(
                resolved_repo,
                request.file_path,
                ref=request.ref,
                language=request.language,
                max_commits=request.max_commits,
                include_blame=request.include_blame,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except VcsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return HistoryResponse(
            file_path=report.file_path,
            language=report.language,
            ref=report.ref,
            commit_count=report.commit_count,
            trend=report.trend,
            points=[
                CommitAnalysisPointModel(
                    sha=p.sha,
                    short_sha=p.short_sha,
                    author=p.author,
                    date=p.date,
                    subject=p.subject,
                    findings_total=p.findings_total,
                    errors=p.errors,
                    warnings=p.warnings,
                    info=p.info,
                    delta_from_previous=p.delta_from_previous,
                    rule_counts=dict(p.rule_counts),
                )
                for p in report.points
            ],
            latest_findings=[_finding_to_model(f) for f in report.latest_findings],
            refs=[_ref_to_model(r) for r in report.refs],
        )

    @router.post("/api/vcs/compare", response_model=CompareRefsResponse)
    def compare_endpoint(request: CompareRefsRequest) -> CompareRefsResponse:
        """Compare findings for a file between two commits, branches, or tags."""
        try:
            report = compare_refs(
                resolved_repo,
                request.file_path,
                request.base_ref,
                request.head_ref,
                language=request.language,
                include_blame=request.include_blame,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except VcsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return CompareRefsResponse(
            file_path=report.file_path,
            language=report.language,
            base_ref=report.base_ref,
            head_ref=report.head_ref,
            base_count=report.base_count,
            head_count=report.head_count,
            net_delta=report.net_delta,
            unchanged_count=report.unchanged_count,
            introduced=[_finding_to_model(f) for f in report.introduced],
            resolved=[_finding_to_model(f) for f in report.resolved],
        )

    return router
