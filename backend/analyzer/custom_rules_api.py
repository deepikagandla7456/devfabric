"""HTTP endpoint that runs custom analysis rules on submitted code."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.custom_rules import RuleFormatError, parse_rules
from backend.analyzer.registry import RuleRegistry
from backend.analyzer.rules import BUILTIN_RULES

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class CustomRulesRequest(BaseModel):
    """Source code and the rules to check it with."""

    code: str = Field(..., description="Source code to analyze")
    language: Language = Field("python", description="Language of the source code")
    rules: dict[str, Any] = Field(..., description="Content of a rule file, see docs/custom-rules.md")
    include_builtin: bool = Field(False, description="Also run the built-in rules")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class CustomRuleFinding(BaseModel):
    """One place where a rule matched."""

    rule_id: str
    severity: str = Field(..., description="info, warning, or error")
    message: str
    line: Optional[int] = Field(None, description="1-indexed line, or null for the whole file")
    suggestion: str = ""


class CustomRulesResponse(BaseModel):
    """Findings of the custom rules, in the order of the rules."""

    findings: list[CustomRuleFinding]
    count: int = Field(..., description="Number of findings")
    rules_checked: int = Field(..., description="Number of rules that apply to the language")


def create_custom_rules_router(
    *, max_code_length: int, dependencies: Sequence[Depends] = ()
) -> APIRouter:
    """Build the router. The app passes its own code limit, rate limit and API key check."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/custom-rules", response_model=CustomRulesResponse)
    def check_custom_rules(request: CustomRulesRequest) -> CustomRulesResponse:
        """Check source code with rules that the request defines."""
        if not request.code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422, detail=f"Code exceeds the maximum of {max_code_length} characters."
            )
        try:
            custom_rules = parse_rules(request.rules)
        except RuleFormatError as exc:
            raise HTTPException(
                status_code=422,
                detail=[
                    {"loc": ["body", "rules"], "path": problem.path, "msg": problem.message}
                    for problem in exc.problems
                ],
            ) from exc

        registry = RuleRegistry([*(BUILTIN_RULES if request.include_builtin else ()), *custom_rules])
        findings = registry.run(request.code, request.language)
        return CustomRulesResponse(
            findings=[
                CustomRuleFinding(
                    rule_id=finding.rule_id,
                    severity=finding.severity,
                    message=finding.message,
                    line=finding.line,
                    suggestion=finding.suggestion,
                )
                for finding in findings
            ],
            count=len(findings),
            rules_checked=len(registry.list_rules(language=request.language)),
        )

    return router
