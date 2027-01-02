"""Deterministic code quality scoring (0-100 + letter grade A-F).

Computes weighted dimension scores for maintainability, reliability, security,
documentation, and style using static analysis findings and lightweight code
metrics. Runs locally with zero external APIs.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from dataclasses import dataclass
from typing import Literal, Optional

from backend.analyzer.rules import default_registry

Grade = Literal["A", "B", "C", "D", "F"]

_BRANCH_RE = re.compile(r"\b(if|elif|for|while|except|catch|case|switch|&&|\|\|)\b")
_SEC_RE = re.compile(r"\b(eval|exec|sql|injection|secret|password|token|xss|csrf|shell)\b", re.IGNORECASE)
_MARKER_RE = re.compile(r"\b(TODO|FIXME|HACK|BUG|XXX|SECURITY)\b", re.IGNORECASE)


@dataclass(frozen=True)
class DimensionScore:
    """Normalized 0-100 score for one quality dimension."""

    name: str
    score: int
    weight: float
    grade: Grade
    notes: str


@dataclass(frozen=True)
class QualityScoreReport:
    """Overall and per-dimension code quality report."""

    language: str
    overall_score: int
    grade: Grade
    lines_of_code: int
    finding_count: int
    dimensions: tuple[DimensionScore, ...]
    recommendations: tuple[str, ...]
    summary: str


def _clamp(val: float) -> int:
    return max(0, min(100, round(val)))


def _grade(score: int) -> Grade:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def _doc_coverage(code: str, language: str) -> float:
    norm = language.strip().lower()
    if norm == "python":
        try:
            tree = ast.parse(code)
            items = [
                n for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            ]
            if not items:
                return 1.0
            documented = sum(1 for n in items if ast.get_docstring(n))
            return documented / len(items)
        except SyntaxError:
            return 0.0
    funcs = len(re.findall(r"\b(?:function\s+\w+|class\s+\w+)", code))
    jsdocs = len(re.findall(r"/\*\*[\s\S]*?\*/", code))
    if funcs == 0:
        return 1.0
    return min(1.0, jsdocs / funcs)


def score_code_quality(
    code: str,
    language: str = "python",
    *,
    findings_override: Optional[list] = None,
) -> QualityScoreReport:
    """Compute a 0-100 quality score and letter grade for ``code``."""
    norm_lang = language.strip().lower() or "python"
    lines = [ln for ln in code.splitlines() if ln.strip()]
    loc = len(lines)

    findings = (
        findings_override
        if findings_override is not None
        else default_registry.run(code, language=norm_lang)
    )
    sev = Counter(f.severity for f in findings)
    branches = len(_BRANCH_RE.findall(code))
    markers = len(_MARKER_RE.findall(code))
    long_lines = sum(1 for ln in lines if len(ln) > 120)
    sec_findings = sum(1 for f in findings if _SEC_RE.search(f"{f.rule_id} {f.message}"))
    doc_cov = _doc_coverage(code, norm_lang)

    # 1. Reliability (30%)
    rel_score = _clamp(100 - sev.get("error", 0) * 18 - sev.get("warning", 0) * 7)
    rel_notes = f"{sev.get('error', 0)} error(s), {sev.get('warning', 0)} warning(s)."

    # 2. Security (25%)
    sec_score = _clamp(100 - sec_findings * 22)
    sec_notes = f"{sec_findings} security-related finding(s)."

    # 3. Maintainability (20%)
    density = branches / max(loc, 1)
    maint_score = _clamp(100 - max(0.0, (density - 0.15) * 90) - markers * 5)
    maint_notes = f"{branches} branch token(s), {markers} inline marker(s)."

    # 4. Documentation (15%)
    doc_score = _clamp(doc_cov * 100)
    doc_notes = f"{round(doc_cov * 100)}% symbol documentation coverage."

    # 5. Style (10%)
    style_score = _clamp(100 - long_lines * 4 - sev.get("info", 0) * 2)
    style_notes = f"{long_lines} line(s) over 120 chars, {sev.get('info', 0)} info finding(s)."

    dimensions = (
        DimensionScore("reliability", rel_score, 0.30, _grade(rel_score), rel_notes),
        DimensionScore("security", sec_score, 0.25, _grade(sec_score), sec_notes),
        DimensionScore("maintainability", maint_score, 0.20, _grade(maint_score), maint_notes),
        DimensionScore("documentation", doc_score, 0.15, _grade(doc_score), doc_notes),
        DimensionScore("style", style_score, 0.10, _grade(style_score), style_notes),
    )

    overall = _clamp(sum(d.score * d.weight for d in dimensions))
    overall_grade = _grade(overall)

    recs: list[str] = []
    if sec_score < 85:
        recs.append("Remediate security-related findings (e.g., unsafe eval/exec or injection risks).")
    if rel_score < 85:
        recs.append("Fix error- and warning-severity static analysis findings.")
    if maint_score < 80:
        recs.append("Reduce branching complexity and resolve inline TODO/FIXME/HACK markers.")
    if doc_score < 70:
        recs.append("Add docstrings or JSDoc comments to undocumented functions and classes.")
    if style_score < 85:
        recs.append("Wrap lines exceeding 120 characters and address info-level style hints.")
    if not recs:
        recs.append("Code quality is strong across all dimensions; keep automated checks enabled.")

    summary = (
        f"Code quality score ({norm_lang}): {overall}/100 (grade {overall_grade}) "
        f"across {loc} non-blank line(s) and {len(findings)} finding(s)."
    )
    return QualityScoreReport(
        language=norm_lang,
        overall_score=overall,
        grade=overall_grade,
        lines_of_code=loc,
        finding_count=len(findings),
        dimensions=dimensions,
        recommendations=tuple(recs),
        summary=summary,
    )
