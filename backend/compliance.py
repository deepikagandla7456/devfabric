"""Check source files against OWASP Top 10, PCI DSS and a team's own policy.

A report only says what the rules found. Source code can't show that an
organization complies with a standard, so requirements that the rules don't
cover are listed as "not_checked" instead of being left out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from typing import Iterable, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.analyzer.registry import AnalysisContext, AnalyzerRule, Finding, RuleRegistry, Severity
from backend.analyzer.rules import BUILTIN_RULES
from backend.analyzer.security_rules import create_security_rules
from backend.js_parser import analyze_structure, tokenize

Coverage = Literal["full", "partial", "none"]
RequirementStatus = Literal["failed", "warning", "no_findings", "not_checked"]
ReportStatus = Literal["failed", "incomplete", "passed"]

_RANK: dict[str, int] = {"info": 0, "warning": 1, "error": 2}
_SCRIPT = frozenset({"javascript", "typescript"})
_MAX_FINDINGS_PER_RULE_AND_FILE = 100

LANGUAGES_BY_EXTENSION = {
    "py": "python", "pyi": "python",
    "js": "javascript", "jsx": "javascript", "mjs": "javascript", "cjs": "javascript",
    "ts": "typescript", "tsx": "typescript", "mts": "typescript", "cts": "typescript",
    "java": "java", "go": "go",
    "c": "cpp", "cc": "cpp", "cpp": "cpp", "cxx": "cpp", "h": "cpp", "hpp": "cpp",
}


# Standards


@dataclass(frozen=True)
class Requirement:
    """One requirement and the rules that can find problems with it."""

    id: str
    title: str
    rules: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class Framework:
    id: str
    name: str
    url: str
    requirements: tuple[Requirement, ...]


def _security(*names: str) -> tuple[str, ...]:
    return tuple(f"security.{name}" for name in names)


# The OWASP pages list the CWE numbers of each category. The rules follow those lists.
OWASP_TOP_10 = Framework(
    "owasp-top-10-2025",
    "OWASP Top 10:2025",
    "https://owasp.org/Top10/2025/",
    (
        Requirement("A01:2025", "Broken Access Control", _security("csrf-disabled", "insecure-temp-file"),
                    "Who may open which data isn't checked."),
        Requirement("A02:2025", "Security Misconfiguration", _security("debug-mode"),
                    "Server and cloud settings aren't checked."),
        Requirement("A03:2025", "Software Supply Chain Failures",
                    note="Needs a check of the dependencies, for example with `pip-audit` or `npm audit`."),
        Requirement("A04:2025", "Cryptographic Failures",
                    _security("weak-hash", "predictable-random", "unencrypted-http")),
        Requirement("A05:2025", "Injection",
                    (*_security("sql-injection", "command-injection", "code-injection", "cross-site-scripting"),
                     "python.dangerous-eval-exec")),
        Requirement("A06:2025", "Insecure Design", _security("card-number"),
                    "Only card numbers in the code are checked. The design needs a review."),
        Requirement("A07:2025", "Authentication Failures", _security("hardcoded-secret", "tls-check-disabled"),
                    "Login and session handling aren't checked."),
        Requirement("A08:2025", "Software or Data Integrity Failures", _security("unsafe-deserialization")),
        Requirement("A09:2025", "Security Logging & Alerting Failures",
                    _security("secret-in-log", "card-data-in-log"), "Missing logs and alerts aren't checked."),
        Requirement("A10:2025", "Mishandling of Exceptional Conditions",
                    ("python.bare-except", "python.silent-except")),
    ),
)

# Titles are short summaries. The standard itself has the exact wording.
PCI_DSS = Framework(
    "pci-dss-4.0.1",
    "PCI DSS v4.0.1",
    "https://www.pcisecuritystandards.org/document_library/",
    (
        Requirement("3.3.1", "Sensitive authentication data isn't kept after authorization",
                    _security("card-data-in-log"), "Databases and files aren't checked."),
        Requirement("3.5.1", "Stored card numbers are unreadable", _security("card-number", "card-data-in-log"),
                    "Databases and files aren't checked."),
        Requirement("4.2.1", "Strong cryptography protects card numbers on public networks",
                    _security("unencrypted-http", "tls-check-disabled")),
        Requirement("6.2.4", "Software is protected against common attacks",
                    (*_security("sql-injection", "command-injection", "code-injection", "unsafe-deserialization",
                                "cross-site-scripting", "csrf-disabled", "weak-hash", "predictable-random"),
                     "python.dangerous-eval-exec")),
        Requirement("6.3.2", "An inventory of the software and its third-party components exists",
                    note="Needs the list of dependencies and a process to maintain it."),
        Requirement("6.5.6", "Test data and test accounts are removed before production",
                    _security("test-card-number")),
        Requirement("8.3.2", "Passwords and other authentication factors are unreadable when sent and stored",
                    _security("secret-in-log"), "Databases and connections aren't checked."),
        Requirement("8.6.2", "Passwords of application and system accounts aren't hard-coded",
                    _security("hardcoded-secret")),
        Requirement("10.2.1", "Audit logs are active", note="Needs a look at the running systems."),
    ),
)

FRAMEWORKS: dict[str, Framework] = {item.id: item for item in (OWASP_TOP_10, PCI_DSS)}
FrameworkId = Literal["owasp-top-10-2025", "pci-dss-4.0.1"]


def _mapped_rules(frameworks: Iterable[Framework]) -> set[str]:
    return {rule for item in frameworks for requirement in item.requirements for rule in requirement.rules}


def create_compliance_rules() -> list[AnalyzerRule]:
    """All rules that a policy can use: the built-in ones and the security rules."""
    return [*BUILTIN_RULES, *create_security_rules()]


RULE_IDS = frozenset(rule.rule_id for rule in create_compliance_rules())


# A team's policy


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _known_rule(value: str) -> str:
    if value not in RULE_IDS:
        raise ValueError(f"There is no rule {value!r}. Use one of: {', '.join(sorted(RULE_IDS))}.")
    return value


class PolicyRequirement(_Strict):
    """A requirement of the team itself."""

    id: str = Field(..., min_length=1, max_length=50)
    title: str = Field(..., min_length=1, max_length=200)
    rules: list[str] = Field(..., min_length=1, max_length=50, description="Rules that check this requirement")

    _rules = field_validator("rules")(lambda value: [_known_rule(item) for item in value])


class PolicyException(_Strict):
    """Findings that the team accepts. The report still lists them, with the reason."""

    rule: str = Field(..., description="Rule whose findings are accepted")
    path: str = Field("*", min_length=1, max_length=200, description="Files it is for. `*` stands for any text")
    reason: str = Field(..., min_length=1, max_length=500)

    _rule = field_validator("rule")(_known_rule)


class Policy(_Strict):
    """What a team checks and what makes the check fail."""

    name: str = Field("Default policy", min_length=1, max_length=100)
    frameworks: list[FrameworkId] = Field(default_factory=lambda: ["owasp-top-10-2025", "pci-dss-4.0.1"])
    fail_on: Severity = Field("error", description="Lowest severity that makes the check fail")
    severities: dict[str, Severity] = Field(default_factory=dict, description="Other severities for single rules")
    requirements: list[PolicyRequirement] = Field(default_factory=list, max_length=50)
    exceptions: list[PolicyException] = Field(default_factory=list, max_length=100)

    @field_validator("severities")
    @classmethod
    def _check_severities(cls, value: dict[str, Severity]) -> dict[str, Severity]:
        for rule in value:
            _known_rule(rule)
        return value

    @model_validator(mode="after")
    def _check_policy(self) -> "Policy":
        if not self.frameworks and not self.requirements:
            raise ValueError("Choose at least one framework or add a requirement.")
        if len(set(self.frameworks)) != len(self.frameworks):
            raise ValueError("Every framework can be listed only once.")
        ids = [item.id for item in self.requirements]
        if len(set(ids)) != len(ids):
            raise ValueError("The ids of the requirements must be different.")
        return self

    def all_frameworks(self) -> list[Framework]:
        chosen = [FRAMEWORKS[item] for item in self.frameworks]
        if self.requirements:
            own = tuple(Requirement(item.id, item.title, tuple(item.rules)) for item in self.requirements)
            chosen.append(Framework("policy", self.name, "", own))
        return chosen


# The check


@dataclass(frozen=True)
class SourceFile:
    path: str
    content: str


@dataclass(frozen=True)
class FileResult:
    path: str
    language: Optional[str]
    coverage: Coverage
    reason: str = ""
    checked_rules: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ComplianceFinding:
    path: str
    finding: Finding
    requirements: tuple[str, ...]
    accepted_reason: Optional[str] = None


@dataclass(frozen=True)
class RequirementResult:
    requirement: Requirement
    status: RequirementStatus
    findings: int
    accepted: int
    unchecked_files: tuple[str, ...] = ()


@dataclass(frozen=True)
class FrameworkResult:
    framework: Framework
    requirements: tuple[RequirementResult, ...]


@dataclass(frozen=True)
class ComplianceReport:
    policy: Policy
    status: ReportStatus
    files: tuple[FileResult, ...]
    frameworks: tuple[FrameworkResult, ...]
    findings: tuple[ComplianceFinding, ...] = field(default=())


def _script_problem(code: str) -> str:
    """Say why the tokens of a script can't be trusted, for example after an apostrophe in JSX."""
    for token in tokenize(code):
        if token.kind in {"string", "template"} and (len(token.value) < 2 or token.value[-1] != token.value[0]):
            return f"The text that starts in line {token.line} has no end."
        if token.kind == "comment" and token.value.startswith("/*") and not token.value.endswith("*/"):
            return f"The comment that starts in line {token.line} has no end."
    structure = analyze_structure(code)
    if not structure.ok:
        return "The brackets don't match."
    return ""


