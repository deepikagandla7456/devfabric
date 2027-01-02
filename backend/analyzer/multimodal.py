"""Multi-modal code analysis combining code, comments, documentation, and commit history.

This module runs completely locally with zero external API requirements,
reusing DevFabric's built-in ``RuleRegistry`` and ``backend.js_parser`` lexer.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence

from backend.analyzer.registry import Finding
from backend.analyzer.rules import default_registry
from backend.js_parser import analyze_structure, tokenize as js_tokenize

AlignmentStatus = Literal["aligned", "needs_attention", "at_risk"]
InsightSeverity = Literal["info", "warning", "error"]
ModalityName = Literal["code", "comments", "documentation", "commit_history"]

_SEVERITY_ORDER: dict[str, int] = {"error": 0, "warning": 1, "info": 2}

_COMMENT_MARKERS = (
    "SECURITY",
    "FIXME",
    "BUG",
    "HACK",
    "XXX",
    "DEPRECATED",
    "TODO",
    "WARNING",
    "NOTE",
)
_MARKER_PATTERN = re.compile(
    r"\b(" + "|".join(_COMMENT_MARKERS) + r")\b",
    re.IGNORECASE,
)

_SECURITY_KEYWORDS = frozenset(
    {
        "security",
        "vuln",
        "vulnerability",
        "xss",
        "sqli",
        "injection",
        "csrf",
        "ssrf",
        "auth",
        "token",
        "secret",
        "password",
        "credential",
        "sanitize",
        "escape",
        "eval",
        "exec",
        "cve",
        "exploit",
    }
)
_FIX_KEYWORDS = frozenset({"fix", "bug", "bugfix", "hotfix", "patch", "crash", "regression"})
_DEPRECATION_KEYWORDS = frozenset({"deprecate", "deprecated", "deprecation", "legacy", "workaround", "hack", "temp", "temporary"})

_SECURITY_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(k) for k in sorted(_SECURITY_KEYWORDS)) + r")\b",
    re.IGNORECASE,
)
_FIX_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(k) for k in sorted(_FIX_KEYWORDS)) + r")\b",
    re.IGNORECASE,
)
_DEPRECATION_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(k) for k in sorted(_DEPRECATION_KEYWORDS)) + r")\b",
    re.IGNORECASE,
)

_CONVENTIONAL_COMMIT_RE = re.compile(
    r"^(?P<type>[a-zA-Z]+)(?:\((?P<scope>[^)]+)\))?(?P<breaking>!)?:\s*(?P<subject>.+)$"
)
_ISSUE_REF_RE = re.compile(r"#(\d+)")
_BACKTICK_IDENT_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)\s*(?:\(\))?`")
_MARKDOWN_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$", re.MULTILINE)
_WORD_IDENT_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b")

# Common English/code prose words ignored when matching backticked/doc references.
_STOP_WORDS = frozenset(
    {
        "true", "false", "none", "null", "undefined", "self", "cls", "this",
        "return", "returns", "async", "await", "import", "export", "from",
        "const", "let", "var", "def", "class", "function", "list", "dict",
        "set", "str", "int", "float", "bool", "any", "void", "string",
        "number", "boolean", "object", "array", "error", "warning", "info",
        "note", "todo", "fixme", "hack", "http", "https", "json", "yaml",
        "api", "cli", "sdk", "url", "uri", "env", "git", "post", "get",
        "put", "delete", "patch", "head", "options", "pip", "npm", "pytest",
        "python", "javascript", "typescript", "node", "react", "fastapi",
    }
)


@dataclass(frozen=True)
class CommitRecord:
    """Normalized commit metadata supplied to multi-modal analysis."""

    message: str
    sha: str = ""
    author: str = ""
    date: str = ""


@dataclass(frozen=True)
class SymbolInfo:
    """A function, method, or class extracted from source code."""

    name: str
    kind: Literal["function", "method", "class"]
    line: int
    has_docstring: bool = False
    is_public: bool = True
    is_async: bool = False
    params: tuple[str, ...] = ()
    docstring_preview: str = ""


@dataclass(frozen=True)
class CodeModalityReport:
    """Structured facts extracted from the source code modality."""

    language: str
    total_lines: int
    code_lines: int
    blank_lines: int
    syntax_error: Optional[str]
    symbols: tuple[SymbolInfo, ...]
    imports: tuple[str, ...]
    findings: tuple[Finding, ...]
    findings_by_severity: dict[str, int]


@dataclass(frozen=True)
class CommentItem:
    """A single comment extracted from source code."""

    line: int
    text: str
    kind: Literal["line", "block"]
    markers: tuple[str, ...] = ()


@dataclass(frozen=True)
class CommentsModalityReport:
    """Structured facts extracted from the comments modality."""

    total_comments: int
    comment_lines: int
    comment_ratio: float
    marker_counts: dict[str, int]
    items: tuple[CommentItem, ...]


@dataclass(frozen=True)
class DocumentationModalityReport:
    """Structured facts extracted from docstrings and external documentation."""

    external_doc_present: bool
    external_doc_length: int
    headings: tuple[str, ...]
    documented_symbols: tuple[str, ...]
    undocumented_public_symbols: tuple[str, ...]
    referenced_identifiers: tuple[str, ...]
    unmatched_references: tuple[str, ...]
    coverage_ratio: float


@dataclass(frozen=True)
class CommitSummary:
    """Parsed view of a single commit message."""

    sha: str
    author: str
    date: str
    subject: str
    commit_type: str
    scope: str
    breaking: bool
    issue_refs: tuple[str, ...]
    mentioned_symbols: tuple[str, ...]


@dataclass(frozen=True)
class CommitHistoryModalityReport:
    """Structured facts extracted from the commit history modality."""

    commit_count: int
    type_counts: dict[str, int]
    breaking_changes: int
    fix_commits: int
    security_commits: int
    doc_commits: int
    issue_refs: tuple[str, ...]
    mentioned_symbols: tuple[str, ...]
    themes: tuple[str, ...]
    commits: tuple[CommitSummary, ...]


@dataclass(frozen=True)
class CrossModalInsight:
    """An actionable insight synthesized across one or more modalities."""

    category: str
    severity: InsightSeverity
    title: str
    message: str
    modalities: tuple[ModalityName, ...]
    symbols: tuple[str, ...] = ()
    lines: tuple[int, ...] = ()
    suggestion: str = ""


@dataclass(frozen=True)
class MultiModalScores:
    """Normalized 0-100 health scores across modalities."""

    code_health: int
    comment_health: int
    documentation_coverage: int
    history_stability: int
    overall_score: int


@dataclass(frozen=True)
class MultiModalAnalysisReport:
    """Unified multi-modal analysis report."""

    language: str
    alignment_status: AlignmentStatus
    summary: str
    modalities_present: tuple[ModalityName, ...]
    scores: MultiModalScores
    code: CodeModalityReport
    comments: CommentsModalityReport
    documentation: DocumentationModalityReport
    commit_history: CommitHistoryModalityReport
    insights: tuple[CrossModalInsight, ...]
    metadata: dict[str, object] = field(default_factory=dict)


def _clamp_score(value: float) -> int:
    return max(0, min(100, round(value)))


def _is_public_name(name: str) -> bool:
    return not name.startswith("_") and not name.startswith("#")


def _extract_python_code(
    code: str,
) -> tuple[list[SymbolInfo], list[str], Optional[str]]:
    symbols: list[SymbolInfo] = []
    imports: list[str] = []
    syntax_error: Optional[str] = None

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        msg = f"Line {exc.lineno}: {exc.msg}" if exc.lineno else str(exc.msg)
        return symbols, imports, msg

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imports.append(f"{'.' * node.level}{module}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node) or ""
            params = tuple(arg.arg for arg in node.args.args)
            symbols.append(
                SymbolInfo(
                    name=node.name,
                    kind="function",
                    line=node.lineno,
                    has_docstring=bool(doc.strip()),
                    is_public=_is_public_name(node.name),
                    is_async=isinstance(node, ast.AsyncFunctionDef),
                    params=params,
                    docstring_preview=doc.splitlines()[0][:120] if doc.strip() else "",
                )
            )
        elif isinstance(node, ast.ClassDef):
            doc = ast.get_docstring(node) or ""
            symbols.append(
                SymbolInfo(
                    name=node.name,
                    kind="class",
                    line=node.lineno,
                    has_docstring=bool(doc.strip()),
                    is_public=_is_public_name(node.name),
                    docstring_preview=doc.splitlines()[0][:120] if doc.strip() else "",
                )
            )
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    m_doc = ast.get_docstring(item) or ""
                    m_params = tuple(arg.arg for arg in item.args.args if arg.arg != "self")
                    is_dunder = item.name.startswith("__") and item.name.endswith("__")
                    symbols.append(
                        SymbolInfo(
                            name=f"{node.name}.{item.name}",
                            kind="method",
                            line=item.lineno,
                            has_docstring=bool(m_doc.strip()),
                            is_public=(not item.name.startswith("_")) or is_dunder and item.name == "__init__",
                            is_async=isinstance(item, ast.AsyncFunctionDef),
                            params=m_params,
                            docstring_preview=m_doc.splitlines()[0][:120] if m_doc.strip() else "",
                        )
                    )

    return symbols, imports, syntax_error


def _find_preceding_jsdoc(lines: list[str], decl_line: int) -> str:
    """Return a JSDoc block comment immediately preceding ``decl_line`` (1-indexed)."""
    idx = decl_line - 2
    while idx >= 0 and not lines[idx].strip():
        idx -= 1
    if idx < 0 or not lines[idx].rstrip().endswith("*/"):
        return ""
    block: list[str] = []
    while idx >= 0:
        line = lines[idx]
        block.append(line)
        if "/**" in line:
            block.reverse()
            cleaned = [
                re.sub(r"^\s*(?:/\*\*|\*/?|\*)\s?", "", b).strip()
                for b in block
            ]
            return " ".join(part for part in cleaned if part and not part.startswith("*/"))[:120]
        if "/*" in line:
            return ""
        idx -= 1
    return ""


def _extract_js_ts_code(
    code: str,
) -> tuple[list[SymbolInfo], list[str], Optional[str]]:
    structure = analyze_structure(code)
    lines = code.splitlines()
    symbols: list[SymbolInfo] = []

    for cls in structure.classes:
        jsdoc = _find_preceding_jsdoc(lines, cls.line)
        symbols.append(
            SymbolInfo(
                name=cls.name,
                kind="class",
                line=cls.line,
                has_docstring=bool(jsdoc),
                is_public=_is_public_name(cls.name),
                docstring_preview=jsdoc,
            )
        )
        for method_name in cls.methods:
            symbols.append(
                SymbolInfo(
                    name=f"{cls.name}.{method_name}",
                    kind="method",
                    line=cls.line,
                    has_docstring=False,
                    is_public=_is_public_name(method_name),
                )
            )

    for func in structure.functions:
        jsdoc = _find_preceding_jsdoc(lines, func.line)
        symbols.append(
            SymbolInfo(
                name=func.name,
                kind="function",
                line=func.line,
                has_docstring=bool(jsdoc),
                is_public=_is_public_name(func.name),
                is_async=func.is_async,
                docstring_preview=jsdoc,
            )
        )

    syntax_error = (
        "; ".join(f"Line {err.line}: {err.message}" for err in structure.errors)
        if not structure.ok and structure.errors
        else None
    )
    return symbols, list(structure.imports), syntax_error


def _extract_comments(code: str, language: str) -> CommentsModalityReport:
    raw_comments: list[tuple[int, str, Literal["line", "block"]]] = []

    if language == "python":
        try:
            tokens = tokenize.generate_tokens(io.StringIO(code).readline)
            for tok in tokens:
                if tok.type == tokenize.COMMENT:
                    text = tok.string.lstrip("#").strip()
                    if text:
                        raw_comments.append((tok.start[0], text, "line"))
        except (tokenize.TokenError, IndentationError):
            for idx, line in enumerate(code.splitlines(), start=1):
                stripped = line.strip()
                if stripped.startswith("#"):
                    text = stripped.lstrip("#").strip()
                    if text:
                        raw_comments.append((idx, text, "line"))
    elif language in {"javascript", "typescript"}:
        for tok in js_tokenize(code):
            if tok.kind != "comment":
                continue
            if tok.value.startswith("//"):
                text = tok.value[2:].strip()
                if text:
                    raw_comments.append((tok.line, text, "line"))
            elif tok.value.startswith("/*"):
                inner = tok.value[2:-2] if tok.value.endswith("*/") else tok.value[2:]
                cleaned_lines = [
                    re.sub(r"^\s*\*?\s?", "", ln).strip()
                    for ln in inner.splitlines()
                ]
                text = " ".join(ln for ln in cleaned_lines if ln)
                if text:
                    raw_comments.append((tok.line, text, "block"))
    else:
        for idx, line in enumerate(code.splitlines(), start=1):
            match = re.search(r"(?://|#)\s*(.+)$", line)
            if match:
                text = match.group(1).strip()
                if text:
                    raw_comments.append((idx, text, "line"))

    items: list[CommentItem] = []
    marker_counter: Counter[str] = Counter()
    comment_line_numbers: set[int] = set()

    for line_no, text, kind in raw_comments:
        comment_line_numbers.add(line_no)
        found_markers: list[str] = []
        for match in _MARKER_PATTERN.finditer(text):
            marker = match.group(1).upper()
            if marker not in found_markers:
                found_markers.append(marker)
            marker_counter[marker] += 1
        items.append(
            CommentItem(
                line=line_no,
                text=text,
                kind=kind,
                markers=tuple(found_markers),
            )
        )

    non_blank_lines = sum(1 for ln in code.splitlines() if ln.strip())
    ratio = round(len(comment_line_numbers) / max(non_blank_lines, 1), 3)

    return CommentsModalityReport(
        total_comments=len(items),
        comment_lines=len(comment_line_numbers),
        comment_ratio=ratio,
        marker_counts=dict(marker_counter),
        items=tuple(items),
    )


def _analyze_documentation(
    symbols: Sequence[SymbolInfo],
    external_doc: str,
) -> DocumentationModalityReport:
    cleaned_doc = external_doc.strip()
    headings = tuple(m.group(1).strip() for m in _MARKDOWN_HEADING_RE.finditer(cleaned_doc))

    raw_refs: list[str] = []
    for match in _BACKTICK_IDENT_RE.finditer(cleaned_doc):
        ident = match.group(1)
        if ident.lower() not in _STOP_WORDS and ident not in raw_refs:
            raw_refs.append(ident)

    doc_tokens_lower = {
        tok.lower() for tok in _WORD_IDENT_RE.findall(cleaned_doc)
    }

    symbol_short_names: set[str] = set()
    for sym in symbols:
        short = sym.name.split(".")[-1]
        symbol_short_names.add(sym.name)
        symbol_short_names.add(short)

    documented: list[str] = []
    undocumented_public: list[str] = []
    for sym in symbols:
        short = sym.name.split(".")[-1]
        in_external_doc = (
            cleaned_doc
            and (sym.name.lower() in doc_tokens_lower or short.lower() in doc_tokens_lower)
        )
        if sym.has_docstring or in_external_doc:
            documented.append(sym.name)
        elif sym.is_public:
            undocumented_public.append(sym.name)

    unmatched_refs = [
        ref
        for ref in raw_refs
        if ref not in symbol_short_names and len(ref) >= 3
    ]

    public_total = sum(1 for sym in symbols if sym.is_public)
    documented_public = public_total - len(undocumented_public)
    if public_total > 0:
        coverage = round(documented_public / public_total, 3)
    elif cleaned_doc or documented:
        coverage = 1.0
    else:
        coverage = 0.0

    return DocumentationModalityReport(
        external_doc_present=bool(cleaned_doc),
        external_doc_length=len(cleaned_doc),
        headings=headings,
        documented_symbols=tuple(documented),
        undocumented_public_symbols=tuple(undocumented_public),
        referenced_identifiers=tuple(raw_refs),
        unmatched_references=tuple(unmatched_refs),
        coverage_ratio=coverage,
    )


def _normalize_commits(
    commits: Sequence[CommitRecord | str],
) -> list[CommitRecord]:
    normalized: list[CommitRecord] = []
    for entry in commits:
        if isinstance(entry, CommitRecord):
            if entry.message.strip():
                normalized.append(entry)
        elif isinstance(entry, str) and entry.strip():
            normalized.append(CommitRecord(message=entry.strip()))
    return normalized


def _classify_commit_type(subject: str) -> str:
    lower = subject.lower()
    if _SECURITY_RE.search(lower):
        return "security"
    if _FIX_RE.search(lower):
        return "fix"
    if re.search(r"\b(doc|docs|docstring|readme|comment)\b", lower):
        return "docs"
    if re.search(r"\b(refactor|cleanup|clean up|restructure|rename)\b", lower):
        return "refactor"
    if re.search(r"\b(perf|optimize|speed|latency|cache)\b", lower):
        return "perf"
    if re.search(r"\b(test|tests|coverage|spec)\b", lower):
        return "test"
    if re.search(r"\b(add|feat|feature|implement|support|introduce)\b", lower):
        return "feat"
    return "other"


def _analyze_commits(
    raw_commits: Sequence[CommitRecord | str],
    symbols: Sequence[SymbolInfo],
) -> CommitHistoryModalityReport:
    records = _normalize_commits(raw_commits)
    symbol_map: dict[str, str] = {}
    for sym in symbols:
        symbol_map[sym.name.lower()] = sym.name
        symbol_map[sym.name.split(".")[-1].lower()] = sym.name

    summaries: list[CommitSummary] = []
    type_counts: Counter[str] = Counter()
    all_issues: list[str] = []
    all_mentioned_symbols: list[str] = []
    breaking_count = 0
    fix_count = 0
    security_count = 0
    doc_count = 0

    for record in records:
        first_line = record.message.strip().splitlines()[0].strip()
        full_lower = record.message.lower()
        match = _CONVENTIONAL_COMMIT_RE.match(first_line)
        if match:
            commit_type = match.group("type").lower()
            scope = (match.group("scope") or "").strip()
            breaking = bool(match.group("breaking")) or "breaking change" in full_lower
            subject = match.group("subject").strip()
        else:
            commit_type = _classify_commit_type(first_line)
            scope = ""
            breaking = "breaking change" in full_lower or "breaking:" in full_lower
            subject = first_line

        issue_refs = tuple(f"#{m.group(1)}" for m in _ISSUE_REF_RE.finditer(record.message))
        for ref in issue_refs:
            if ref not in all_issues:
                all_issues.append(ref)

        mentioned: list[str] = []
        for word in _WORD_IDENT_RE.findall(record.message):
            canonical = symbol_map.get(word.lower())
            if canonical and canonical not in mentioned:
                mentioned.append(canonical)
            if canonical and canonical not in all_mentioned_symbols:
                all_mentioned_symbols.append(canonical)

        type_counts[commit_type] += 1
        if breaking:
            breaking_count += 1
        if commit_type == "fix" or _FIX_RE.search(record.message):
            fix_count += 1
        if commit_type == "security" or _SECURITY_RE.search(record.message):
            security_count += 1
        if commit_type == "docs" or re.search(r"\b(doc|docs|docstring|readme)\b", full_lower):
            doc_count += 1

        summaries.append(
            CommitSummary(
                sha=record.sha,
                author=record.author,
                date=record.date,
                subject=subject,
                commit_type=commit_type,
                scope=scope,
                breaking=breaking,
                issue_refs=issue_refs,
                mentioned_symbols=tuple(mentioned),
            )
        )

    themes: list[str] = []
    if security_count > 0:
        themes.append("security")
    if fix_count > 0:
        themes.append("stability")
    if type_counts.get("feat", 0) > 0:
        themes.append("feature-development")
    if type_counts.get("refactor", 0) > 0:
        themes.append("refactoring")
    if doc_count > 0:
        themes.append("documentation")

    return CommitHistoryModalityReport(
        commit_count=len(summaries),
        type_counts=dict(type_counts),
        breaking_changes=breaking_count,
        fix_commits=fix_count,
        security_commits=security_count,
        doc_commits=doc_count,
        issue_refs=tuple(all_issues),
        mentioned_symbols=tuple(all_mentioned_symbols),
        themes=tuple(themes),
        commits=tuple(summaries),
    )


def _build_insights(
    code: CodeModalityReport,
    comments: CommentsModalityReport,
    docs: DocumentationModalityReport,
    history: CommitHistoryModalityReport,
) -> list[CrossModalInsight]:
    insights: list[CrossModalInsight] = []

    if code.syntax_error:
        insights.append(
            CrossModalInsight(
                category="syntax",
                severity="error",
                title="Syntax error limits multi-modal analysis",
                message=f"Source code could not be fully parsed: {code.syntax_error}",
                modalities=("code",),
                suggestion="Fix the syntax error so symbol, docstring, and cross-modal checks are accurate.",
            )
        )

    # 1. Stale or drifted external documentation references.
    if docs.external_doc_present and docs.unmatched_references and code.symbols:
        refs = tuple(docs.unmatched_references[:8])
        insights.append(
            CrossModalInsight(
                category="doc-drift",
                severity="warning",
                title="Documentation references missing symbols",
                message=(
                    "External documentation mentions identifier(s) not defined in the submitted code: "
                    + ", ".join(f"`{r}`" for r in refs)
                    + "."
                ),
                modalities=("code", "documentation"),
                symbols=refs,
                suggestion="Verify whether those symbols were renamed, removed, or live in another module.",
            )
        )

    # 2. Undocumented public symbols (elevated if commits touch them).
    if docs.undocumented_public_symbols:
        history_symbols = set(history.mentioned_symbols)
        touched = tuple(s for s in docs.undocumented_public_symbols if s in history_symbols)
        if touched:
            insights.append(
                CrossModalInsight(
                    category="undocumented-changed-symbol",
                    severity="warning",
                    title="Recently modified public symbols lack documentation",
                    message=(
                        "Commit history mentions public symbol(s) without docstrings or doc coverage: "
                        + ", ".join(f"`{s}`" for s in touched)
                        + "."
                    ),
                    modalities=("code", "documentation", "commit_history"),
                    symbols=touched,
                    suggestion="Document the updated behavior and parameters to prevent knowledge drift.",
                )
            )
        else:
            missing = tuple(docs.undocumented_public_symbols[:8])
            insights.append(
                CrossModalInsight(
                    category="doc-coverage",
                    severity="info",
                    title="Public symbols missing documentation",
                    message=(
                        f"{len(docs.undocumented_public_symbols)} public symbol(s) have no docstring or matching doc reference: "
                        + ", ".join(f"`{s}`" for s in missing)
                        + "."
                    ),
                    modalities=("code", "documentation"),
                    symbols=missing,
                    suggestion="Add concise docstrings or JSDoc comments for public APIs.",
                )
            )

    # 3. Action-marker comments near static analyzer findings.
    finding_lines = {f.line for f in code.findings if f.line is not None}
    overlapping_comments: list[CommentItem] = []
    for item in comments.items:
        if not item.markers:
            continue
        if any(abs(item.line - fl) <= 5 for fl in finding_lines):
            overlapping_comments.append(item)

    if overlapping_comments:
        lines = tuple(sorted({c.line for c in overlapping_comments}))
        markers = sorted({m for c in overlapping_comments for m in c.markers})
        insights.append(
            CrossModalInsight(
                category="comment-finding-overlap",
                severity="warning",
                title="Action comments overlap with analyzer findings",
                message=(
                    f"Found {', '.join(markers)} comment(s) within 5 lines of static analysis findings "
                    f"(line(s) {', '.join(str(l) for l in lines)})."
                ),
                modalities=("code", "comments"),
                lines=lines,
                suggestion="Prioritize resolving these lines because both comments and code checks signal risk.",
            )
        )

    # 4. High-risk comment markers (even without nearby finding).
    risk_markers = sum(comments.marker_counts.get(k, 0) for k in ("FIXME", "BUG", "HACK", "SECURITY"))
    if risk_markers > 0 and not overlapping_comments:
        lines = tuple(
            sorted(
                c.line
                for c in comments.items
                if any(m in {"FIXME", "BUG", "HACK", "SECURITY"} for m in c.markers)
            )
        )
        insights.append(
            CrossModalInsight(
                category="comment-debt",
                severity="warning",
                title="Unresolved risk markers in comments",
                message=f"Found {risk_markers} FIXME/BUG/HACK/SECURITY comment marker(s) requiring attention.",
                modalities=("comments",),
                lines=lines,
                suggestion="Convert critical inline markers into tracked issues or resolve them directly.",
            )
        )

    # 5. Deprecation / workaround comments corroborated by commit history.
    has_dep_comment = any(
        any(m in {"DEPRECATED", "HACK"} for m in c.markers)
        or _DEPRECATION_RE.search(c.text)
        for c in comments.items
    )
    has_dep_commit = any(
        _DEPRECATION_RE.search(c.subject)
        for c in history.commits
    )
    if has_dep_comment and has_dep_commit:
        insights.append(
            CrossModalInsight(
                category="deprecation-alignment",
                severity="warning",
                title="Workaround or deprecation spans comments and commits",
                message="Both source comments and commit history indicate deprecated logic or temporary workarounds.",
                modalities=("comments", "commit_history"),
                suggestion="Plan a cleanup or migration task before further changes compound the workaround.",
            )
        )

    # 6. Breaking / feature commits without corresponding documentation updates.
    if history.commit_count > 0 and (history.breaking_changes > 0 or history.type_counts.get("feat", 0) > 0):
        if history.doc_commits == 0 and docs.coverage_ratio < 0.7:
            insights.append(
                CrossModalInsight(
                    category="commit-doc-gap",
                    severity="warning",
                    title="Feature or breaking commits without documentation updates",
                    message=(
                        f"Commit history includes {history.type_counts.get('feat', 0)} feature and "
                        f"{history.breaking_changes} breaking change(s), with 0 docs commits and "
                        f"{round(docs.coverage_ratio * 100)}% documentation coverage."
                    ),
                    modalities=("code", "documentation", "commit_history"),
                    suggestion="Update docstrings and external docs alongside feature or breaking changes.",
                )
            )

    # 7. Recurring fix hotspots referenced across multiple fix commits.
    if history.fix_commits >= 2:
        sym_fix_counts: Counter[str] = Counter()
        for commit in history.commits:
            if commit.commit_type == "fix" or _FIX_RE.search(commit.subject):
                for sym in commit.mentioned_symbols:
                    sym_fix_counts[sym] += 1
        hotspots = tuple(sym for sym, cnt in sym_fix_counts.items() if cnt >= 2)
        if hotspots:
            insights.append(
                CrossModalInsight(
                    category="fix-hotspot",
                    severity="warning",
                    title="Recurring bug-fix hotspot detected",
                    message=(
                        "Multiple fix commits reference the same symbol(s): "
                        + ", ".join(f"`{s}`" for s in hotspots)
                        + "."
                    ),
                    modalities=("code", "commit_history"),
                    symbols=hotspots,
                    suggestion="Add targeted regression tests and consider simplifying these frequently patched units.",
                )
            )
        elif code.findings:
            insights.append(
                CrossModalInsight(
                    category="stability-risk",
                    severity="info",
                    title="Frequent fixes paired with active code findings",
                    message=(
                        f"History shows {history.fix_commits} fix commits while static analysis "
                        f"reports {len(code.findings)} finding(s) in the current code."
                    ),
                    modalities=("code", "commit_history"),
                    suggestion="Address the current static findings to reduce future regression churn.",
                )
            )

    # 8. Security signal correlation across modalities.
    sec_finding_lines = tuple(
        sorted(
            f.line
            for f in code.findings
            if f.line is not None and _SECURITY_RE.search(f"{f.rule_id} {f.message}")
        )
    )
    has_sec_finding = bool(sec_finding_lines) or any(
        _SECURITY_RE.search(f"{f.rule_id} {f.message}") for f in code.findings
    )
    has_sec_comment = any(
        "SECURITY" in c.markers or _SECURITY_RE.search(c.text) for c in comments.items
    )
    has_sec_commit = history.security_commits > 0
    sec_modalities: list[ModalityName] = []
    if has_sec_finding:
        sec_modalities.append("code")
    if has_sec_comment:
        sec_modalities.append("comments")
    if has_sec_commit:
        sec_modalities.append("commit_history")
    if len(sec_modalities) >= 2:
        insights.append(
            CrossModalInsight(
                category="security-correlation",
                severity="error",
                title="Security signals correlated across multiple modalities",
                message=(
                    "Security-related indicators appear together in: "
                    + ", ".join(sec_modalities)
                    + "."
                ),
                modalities=tuple(sec_modalities),
                lines=sec_finding_lines,
                suggestion="Perform a focused security review and verify fixes with dedicated security tests.",
            )
        )

    # 9. Sparse comments on substantial code.
    if code.code_lines >= 40 and comments.comment_lines == 0:
        insights.append(
            CrossModalInsight(
                category="comment-density",
                severity="info",
                title="No inline comments in substantial code block",
                message=f"Code has {code.code_lines} non-blank lines with no inline or block comments.",
                modalities=("code", "comments"),
                suggestion="Add brief comments explaining non-obvious decisions, invariants, or edge cases.",
            )
        )

    insights.sort(key=lambda item: (_SEVERITY_ORDER.get(item.severity, 9), item.title))
    return insights


def _compute_scores(
    code: CodeModalityReport,
    comments: CommentsModalityReport,
    docs: DocumentationModalityReport,
    history: CommitHistoryModalityReport,
    modalities_present: Sequence[ModalityName],
) -> MultiModalScores:
    # Code health: start at 100, deduct by finding severity & syntax errors.
    code_score = 100.0
    if code.syntax_error:
        code_score -= 40
    code_score -= code.findings_by_severity.get("error", 0) * 18
    code_score -= code.findings_by_severity.get("warning", 0) * 8
    code_score -= code.findings_by_severity.get("info", 0) * 2
    code_health = _clamp_score(code_score)

    # Comment health: penalize unresolved risk markers and un-commented large files.
    comment_score = 90.0
    if comments.total_comments == 0 and code.code_lines >= 40:
        comment_score -= 20
    comment_score -= comments.marker_counts.get("FIXME", 0) * 10
    comment_score -= comments.marker_counts.get("BUG", 0) * 12
    comment_score -= comments.marker_counts.get("HACK", 0) * 8
    comment_score -= comments.marker_counts.get("SECURITY", 0) * 10
    comment_score -= comments.marker_counts.get("TODO", 0) * 3
    if 0.05 <= comments.comment_ratio <= 0.35:
        comment_score += 10
    comment_health = _clamp_score(comment_score)

    # Documentation coverage.
    documentation_coverage = _clamp_score(docs.coverage_ratio * 100)
    if docs.external_doc_present and docs.unmatched_references:
        documentation_coverage = _clamp_score(
            documentation_coverage - min(25, len(docs.unmatched_references) * 5)
        )

    # History stability.
    if history.commit_count == 0:
        history_stability = 100
    else:
        hist_score = 95.0
        hist_score -= history.breaking_changes * 10
        fix_ratio = history.fix_commits / history.commit_count
        hist_score -= fix_ratio * 30
        if history.doc_commits > 0:
            hist_score += 5
        history_stability = _clamp_score(hist_score)

    # Weighted average over present modalities.
    weights: dict[ModalityName, tuple[int, float]] = {
        "code": (code_health, 0.40),
        "comments": (comment_health, 0.15),
        "documentation": (documentation_coverage, 0.25),
        "commit_history": (history_stability, 0.20),
    }
    total_weight = sum(weights[m][1] for m in modalities_present) or 1.0
    overall = sum(weights[m][0] * weights[m][1] for m in modalities_present) / total_weight

    return MultiModalScores(
        code_health=code_health,
        comment_health=comment_health,
        documentation_coverage=documentation_coverage,
        history_stability=history_stability,
        overall_score=_clamp_score(overall),
    )


def analyze_multimodal(
    code: str,
    language: str = "python",
    *,
    documentation: str = "",
    commit_messages: Sequence[CommitRecord | str] = (),
    query: str = "",
    include_rule_findings: bool = True,
) -> MultiModalAnalysisReport:
    """Analyze code together with comments, documentation, and commit history."""
    normalized_lang = language.strip().lower() or "python"
    lines = code.splitlines()
    blank_lines = sum(1 for ln in lines if not ln.strip())

    if normalized_lang == "python":
        symbols, imports, syntax_error = _extract_python_code(code)
    elif normalized_lang in {"javascript", "typescript"}:
        symbols, imports, syntax_error = _extract_js_ts_code(code)
    else:
        symbols, imports, syntax_error = [], [], None

    findings: list[Finding] = (
        default_registry.run(code, language=normalized_lang, query=query)
        if include_rule_findings
        else []
    )
    severity_counts: dict[str, int] = {"info": 0, "warning": 0, "error": 0}
    for finding in findings:
        severity_counts[finding.severity] = severity_counts.get(finding.severity, 0) + 1

    code_report = CodeModalityReport(
        language=normalized_lang,
        total_lines=len(lines),
        code_lines=len(lines) - blank_lines,
        blank_lines=blank_lines,
        syntax_error=syntax_error,
        symbols=tuple(symbols),
        imports=tuple(imports),
        findings=tuple(findings),
        findings_by_severity=severity_counts,
    )

    comments_report = _extract_comments(code, normalized_lang)
    docs_report = _analyze_documentation(symbols, documentation)
    history_report = _analyze_commits(commit_messages, symbols)

    modalities_present: list[ModalityName] = ["code"]
    if comments_report.total_comments > 0:
        modalities_present.append("comments")
    if docs_report.external_doc_present or docs_report.documented_symbols:
        modalities_present.append("documentation")
    if history_report.commit_count > 0:
        modalities_present.append("commit_history")

    insights = _build_insights(code_report, comments_report, docs_report, history_report)
    scores = _compute_scores(
        code_report,
        comments_report,
        docs_report,
        history_report,
        modalities_present,
    )

    error_insights = sum(1 for item in insights if item.severity == "error")
    warning_insights = sum(1 for item in insights if item.severity == "warning")
    if error_insights > 0 or scores.overall_score < 55:
        alignment_status: AlignmentStatus = "at_risk"
    elif warning_insights > 0 or scores.overall_score < 80:
        alignment_status = "needs_attention"
    else:
        alignment_status = "aligned"

    summary = (
        f"Analyzed {len(modalities_present)} modality(ies) ({', '.join(modalities_present)}) "
        f"for {normalized_lang}: overall score {scores.overall_score}/100 ({alignment_status}), "
        f"{len(insights)} cross-modal insight(s), {len(findings)} code finding(s)."
    )

    return MultiModalAnalysisReport(
        language=normalized_lang,
        alignment_status=alignment_status,
        summary=summary,
        modalities_present=tuple(modalities_present),
        scores=scores,
        code=code_report,
        comments=comments_report,
        documentation=docs_report,
        commit_history=history_report,
        insights=tuple(insights),
        metadata={
            "provider": "local-multimodal-analyzer",
            "modality_count": len(modalities_present),
            "symbol_count": len(symbols),
            "comment_count": comments_report.total_comments,
            "commit_count": history_report.commit_count,
            "finding_count": len(findings),
            "insight_count": len(insights),
        },
    )
