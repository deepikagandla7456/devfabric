"""Adaptive personalization for DevFabric analysis results.

Learns from explicit user feedback (accept, dismiss, helpful, not_helpful,
suppress, restore) and inferred coding-style patterns to rank, filter, and
adapt analyzer suggestions per user. Runs locally with zero external
dependencies.
"""

from __future__ import annotations

import ast
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Literal, Optional, Sequence

from backend.analyzer.registry import Finding
from backend.analyzer.rules import default_registry

FeedbackAction = Literal["accept", "dismiss", "helpful", "not_helpful", "suppress", "restore"]
Verbosity = Literal["concise", "balanced", "detailed"]
SeverityLevel = Literal["info", "warning", "error"]
QuoteStyle = Literal["single", "double", "auto"]
RuleDisposition = Literal["suppressed", "demoted", "neutral", "boosted"]

_SEVERITY_RANK: dict[str, int] = {"info": 1, "warning": 2, "error": 3}
_SEVERITY_BASE_SCORE: dict[str, float] = {"info": 40.0, "warning": 70.0, "error": 100.0}
_AUTO_SUPPRESS_THRESHOLD = 3


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_user_id(user_id: str) -> str:
    cleaned = user_id.strip()
    if not cleaned:
        raise ValueError("user_id must be a non-empty string.")
    if len(cleaned) > 128:
        raise ValueError("user_id must be at most 128 characters.")
    return cleaned


@dataclass(frozen=True)
class StylePreferences:
    """Explicit user preferences for analysis output."""

    preferred_verbosity: Verbosity = "balanced"
    min_severity: SeverityLevel = "info"
    quote_style: QuoteStyle = "auto"
    prefer_type_hints: bool = True
    prefer_docstrings: bool = True
    max_suggestions: int = 25
    muted_rules: frozenset[str] = field(default_factory=frozenset)
    boosted_rules: frozenset[str] = field(default_factory=frozenset)


@dataclass
class RuleFeedbackStats:
    """Aggregated feedback counters for a single analyzer rule."""

    accepted: int = 0
    dismissed: int = 0
    helpful: int = 0
    not_helpful: int = 0
    suppressed: bool = False
    last_action: str = ""
    updated_at: str = ""

    @property
    def positive_count(self) -> int:
        return self.accepted + self.helpful

    @property
    def negative_count(self) -> int:
        return self.dismissed + self.not_helpful

    @property
    def auto_suppressed(self) -> bool:
        return (
            not self.suppressed
            and self.positive_count == 0
            and self.negative_count >= _AUTO_SUPPRESS_THRESHOLD
        )

    @property
    def is_suppressed(self) -> bool:
        return self.suppressed or self.auto_suppressed

    @property
    def weight(self) -> float:
        """Deterministic relevance multiplier derived from feedback history."""
        if self.is_suppressed:
            return 0.0
        delta = (self.accepted * 0.15) + (self.helpful * 0.12)
        delta -= (self.dismissed * 0.22) + (self.not_helpful * 0.15)
        return round(max(0.2, min(1.6, 1.0 + delta)), 3)

    @property
    def disposition(self) -> RuleDisposition:
        if self.is_suppressed:
            return "suppressed"
        w = self.weight
        if w >= 1.12:
            return "boosted"
        if w <= 0.85:
            return "demoted"
        return "neutral"


@dataclass(frozen=True)
class CodingStyleProfile:
    """Coding-style signals inferred from submitted source samples."""

    samples_observed: int = 0
    quote_style: QuoteStyle = "auto"
    indent_style: Literal["spaces", "tabs", "auto"] = "auto"
    indent_width: int = 4
    type_hint_ratio: float = 0.0
    docstring_ratio: float = 0.0
    semicolon_ratio: float = 0.0
    avg_line_length: int = 0


@dataclass
class UserProfile:
    """Complete personalization state for a single user."""

    user_id: str
    preferences: StylePreferences = field(default_factory=StylePreferences)
    rule_stats: dict[str, RuleFeedbackStats] = field(default_factory=dict)
    detected_style: CodingStyleProfile = field(default_factory=CodingStyleProfile)
    total_feedback: int = 0
    updated_at: str = field(default_factory=_utc_now_iso)


@dataclass(frozen=True)
class PersonalizedFinding:
    """An analyzer finding enriched with personalization score and explanation."""

    rule_id: str
    severity: str
    message: str
    line: Optional[int]
    suggestion: str
    score: float
    disposition: RuleDisposition
    suppressed: bool
    reason: str


@dataclass(frozen=True)
class PersonalizedAnalysisResult:
    """Output of personalizing a list of analyzer findings."""

    user_id: str
    findings: tuple[PersonalizedFinding, ...]
    suppressed: tuple[PersonalizedFinding, ...]
    total_input_findings: int
    returned_count: int
    suppressed_count: int
    detected_style: CodingStyleProfile
    summary: str