def _check_file(
    file: SourceFile, registry: RuleRegistry, wanted: frozenset[str]
) -> tuple[FileResult, list[Finding]]:
    extension = file.path.rpartition(".")[2].lower() if "." in file.path.rpartition("/")[2] else ""
    language = LANGUAGES_BY_EXTENSION.get(extension)
    if language is None:
        return FileResult(file.path, None, "none", "This type of file isn't supported."), []
    try:
        ctx = AnalysisContext.from_code(file.content, language)
    except (RecursionError, MemoryError, ValueError):
        return FileResult(file.path, language, "none", "The code can't be parsed."), []

    rules = [rule for rule in registry.list_rules(language=language) if rule.rule_id in wanted]
    coverage: Coverage = "full"
    reason = ""
    if ctx.syntax_error is not None:
        coverage, reason = "partial", f"Line {ctx.syntax_error.lineno} has a syntax error."
        rules = [rule for rule in rules if "*" in rule.languages]
    elif language in _SCRIPT:
        reason = _script_problem(file.content)
        if reason:
            coverage = "partial"
            rules = [rule for rule in rules if "*" in rule.languages]
    elif language != "python":
        coverage, reason = "partial", f"Few rules support {'C++' if language == 'cpp' else language.title()} so far."

    findings: list[Finding] = []
    try:
        for rule in rules:
            findings.extend(list(rule.check(ctx, rule))[:_MAX_FINDINGS_PER_RULE_AND_FILE])
    except RecursionError:
        return FileResult(file.path, language, "none", "The code is nested too deeply."), []
    return FileResult(file.path, language, coverage, reason, frozenset(rule.rule_id for rule in rules)), findings


