"""HTTP endpoint that checks source files against standards and a team's policy."""

from __future__ import annotations

from typing import Callable, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field

from backend.compliance import (
    SCOPE_NOTE,
    ComplianceReport,
    Coverage,
    Policy,
    ReportStatus,
    RequirementStatus,
    SourceFile,
    check_compliance,
    render_markdown,
)


class ComplianceFile(BaseModel):
    path: str = Field(..., description="Project-relative path. The extension decides the language")
    content: str = Field(..., description="Source code")


class ComplianceRequest(BaseModel):
    files: list[ComplianceFile] = Field(..., min_length=1, description="Source files to check")
    policy: Policy = Field(default_factory=Policy, description="See docs/compliance.md")
    include_markdown: bool = Field(False, description="Also return the report as Markdown")


class FileReport(BaseModel):
    path: str
    language: Optional[str] = None
    coverage: Coverage
    reason: str = Field("", description="Why the file wasn't fully checked")


class FindingReport(BaseModel):
    path: str
    line: Optional[int] = None
    rule_id: str
    severity: str = Field(..., description="info, warning, or error")
    message: str
    suggestion: str
    requirements: list[str] = Field(..., description="Requirements that the finding belongs to")
    accepted_reason: Optional[str] = Field(None, description="Reason of the policy exception, if there is one")


class RequirementReport(BaseModel):
    id: str
    title: str
    status: RequirementStatus
    findings: int = Field(..., description="Number of open findings")
    accepted: int = Field(..., description="Number of findings that the policy accepts")
    rules: list[str] = Field(..., description="Rules that check this requirement")
    unchecked_files: list[str] = Field(..., description="Files that no rule of this requirement could check")
    note: str = Field("", description="What the rules can't see")


class FrameworkReport(BaseModel):
    id: str
    name: str
    url: str
    requirements: list[RequirementReport]


class ComplianceResponse(BaseModel):
    status: ReportStatus
    policy: str = Field(..., description="Name of the policy")
    fail_on: str = Field(..., description="Lowest severity that makes the check fail")
    scope: str = Field(..., description="What the report doesn't show")
    frameworks: list[FrameworkReport]
    findings: list[FindingReport]
    files: list[FileReport]
    markdown: Optional[str] = None


def _to_response(report: ComplianceReport, include_markdown: bool) -> ComplianceResponse:
    return ComplianceResponse(
        status=report.status,
        policy=report.policy.name,
        fail_on=report.policy.fail_on,
        scope=SCOPE_NOTE,
        frameworks=[
            FrameworkReport(
                id=result.framework.id,
                name=result.framework.name,
                url=result.framework.url,
                requirements=[
                    RequirementReport(
                        id=item.requirement.id,
                        title=item.requirement.title,
                        status=item.status,
                        findings=item.findings,
                        accepted=item.accepted,
                        rules=list(item.requirement.rules),
                        unchecked_files=list(item.unchecked_files),
                        note=item.requirement.note,
                    )
                    for item in result.requirements
                ],
            )
            for result in report.frameworks
        ],
        findings=[
            FindingReport(
                path=item.path,
                line=item.finding.line,
                rule_id=item.finding.rule_id,
                severity=item.finding.severity,
                message=item.finding.message,
                suggestion=item.finding.suggestion,
                requirements=list(item.requirements),
                accepted_reason=item.accepted_reason,
            )
            for item in report.findings
        ],
        files=[
            FileReport(path=item.path, language=item.language, coverage=item.coverage, reason=item.reason)
            for item in report.files
        ],
        markdown=render_markdown(report) if include_markdown else None,
    )


def create_compliance_router(
    *,
    normalize_path: Callable[[str], str],
    max_files: int,
    max_file_length: int,
    max_total_length: int,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the router. The app passes its own project limits, rate limit and API key check."""
    router = APIRouter(dependencies=list(dependencies))

    def reject(message: str) -> HTTPException:
        return HTTPException(status_code=422, detail=message)

    @router.post("/api/ai/compliance", response_model=ComplianceResponse)
    def check(request: ComplianceRequest) -> ComplianceResponse:
        """Check source files against OWASP Top 10, PCI DSS and your own policy."""
        if len(request.files) > max_files:
            raise reject(f"At most {max_files} files can be checked at once.")
        files: list[SourceFile] = []
        for item in request.files:
            try:
                path = normalize_path(item.path)
            except ValueError as exc:
                raise reject(str(exc)) from exc
            if len(item.content) > max_file_length:
                raise reject(f"{path} exceeds the maximum of {max_file_length} characters.")
            files.append(SourceFile(path, item.content))
        if len({item.path for item in files}) != len(files):
            raise reject("File paths must be unique.")
        if sum(len(item.content) for item in files) > max_total_length:
            raise reject(f"The files exceed the maximum of {max_total_length} characters in total.")
        return _to_response(check_compliance(files, request.policy), request.include_markdown)

    return router
