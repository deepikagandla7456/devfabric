"""HTTP endpoints for analysis result personalization and user feedback."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.personalization import (
    CodingStyleProfile,
    FeedbackAction,
    PersonalizedAnalysisResult,
    PersonalizedFinding,
    ProfileStore,
    QuoteStyle,
    RuleDisposition,
    SeverityLevel,
    UserProfile,
    Verbosity,
    analyze_with_personalization,
    default_profile_store,
)

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class FeedbackRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=128)
    rule_id: str = Field(..., min_length=1, max_length=128)
    action: FeedbackAction


class PreferencesUpdateRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=128)
    preferred_verbosity: Optional[Verbosity] = None
    min_severity: Optional[SeverityLevel] = None
    quote_style: Optional[QuoteStyle] = None
    prefer_type_hints: Optional[bool] = None
    prefer_docstrings: Optional[bool] = None
    max_suggestions: Optional[int] = Field(None, ge=1, le=200)
    muted_rules: Optional[list[str]] = None
    boosted_rules: Optional[list[str]] = None


class PersonalizedAnalyzeRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=128)
    code: str = Field(..., description="Source code to analyze")
    language: Language = Field("python", description="Source language")
    query: str = Field("", description="Optional analysis focus query")
    learn_style: bool = Field(True, description="Update inferred coding style from this sample")
    include_suppressed: bool = Field(False, description="Also return suppressed/filtered findings")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class RuleFeedbackStatsModel(BaseModel):
    accepted: int
    dismissed: int
    helpful: int
    not_helpful: int
    suppressed: bool
    auto_suppressed: bool
    weight: float
    disposition: RuleDisposition
    last_action: str
    updated_at: str


class StylePreferencesModel(BaseModel):
    preferred_verbosity: Verbosity
    min_severity: SeverityLevel
    quote_style: QuoteStyle
    prefer_type_hints: bool
    prefer_docstrings: bool
    max_suggestions: int
    muted_rules: list[str]
    boosted_rules: list[str]


class CodingStyleProfileModel(BaseModel):
    samples_observed: int
    quote_style: QuoteStyle
    indent_style: Literal["spaces", "tabs", "auto"]
    indent_width: int
    type_hint_ratio: float
    docstring_ratio: float
    semicolon_ratio: float
    avg_line_length: int


class UserProfileResponse(BaseModel):
    user_id: str
    preferences: StylePreferencesModel
    rule_stats: dict[str, RuleFeedbackStatsModel]
    detected_style: CodingStyleProfileModel
    total_feedback: int
    updated_at: str


class PersonalizedFindingModel(BaseModel):
    rule_id: str
    severity: str
    message: str
    line: Optional[int] = None
    suggestion: str
    score: float
    disposition: RuleDisposition
    suppressed: bool
    reason: str


class PersonalizedAnalyzeResponse(BaseModel):
    user_id: str
    findings: list[PersonalizedFindingModel]
    suppressed: list[PersonalizedFindingModel]
    total_input_findings: int
    returned_count: int
    suppressed_count: int
    detected_style: CodingStyleProfileModel
    summary: str


def _style_to_model(style: CodingStyleProfile) -> CodingStyleProfileModel:
    return CodingStyleProfileModel(
        samples_observed=style.samples_observed,
        quote_style=style.quote_style,
        indent_style=style.indent_style,
        indent_width=style.indent_width,
        type_hint_ratio=style.type_hint_ratio,
        docstring_ratio=style.docstring_ratio,
        semicolon_ratio=style.semicolon_ratio,
        avg_line_length=style.avg_line_length,
    )


def _profile_to_response(profile: UserProfile) -> UserProfileResponse:
    return UserProfileResponse(
        user_id=profile.user_id,
        preferences=StylePreferencesModel(
            preferred_verbosity=profile.preferences.preferred_verbosity,
            min_severity=profile.preferences.min_severity,
            quote_style=profile.preferences.quote_style,
            prefer_type_hints=profile.preferences.prefer_type_hints,
            prefer_docstrings=profile.preferences.prefer_docstrings,
            max_suggestions=profile.preferences.max_suggestions,
            muted_rules=sorted(profile.preferences.muted_rules),
            boosted_rules=sorted(profile.preferences.boosted_rules),
        ),
        rule_stats={
            rid: RuleFeedbackStatsModel(
                accepted=s.accepted,
                dismissed=s.dismissed,
                helpful=s.helpful,
                not_helpful=s.not_helpful,
                suppressed=s.suppressed,
                auto_suppressed=s.auto_suppressed,
                weight=s.weight,
                disposition=s.disposition,
                last_action=s.last_action,
                updated_at=s.updated_at,
            )
            for rid, s in sorted(profile.rule_stats.items())
        },
        detected_style=_style_to_model(profile.detected_style),
        total_feedback=profile.total_feedback,
        updated_at=profile.updated_at,
    )


def _finding_to_model(item: PersonalizedFinding) -> PersonalizedFindingModel:
    return PersonalizedFindingModel(
        rule_id=item.rule_id,
        severity=item.severity,
        message=item.message,
        line=item.line,
        suggestion=item.suggestion,
        score=item.score,
        disposition=item.disposition,
        suppressed=item.suppressed,
        reason=item.reason,
    )


def _result_to_response(result: PersonalizedAnalysisResult) -> PersonalizedAnalyzeResponse:
    return PersonalizedAnalyzeResponse(
        user_id=result.user_id,
        findings=[_finding_to_model(f) for f in result.findings],
        suppressed=[_finding_to_model(f) for f in result.suppressed],
        total_input_findings=result.total_input_findings,
        returned_count=result.returned_count,
        suppressed_count=result.suppressed_count,
        detected_style=_style_to_model(result.detected_style),
        summary=result.summary,
    )


def create_personalization_router(
    *,
    max_code_length: int,
    profile_store: ProfileStore = default_profile_store,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the personalization router with limits and auth/rate-limit dependencies."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/personalization/feedback", response_model=UserProfileResponse)
    def submit_feedback(request: FeedbackRequest) -> UserProfileResponse:
        """Record user feedback on an analysis rule to adapt future suggestions."""
        try:
            profile = profile_store.record_feedback(
                request.user_id, request.rule_id, request.action
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _profile_to_response(profile)

    @router.put("/api/ai/personalization/preferences", response_model=UserProfileResponse)
    def update_preferences(request: PreferencesUpdateRequest) -> UserProfileResponse:
        """Update explicit personalization preferences for a user."""
        try:
            profile = profile_store.update_preferences(
                request.user_id,
                preferred_verbosity=request.preferred_verbosity,
                min_severity=request.min_severity,
                quote_style=request.quote_style,
                prefer_type_hints=request.prefer_type_hints,
                prefer_docstrings=request.prefer_docstrings,
                max_suggestions=request.max_suggestions,
                muted_rules=request.muted_rules,
                boosted_rules=request.boosted_rules,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _profile_to_response(profile)

    @router.get("/api/ai/personalization/profile/{user_id}", response_model=UserProfileResponse)
    def get_profile(user_id: str) -> UserProfileResponse:
        """Retrieve a user's personalization profile and learned weights."""
        try:
            profile = profile_store.get_profile(user_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _profile_to_response(profile)

    @router.delete("/api/ai/personalization/profile/{user_id}")
    def reset_profile(user_id: str) -> dict[str, Any]:
        """Reset/delete a user's personalization profile."""
        try:
            deleted = profile_store.reset_profile(user_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"deleted": deleted, "user_id": user_id.strip()}

    @router.post("/api/ai/personalization/analyze", response_model=PersonalizedAnalyzeResponse)
    def analyze_personalized(request: PersonalizedAnalyzeRequest) -> PersonalizedAnalyzeResponse:
        """Analyze code and return findings ranked and adapted to the user's profile."""
        if not request.code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code exceeds the maximum of {max_code_length} characters.",
            )
        try:
            result = analyze_with_personalization(
                request.user_id,
                request.code,
                request.language,
                query=request.query,
                learn_style=request.learn_style,
                include_suppressed=request.include_suppressed,
                profile_store=profile_store,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _result_to_response(result)

    return router