def _matches_path(path: str, pattern: str) -> bool:
    return fnmatchcase(path, pattern.replace("[", "[[]").replace("?", "[?]"))


def check_compliance(files: Sequence[SourceFile], policy: Policy) -> ComplianceReport:
    """Run the rules of a policy on source files and sort the findings by requirement."""
    frameworks = policy.all_frameworks()
    wanted = frozenset(_mapped_rules(frameworks))
    registry = RuleRegistry(create_compliance_rules())

    # A rule can belong to several requirements.
    requirements_of: dict[str, list[str]] = {}
    for framework in frameworks:
        for requirement in framework.requirements:
            for rule in requirement.rules:
                label = f"{framework.name} {requirement.id}"
                if label not in requirements_of.setdefault(rule, []):
                    requirements_of[rule].append(label)

    results: list[FileResult] = []
    findings: list[ComplianceFinding] = []
    for file in files:
        result, found = _check_file(file, registry, wanted)
        results.append(result)
        for item in found:
            item = replace(item, severity=policy.severities.get(item.rule_id, item.severity))
            accepted = next(
                (
                    exception.reason
                    for exception in policy.exceptions
                    if exception.rule == item.rule_id and _matches_path(file.path, exception.path)
                ),
                None,
            )
            findings.append(ComplianceFinding(file.path, item, tuple(requirements_of[item.rule_id]), accepted))
    findings.sort(key=lambda item: (item.accepted_reason is not None, -_RANK[item.finding.severity],
                                    item.path, item.finding.line or 0, item.finding.rule_id))

    limit = _RANK[policy.fail_on]

    def result_of(requirement: Requirement) -> RequirementResult:
        rules = set(requirement.rules)
        found = [item for item in findings if item.finding.rule_id in rules]
        open_findings = [item for item in found if item.accepted_reason is None]
        unchecked = tuple(item.path for item in results if not rules & item.checked_rules)
        status: RequirementStatus = "no_findings"
        if any(_RANK[item.finding.severity] >= limit for item in open_findings):
            status = "failed"
        elif open_findings:
            status = "warning"
        elif len(unchecked) == len(results):
            status = "not_checked"
        return RequirementResult(requirement, status, len(open_findings), len(found) - len(open_findings), unchecked)

    framework_results = tuple(
        FrameworkResult(framework, tuple(result_of(item) for item in framework.requirements)) for framework in frameworks
    )
    status: ReportStatus = "passed"
    if any(item.status == "failed" for result in framework_results for item in result.requirements):
        status = "failed"
    elif any(item.coverage != "full" for item in results):
        status = "incomplete"
    return ComplianceReport(policy, status, tuple(results), framework_results, tuple(findings))


