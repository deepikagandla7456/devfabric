"""Analysis result explainability engine for DevFabric.

Enriches static analyzer findings with structured, deterministic reasoning,
source-context evidence, impact assessments, remediation guidance, and
confidence scores so users can understand *why* each issue was flagged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence

from backend.analyzer.registry import Finding, RuleRegistry, Severity
from backend.analyzer.rules import default_registry


@dataclass(frozen=True)
class CodeEvidence:
    """Source-code context backing a static analysis finding."""

    line: Optional[int]
    start_line: Optional[int]
    end_line: Optional[int]
    snippet: str
    highlighted_line: str = ""
    matched_pattern: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "line": self.line,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "snippet": self.snippet,
            "highlighted_line": self.highlighted_line,
            "matched_pattern": self.matched_pattern,
        }


@dataclass(frozen=True)
class FindingExplanation:
    """Structured explanation detailing why a finding was flagged."""

    rule_id: str
    category: str
    summary: str
    reasoning: str
    impact: str
    remediation: str
    confidence: float
    evidence: CodeEvidence
    references: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "category": self.category,
            "summary": self.summary,
            "reasoning": self.reasoning,
            "impact": self.impact,
            "remediation": self.remediation,
            "confidence": self.confidence,
            "evidence": self.evidence.to_dict(),
            "references": list(self.references),
        }


@dataclass(frozen=True)
class ExplainedFinding:
    """A Finding paired with its structured FindingExplanation."""

    rule_id: str
    severity: Severity
    message: str
    line: Optional[int]
    suggestion: str
    explanation: FindingExplanation

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "message": self.message,
            "line": self.line,
            "suggestion": self.suggestion,
            "explanation": self.explanation.to_dict(),
        }


@dataclass(frozen=True)
class _RuleKnowledge:
    category: str
    summary: str
    reasoning: str
    impact: str
    remediation: str
    confidence: float
    matched_pattern: str = ""
    references: tuple[str, ...] = ()


RULE_KNOWLEDGE: Mapping[str, _RuleKnowledge] = {
    "python.syntax-error": _RuleKnowledge(
        category="correctness",
        summary="Python parser failed to build an AST for this file.",
        reasoning="The Python compiler could not parse the token stream at this line, preventing execution and deeper AST checks.",
        impact="The module will raise SyntaxError at import or runtime and cannot be executed.",
        remediation="Fix the syntax error (check matching parentheses, colons, indentation, and string quotes) around the highlighted line.",
        confidence=1.0,
        matched_pattern="AST parse failure",
        references=("https://docs.python.org/3/tutorial/errors.html#syntax-errors",),
    ),
    "python.bare-except": _RuleKnowledge(
        category="reliability",
        summary="A bare except clause catches BaseException subclasses including SystemExit and KeyboardInterrupt.",
        reasoning="In Python, writing 'except:' without an exception type intercepts every exception, masking bugs and preventing clean process termination.",
        impact="Ctrl+C interrupts, interpreter exits, and unexpected programming errors can be silently swallowed.",
        remediation="Catch a specific exception class (or at minimum 'except Exception as exc:') and handle or re-raise it explicitly.",
        confidence=0.98,
        matched_pattern="except:",
        references=("https://peps.python.org/pep-0008/#programming-recommendations",),
    ),
    "python.silent-except": _RuleKnowledge(
        category="reliability",
        summary="An exception handler silently discards errors using pass.",
        reasoning="The except block body contains only a no-op statement ('pass'), hiding failures without logging or recovery.",
        impact="Production failures become difficult to diagnose because errors disappear without a trace.",
        remediation="Log the exception with context, handle the expected failure mode explicitly, or re-raise it.",
        confidence=0.95,
        matched_pattern="except ...: pass",
        references=("https://peps.python.org/pep-0008/#programming-recommendations",),
    ),
    "python.mutable-default-arg": _RuleKnowledge(
        category="correctness",
        summary="A mutable object (list, dict, or set) is used as a function default argument.",
        reasoning="Python evaluates default argument expressions once at function definition time, so all calls share the same mutable instance.",
        impact="Mutating the parameter in one call leaks state into subsequent calls, causing subtle cross-request or cross-test bugs.",
        remediation="Use None as the default value and initialize a fresh container inside the function body (e.g. 'if items is None: items = []').",
        confidence=0.97,
        matched_pattern="def fn(arg=[] / {} / set())",
        references=("https://docs.python.org/3/reference/compound_stmts.html#function-definitions",),
    ),
    "python.dangerous-eval-exec": _RuleKnowledge(
        category="security",
        summary="Dynamic code execution via eval() or exec() was detected.",
        reasoning="eval() and exec() compile and execute arbitrary Python strings in the current namespace.",
        impact="If any portion of the input is untrusted or user-controlled, attackers can achieve arbitrary remote code execution.",
        remediation="Replace eval() with ast.literal_eval() for literals, or use a safe parser / explicit dispatch map instead of exec().",
        confidence=0.96,
        matched_pattern="eval(...) / exec(...)",
        references=("https://owasp.org/www-community/attacks/Code_Injection",),
    ),
    "python.print-call": _RuleKnowledge(
        category="maintainability",
        summary="Direct print() call found in application code.",
        reasoning="print() writes unstructured text directly to stdout without log levels, timestamps, or configurable handlers.",
        impact="Debug output can pollute stdout in CLI/server tools and cannot be filtered or routed in production.",
        remediation="Use Python's standard logging module (logger.info / logger.debug) instead of print().",
        confidence=0.85,
        matched_pattern="print(...)",
        references=("https://docs.python.org/3/library/logging.html",),
    ),
    "python.none-comparison": _RuleKnowledge(
        category="correctness",
        summary="Comparison to None uses == or != instead of identity operators (is / is not).",
        reasoning="Custom classes can override __eq__, causing 'x == None' to return unexpected results or raise errors.",
        impact="Equality checks against None can misbehave with custom objects, ORM proxies, or NumPy/Pandas values.",
        remediation="Use 'is None' or 'is not None' to test singleton identity against None.",
        confidence=0.96,
        matched_pattern="== None / != None",
        references=("https://peps.python.org/pep-0008/#programming-recommendations",),
    ),
    "generic.loose-equality": _RuleKnowledge(
        category="correctness",
        summary="Loose equality (==) performs implicit type coercion.",
        reasoning="In JavaScript/TypeScript, '==' coerces operands of different types before comparing (e.g. '' == 0 is true).",
        impact="Unexpected truthy/falsy coercions can cause silent logic bugs and security bypasses.",
        remediation="Use strict equality ('===' and '!==') unless intentional nullish coercion is explicitly documented.",
        confidence=0.90,
        matched_pattern="==",
        references=("https://developer.mozilla.org/en-US/docs/Web/JavaScript/Equality_comparisons_and_sameness",),
    ),
    "generic.eval-call": _RuleKnowledge(
        category="security",
        summary="Dynamic JavaScript evaluation via eval() was detected.",
        reasoning="eval() executes arbitrary strings as JavaScript with the caller's scope and privileges.",
        impact="Enables XSS or code injection if untrusted data reaches eval(), and defeats JS engine optimizations.",
        remediation="Use JSON.parse() for data, or an explicit lookup table / safe expression parser.",
        confidence=0.96,
        matched_pattern="eval(...)",
        references=("https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/eval",),
    ),
    "generic.console-log": _RuleKnowledge(
        category="maintainability",
        summary="console.log() statement left in source code.",
        reasoning="Unstructured console.log calls often leak diagnostic output into browser consoles or server stdout.",
        impact="Can clutter logs, expose internal state in client bundles, or degrade runtime clarity.",
        remediation="Remove debug console.log calls or route messages through a structured logger.",
        confidence=0.82,
        matched_pattern="console.log(...)",
        references=("https://eslint.org/docs/latest/rules/no-console",),
    ),
}


def extract_code_evidence(
    code: str,
    line: Optional[int],
    *,
    context_lines: int = 2,
    matched_pattern: str = "",
) -> CodeEvidence:
    """Extract a bounded, numbered source-code snippet around *line*."""
    if not code or line is None or line < 1:
        return CodeEvidence(
            line=line,
            start_line=None,
            end_line=None,
            snippet="",
            highlighted_line="",
            matched_pattern=matched_pattern,
        )

    lines = code.splitlines()
    if not lines or line > len(lines):
        return CodeEvidence(
            line=line,
            start_line=None,
            end_line=None,
            snippet="",
            highlighted_line="",
            matched_pattern=matched_pattern,
        )

    ctx = max(0, min(context_lines, 10))
    start = max(1, line - ctx)
    end = min(len(lines), line + ctx)
    width = len(str(end))

    formatted: list[str] = []
    for num in range(start, end + 1):
        marker = ">" if num == line else " "
        formatted.append(f"{marker} {num:>{width}} | {lines[num - 1]}")

    return CodeEvidence(
        line=line,
        start_line=start,
        end_line=end,
        snippet="\n".join(formatted),
        highlighted_line=lines[line - 1].strip(),
        matched_pattern=matched_pattern,
    )


def _fallback_knowledge(finding: Finding, language: str) -> _RuleKnowledge:
    """Build a deterministic explanation for security or custom rules."""
    rule_id = finding.rule_id
    if rule_id.startswith("security."):
        topic = rule_id.removeprefix("security.").replace("-", " ").replace("_", " ")
        return _RuleKnowledge(
            category="security",
            summary=f"Security rule '{rule_id}' flagged a potential {topic} risk.",
            reasoning=finding.message,
            impact=(
                f"Potential {topic} vulnerability in {language} code could expose sensitive data, "
                "weaken security controls, or allow unauthorized actions."
            ),
            remediation=(
                finding.suggestion
                or "Review the highlighted line and apply input validation, parameterization, or secure defaults."
            ),
            confidence=0.92 if finding.severity == "error" else 0.85,
            matched_pattern=rule_id,
            references=("https://owasp.org/www-project-top-ten/",),
        )

    category = "reliability" if finding.severity == "error" else "maintainability"
    confidence = {"error": 0.90, "warning": 0.82, "info": 0.75}.get(finding.severity, 0.80)
    return _RuleKnowledge(
        category=category,
        summary=f"Rule '{rule_id}' matched a {finding.severity}-level pattern.",
        reasoning=finding.message,
        impact=(
            f"Unaddressed {finding.severity} findings from '{rule_id}' can reduce code correctness, "
            "reliability, or maintainability."
        ),
        remediation=(
            finding.suggestion
            or "Inspect the highlighted source context and refactor to satisfy the rule constraints."
        ),
        confidence=confidence,
        matched_pattern=rule_id,
        references=(),
    )


def explain_finding(
    finding: Finding,
    code: str,
    language: str = "python",
    *,
    context_lines: int = 2,
) -> ExplainedFinding:
    """Attach a structured FindingExplanation and source evidence to *finding*."""
    knowledge = RULE_KNOWLEDGE.get(finding.rule_id) or _fallback_knowledge(finding, language)
    remediation = finding.suggestion.strip() if finding.suggestion.strip() else knowledge.remediation
    if knowledge.remediation and remediation != knowledge.remediation and finding.rule_id in RULE_KNOWLEDGE:
        remediation = f"{remediation} {knowledge.remediation}".strip()

    evidence = extract_code_evidence(
        code,
        finding.line,
        context_lines=context_lines,
        matched_pattern=knowledge.matched_pattern,
    )
    explanation = FindingExplanation(
        rule_id=finding.rule_id,
        category=knowledge.category,
        summary=knowledge.summary,
        reasoning=knowledge.reasoning,
        impact=knowledge.impact,
        remediation=remediation,
        confidence=knowledge.confidence,
        evidence=evidence,
        references=knowledge.references,
    )
    return ExplainedFinding(
        rule_id=finding.rule_id,
        severity=finding.severity,
        message=finding.message,
        line=finding.line,
        suggestion=finding.suggestion,
        explanation=explanation,
    )


def explain_findings(
    findings: Sequence[Finding],
    code: str,
    language: str = "python",
    *,
    context_lines: int = 2,
) -> list[ExplainedFinding]:
    """Attach structured explanations to a sequence of Findings."""
    return [
        explain_finding(f, code, language, context_lines=context_lines)
        for f in findings
    ]


def analyze_with_explanations(
    code: str,
    language: str = "python",
    *,
    registry: Optional[RuleRegistry] = None,
    disabled_rules: Optional[Sequence[str]] = None,
    context_lines: int = 2,
) -> tuple[list[ExplainedFinding], dict[str, Any]]:
    """Run static analysis and return explained findings plus aggregate summary."""
    reg = registry or default_registry
    raw_findings = reg.run(code, language, exclude_rule_ids=disabled_rules or None)
    explained = explain_findings(raw_findings, code, language, context_lines=context_lines)

    by_severity: dict[str, int] = {"error": 0, "warning": 0, "info": 0}
    by_category: dict[str, int] = {}
    conf_sum = 0.0
    for item in explained:
        by_severity[item.severity] = by_severity.get(item.severity, 0) + 1
        cat = item.explanation.category
        by_category[cat] = by_category.get(cat, 0) + 1
        conf_sum += item.explanation.confidence

    avg_conf = round(conf_sum / len(explained), 3) if explained else 1.0
    summary = {
        "total": len(explained),
        "by_severity": by_severity,
        "by_category": by_category,
        "average_confidence": avg_conf,
    }
    return explained, summary


def list_rule_explanations() -> list[dict[str, Any]]:
    """Return catalog metadata for all built-in rule explanations."""
    items: list[dict[str, Any]] = []
    for rule_id, k in sorted(RULE_KNOWLEDGE.items()):
        items.append(
            {
                "rule_id": rule_id,
                "category": k.category,
                "summary": k.summary,
                "reasoning": k.reasoning,
                "impact": k.impact,
                "remediation": k.remediation,
                "confidence": k.confidence,
                "references": list(k.references),
            }
        )
    return items