def _detect_style_from_code(code: str, language: str) -> CodingStyleProfile:
    lines = [ln for ln in code.splitlines() if ln.strip()]
    if not lines:
        return CodingStyleProfile()

    avg_len = round(sum(len(ln) for ln in lines) / len(lines))

    # Indentation style & width
    tab_indents = sum(1 for ln in lines if ln.startswith("\t"))
    space_indents = [len(ln) - len(ln.lstrip(" ")) for ln in lines if ln.startswith(" ") and not ln.startswith("\t")]
    if tab_indents > len(space_indents):
        indent_style: Literal["spaces", "tabs", "auto"] = "tabs"
        indent_width = 4
    elif space_indents:
        indent_style = "spaces"
        two_space = sum(1 for n in space_indents if n % 2 == 0 and n % 4 != 0)
        indent_width = 2 if two_space > len(space_indents) / 2 else 4
    else:
        indent_style = "auto"
        indent_width = 4

    # Quote style (strip triple-quoted docstrings first so """ doesn't skew counts)
    quote_sample = re.sub(r'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'', "", code)
    single_q = len(re.findall(r"(?<![\\A-Za-z])'[^'\n]*'", quote_sample))
    double_q = len(re.findall(r'(?<![\\A-Za-z])"[^"\n]*"', quote_sample))
    if single_q > double_q * 1.2 and single_q >= 2:
        quote_style: QuoteStyle = "single"
    elif double_q > single_q * 1.2 and double_q >= 2:
        quote_style = "double"
    else:
        quote_style = "auto"

    type_hint_ratio = 0.0
    docstring_ratio = 0.0
    semicolon_ratio = 0.0

    norm_lang = language.strip().lower()
    if norm_lang == "python":
        try:
            tree = ast.parse(code)
            funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if funcs:
                hinted = sum(
                    1
                    for f in funcs
                    if f.returns is not None or any(a.annotation is not None for a in f.args.args)
                )
                documented = sum(1 for f in funcs if ast.get_docstring(f))
                type_hint_ratio = round(hinted / len(funcs), 2)
                docstring_ratio = round(documented / len(funcs), 2)
        except SyntaxError:
            pass
    elif norm_lang in {"javascript", "typescript"}:
        statement_lines = [
            ln.rstrip()
            for ln in lines
            if not ln.strip().startswith(("//", "/*", "*", "}", "{"))
            and not ln.rstrip().endswith(("{", ","))
        ]
        if statement_lines:
            semi = sum(1 for ln in statement_lines if ln.endswith(";"))
            semicolon_ratio = round(semi / len(statement_lines), 2)

    return CodingStyleProfile(
        samples_observed=1,
        quote_style=quote_style,
        indent_style=indent_style,
        indent_width=indent_width,
        type_hint_ratio=type_hint_ratio,
        docstring_ratio=docstring_ratio,
        semicolon_ratio=semicolon_ratio,
        avg_line_length=avg_len,
    )


def _merge_style_profiles(existing: CodingStyleProfile, incoming: CodingStyleProfile) -> CodingStyleProfile:
    if incoming.samples_observed == 0:
        return existing
    if existing.samples_observed == 0:
        return incoming

    n = existing.samples_observed
    total = n + 1
    return CodingStyleProfile(
        samples_observed=total,
        quote_style=incoming.quote_style if incoming.quote_style != "auto" else existing.quote_style,
        indent_style=incoming.indent_style if incoming.indent_style != "auto" else existing.indent_style,
        indent_width=incoming.indent_width if incoming.indent_style == "spaces" else existing.indent_width,
        type_hint_ratio=round((existing.type_hint_ratio * n + incoming.type_hint_ratio) / total, 2),
        docstring_ratio=round((existing.docstring_ratio * n + incoming.docstring_ratio) / total, 2),
        semicolon_ratio=round((existing.semicolon_ratio * n + incoming.semicolon_ratio) / total, 2),
        avg_line_length=round((existing.avg_line_length * n + incoming.avg_line_length) / total),
    )


class ProfileStore:
    """Thread-safe, bounded in-memory store for user personalization profiles."""

    def __init__(self, max_users: int = 500) -> None:
        if max_users < 1:
            raise ValueError("max_users must be a positive integer.")
        self._max_users = max_users
        self._profiles: OrderedDict[str, UserProfile] = OrderedDict()
        self._lock = threading.Lock()

    def _get_or_create(self, user_id: str) -> UserProfile:
        uid = _validate_user_id(user_id)
        profile = self._profiles.get(uid)
        if profile is None:
            profile = UserProfile(user_id=uid)
            self._profiles[uid] = profile
        self._profiles.move_to_end(uid)
        while len(self._profiles) > self._max_users:
            self._profiles.popitem(last=False)
        return profile

    def get_profile(self, user_id: str) -> UserProfile:
        with self._lock:
            return self._get_or_create(user_id)

    def reset_profile(self, user_id: str) -> bool:
        uid = _validate_user_id(user_id)
        with self._lock:
            return self._profiles.pop(uid, None) is not None

    def record_feedback(
        self,
        user_id: str,
        rule_id: str,
        action: FeedbackAction,
    ) -> UserProfile:
        clean_rule = rule_id.strip()
        if not clean_rule:
            raise ValueError("rule_id must be a non-empty string.")
        now = _utc_now_iso()
        with self._lock:
            profile = self._get_or_create(user_id)
            stats = profile.rule_stats.get(clean_rule)
            if stats is None:
                stats = RuleFeedbackStats()
                profile.rule_stats[clean_rule] = stats

            if action == "accept":
                stats.accepted += 1
                stats.suppressed = False
            elif action == "dismiss":
                stats.dismissed += 1
            elif action == "helpful":
                stats.helpful += 1
                stats.suppressed = False
            elif action == "not_helpful":
                stats.not_helpful += 1
            elif action == "suppress":
                stats.suppressed = True
            elif action == "restore":
                stats.suppressed = False
                stats.dismissed = 0
                stats.not_helpful = 0

            stats.last_action = action
            stats.updated_at = now
            profile.total_feedback += 1
            profile.updated_at = now
            return profile

    def update_preferences(
        self,
        user_id: str,
        *,
        preferred_verbosity: Optional[Verbosity] = None,
        min_severity: Optional[SeverityLevel] = None,
        quote_style: Optional[QuoteStyle] = None,
        prefer_type_hints: Optional[bool] = None,
        prefer_docstrings: Optional[bool] = None,
        max_suggestions: Optional[int] = None,
        muted_rules: Optional[Sequence[str]] = None,
        boosted_rules: Optional[Sequence[str]] = None,
    ) -> UserProfile:
        with self._lock:
            profile = self._get_or_create(user_id)
            prefs = profile.preferences
            profile.preferences = replace(
                prefs,
                preferred_verbosity=preferred_verbosity if preferred_verbosity is not None else prefs.preferred_verbosity,
                min_severity=min_severity if min_severity is not None else prefs.min_severity,
                quote_style=quote_style if quote_style is not None else prefs.quote_style,
                prefer_type_hints=prefer_type_hints if prefer_type_hints is not None else prefs.prefer_type_hints,
                prefer_docstrings=prefer_docstrings if prefer_docstrings is not None else prefs.prefer_docstrings,
                max_suggestions=max_suggestions if max_suggestions is not None else prefs.max_suggestions,
                muted_rules=frozenset(r.strip() for r in muted_rules if r.strip()) if muted_rules is not None else prefs.muted_rules,
                boosted_rules=frozenset(r.strip() for r in boosted_rules if r.strip()) if boosted_rules is not None else prefs.boosted_rules,
            )
            profile.updated_at = _utc_now_iso()
            return profile

    def learn_style_from_code(
        self,
        user_id: str,
        code: str,
        language: str = "python",
    ) -> CodingStyleProfile:
        observed = _detect_style_from_code(code, language)
        with self._lock:
            profile = self._get_or_create(user_id)
            merged = _merge_style_profiles(profile.detected_style, observed)
            profile.detected_style = merged
            profile.updated_at = _utc_now_iso()
            return merged


default_profile_store = ProfileStore()


def _adapt_suggestion_verbosity(
    suggestion: str,
    verbosity: Verbosity,
    style: CodingStyleProfile,
) -> str:
    if not suggestion:
        return ""
    if verbosity == "concise":
        first_sentence = re.split(r"(?<=[.!?])\s+", suggestion.strip(), maxsplit=1)[0]
        return first_sentence
    if verbosity == "detailed" and style.samples_observed > 0:
        hints: list[str] = []
        if style.quote_style != "auto":
            hints.append(f"{style.quote_style} quotes")
        if style.indent_style == "spaces":
            hints.append(f"{style.indent_width}-space indent")
        elif style.indent_style == "tabs":
            hints.append("tab indent")
        if hints:
            return f"{suggestion.strip()} (Matches your observed style: {', '.join(hints)}.)"
    return suggestion


def personalize_findings(
    user_id: str,
    findings: Sequence[Finding],
    *,
    profile_store: ProfileStore = default_profile_store,
    include_suppressed: bool = False,
) -> PersonalizedAnalysisResult:
    """Rank, filter, and adapt ``findings`` based on ``user_id``'s profile."""
    profile = profile_store.get_profile(user_id)
    prefs = profile.preferences
    min_rank = _SEVERITY_RANK.get(prefs.min_severity, 1)

    active: list[PersonalizedFinding] = []
    suppressed: list[PersonalizedFinding] = []

    for finding in findings:
        reasons: list[str] = []
        stats = profile.rule_stats.get(finding.rule_id)
        base_score = _SEVERITY_BASE_SCORE.get(finding.severity, 50.0)
        is_suppressed = False
        disposition: RuleDisposition = "neutral"
        multiplier = 1.0

        # Explicit mute or minimum severity filter
        if finding.rule_id in prefs.muted_rules:
            is_suppressed = True
            disposition = "suppressed"
            reasons.append("Muted in user preferences")
        elif stats is not None and stats.is_suppressed:
            is_suppressed = True
            disposition = "suppressed"
            if stats.suppressed:
                reasons.append("Explicitly suppressed by user feedback")
            else:
                reasons.append(
                    f"Auto-suppressed after {stats.negative_count} negative feedback action(s)"
                )
        elif _SEVERITY_RANK.get(finding.severity, 1) < min_rank:
            is_suppressed = True
            disposition = "suppressed"
            reasons.append(f"Below min_severity preference ({prefs.min_severity})")

        # Apply learned feedback weight
        if not is_suppressed and stats is not None:
            multiplier *= stats.weight
            disposition = stats.disposition
            if disposition == "boosted":
                reasons.append(f"Boosted from positive feedback (x{stats.weight:.2f})")
            elif disposition == "demoted":
                reasons.append(f"Demoted from dismissals (x{stats.weight:.2f})")

        # Explicit boost
        if not is_suppressed and finding.rule_id in prefs.boosted_rules:
            multiplier *= 1.25
            disposition = "boosted"
            reasons.append("Boosted in user preferences")

        # Gentle style-preference alignment
        if not is_suppressed:
            if not prefs.prefer_type_hints and "type-hint" in finding.rule_id:
                multiplier *= 0.65
                disposition = "demoted" if disposition == "neutral" else disposition
                reasons.append("Demoted because prefer_type_hints is false")
            if not prefs.prefer_docstrings and "docstring" in finding.rule_id:
                multiplier *= 0.65
                disposition = "demoted" if disposition == "neutral" else disposition
                reasons.append("Demoted because prefer_docstrings is false")

        score = 0.0 if is_suppressed else round(base_score * multiplier, 2)
        adapted_suggestion = _adapt_suggestion_verbosity(
            finding.suggestion, prefs.preferred_verbosity, profile.detected_style
        )

        item = PersonalizedFinding(
            rule_id=finding.rule_id,
            severity=finding.severity,
            message=finding.message,
            line=finding.line,
            suggestion=adapted_suggestion,
            score=score,
            disposition=disposition,
            suppressed=is_suppressed,
            reason="; ".join(reasons) if reasons else "Default ranking",
        )
        if is_suppressed:
            suppressed.append(item)
        else:
            active.append(item)

    active.sort(key=lambda item: (-item.score, item.line or 0, item.rule_id))
    capped = active[: prefs.max_suggestions]
    overflow = len(active) - len(capped)
    if overflow > 0:
        suppressed.extend(active[prefs.max_suggestions :])

    summary = (
        f"Personalized {len(findings)} finding(s) for '{profile.user_id}': "
        f"{len(capped)} shown, {len(suppressed)} suppressed/filtered "
        f"(verbosity={prefs.preferred_verbosity}, min_severity={prefs.min_severity})."
    )

    return PersonalizedAnalysisResult(
        user_id=profile.user_id,
        findings=tuple(capped),
        suppressed=tuple(suppressed) if include_suppressed else (),
        total_input_findings=len(findings),
        returned_count=len(capped),
        suppressed_count=len(suppressed),
        detected_style=profile.detected_style,
        summary=summary,
    )


def analyze_with_personalization(
    user_id: str,
    code: str,
    language: str = "python",
    *,
    query: str = "",
    learn_style: bool = True,
    include_suppressed: bool = False,
    profile_store: ProfileStore = default_profile_store,
) -> PersonalizedAnalysisResult:
    """Run built-in analysis rules and personalize findings for ``user_id``."""
    normalized_lang = language.strip().lower() or "python"
    if learn_style:
        profile_store.learn_style_from_code(user_id, code, normalized_lang)
    findings = default_registry.run(code, language=normalized_lang, query=query)
    return personalize_findings(
        user_id,
        findings,
        profile_store=profile_store,
        include_suppressed=include_suppressed,
    )