# The report as text

SCOPE_NOTE = (
    "This report covers only what the rules can see in the submitted source files. "
    "It doesn't prove compliance with a standard and doesn't replace an assessment."
)

_STATUS_TEXT = {
    "failed": "Failed",
    "warning": "Warning",
    "no_findings": "No findings",
    "not_checked": "Not checked",
}


def _plain(text: str) -> str:
    """Keep text from a request from changing the layout of the report."""
    return re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", " ".join(text.split()))


def render_markdown(report: ComplianceReport) -> str:
    """Write the report as Markdown, for example for a pull request or an audit folder."""
    title = {"failed": "Failed", "incomplete": "Incomplete", "passed": "Passed"}[report.status]
    lines = [f"# Compliance report: {_plain(report.policy.name)}", "", f"**Result: {title}**", "", SCOPE_NOTE, ""]
    for result in report.frameworks:
        name = "Own requirements" if result.framework.id == "policy" else result.framework.name
        lines += [f"## {name}", "", "| Requirement | Result | Findings | Note |", "| --- | --- | --- | --- |"]
        for item in result.requirements:
            notes = [item.requirement.note]
            if item.accepted:
                notes.append(f"{item.accepted} accepted.")
            if item.unchecked_files and item.status != "not_checked":
                notes.append(f"Files not checked: {len(item.unchecked_files)}.")
            lines.append(
                f"| {_plain(item.requirement.id)} {_plain(item.requirement.title)} | {_STATUS_TEXT[item.status]}"
                f" | {item.findings} | {' '.join(filter(None, notes))} |"
            )
        lines.append("")

    def add_findings(heading: str, findings: list[ComplianceFinding]) -> None:
        if not findings:
            return
        lines.extend([f"## {heading}", ""])
        for item in findings:
            found = item.finding
            place = _plain(item.path) + (f":{found.line}" if found.line is not None else "")
            lines.append(f"- **{place}** ({found.severity}): {found.message} {found.suggestion}".rstrip())
            lines.append(f"  - Rule `{found.rule_id}`, for {_plain(', '.join(item.requirements))}")
            if item.accepted_reason is not None:
                lines.append(f"  - Accepted: {_plain(item.accepted_reason)}")
        lines.append("")

    add_findings("Findings", [item for item in report.findings if item.accepted_reason is None])
    add_findings("Accepted findings", [item for item in report.findings if item.accepted_reason is not None])
    gaps = [item for item in report.files if item.coverage != "full"]
    if gaps:
        lines += ["## Files that weren't fully checked", ""]
        lines += [f"- {_plain(item.path)}: {item.reason}" for item in gaps]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
