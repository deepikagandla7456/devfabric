"""Read-only Git version control integration for DevFabric analysis results.

Tracks static analysis findings across commits, branches, and tags with
``git blame`` annotations, per-commit deltas, and ref-to-ref comparisons.
Uses ``subprocess.run`` with ``shell=False`` and strict path/ref validation.
"""

from __future__ import annotations

import re
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional

from backend.analyzer.registry import Finding
from backend.analyzer.rules import default_registry

TrendDirection = Literal["improving", "stable", "degrading"]

_EXTENSION_LANGUAGES: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".go": "go",
}

_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/\-~^@]+$")
_GIT_TIMEOUT_SECONDS = 15


class VcsError(RuntimeError):
    """Raised when a Git command or VCS validation fails."""


@dataclass(frozen=True)
class GitRefInfo:
    """A branch or tag discovered in the repository."""

    name: str
    kind: Literal["branch", "tag"]
    commit_sha: str
    date: str = ""


@dataclass(frozen=True)
class BlameInfo:
    """``git blame`` attribution for a source line."""

    sha: str
    short_sha: str
    author: str
    email: str
    date: str
    summary: str = ""


@dataclass(frozen=True)
class AnnotatedFinding:
    """Static analyzer finding paired with optional ``git blame`` metadata."""

    rule_id: str
    severity: str
    message: str
    line: Optional[int]
    suggestion: str
    blame: Optional[BlameInfo] = None


@dataclass(frozen=True)
class CommitAnalysisPoint:
    """Analysis metrics captured at a single commit in file history."""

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
    rule_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class FileHistoryReport:
    """Analysis history of a file across commits with blame on latest findings."""

    file_path: str
    language: str
    ref: str
    commit_count: int
    trend: TrendDirection
    points: tuple[CommitAnalysisPoint, ...]
    latest_findings: tuple[AnnotatedFinding, ...]
    refs: tuple[GitRefInfo, ...]


@dataclass(frozen=True)
class RefComparisonReport:
    """Comparison of analysis findings for a file between two Git refs."""

    file_path: str
    language: str
    base_ref: str
    head_ref: str
    base_count: int
    head_count: int
    net_delta: int
    unchanged_count: int
    introduced: tuple[AnnotatedFinding, ...]
    resolved: tuple[AnnotatedFinding, ...]


def _validate_ref(ref: str) -> str:
    cleaned = ref.strip()
    if not cleaned:
        raise ValueError("Git ref must not be empty.")
    if cleaned.startswith("-"):
        raise ValueError(f"Invalid Git ref '{ref}': must not start with '-'.")
    if ".." in cleaned or "\x00" in cleaned or not _SAFE_REF_RE.match(cleaned):
        raise ValueError(f"Invalid Git ref '{ref}'.")
    return cleaned


def _validate_rel_path(file_path: str) -> str:
    if not file_path or not file_path.strip():
        raise ValueError("file_path must not be empty.")
    if "\x00" in file_path:
        raise ValueError("file_path must not contain null bytes.")
    normalized = file_path.strip().replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise ValueError(f"file_path '{file_path}' must be repository-relative.")
    if any(seg in ("", ".", "..") for seg in normalized.split("/")):
        raise ValueError(f"file_path '{file_path}' must not contain empty, '.', or '..' segments.")
    return normalized


def _infer_language(file_path: str, override: Optional[str] = None) -> str:
    if override and override.strip():
        return override.strip().lower()
    suffix = Path(file_path).suffix.lower()
    return _EXTENSION_LANGUAGES.get(suffix, "python")


def _run_git(repo_path: str | Path, args: list[str]) -> str:
    repo = Path(repo_path).resolve()
    if not repo.is_dir():
        raise VcsError(f"Repository path does not exist: {repo}")
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_GIT_TIMEOUT_SECONDS,
            shell=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VcsError(f"Failed to invoke git: {exc}") from exc

    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip() or "git command failed"
        raise VcsError(detail)
    return completed.stdout


def list_refs(repo_path: str | Path) -> list[GitRefInfo]:
    """List local branches and tags in ``repo_path``."""
    refs: list[GitRefInfo] = []
    for ref_prefix, kind in (("refs/heads", "branch"), ("refs/tags", "tag")):
        output = _run_git(
            repo_path,
            [
                "for-each-ref",
                "--format=%(refname:short)\t%(objectname)\t%(creatordate:iso-strict)",
                ref_prefix,
            ],
        )
        for line in output.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                refs.append(
                    GitRefInfo(
                        name=parts[0].strip(),
                        kind=kind,  # type: ignore[arg-type]
                        commit_sha=parts[1].strip(),
                        date=parts[2].strip() if len(parts) >= 3 else "",
                    )
                )
    return refs


def _read_file_at_ref(repo_path: str | Path, file_path: str, ref: str) -> str:
    safe_ref = _validate_ref(ref)
    safe_path = _validate_rel_path(file_path)
    return _run_git(repo_path, ["show", f"{safe_ref}:{safe_path}"])


def get_file_blame(
    repo_path: str | Path,
    file_path: str,
    ref: str = "HEAD",
) -> dict[int, BlameInfo]:
    """Parse ``git blame --porcelain`` into a 1-indexed line -> ``BlameInfo`` map."""
    safe_ref = _validate_ref(ref)
    safe_path = _validate_rel_path(file_path)
    output = _run_git(repo_path, ["blame", "--porcelain", safe_ref, "--", safe_path])

    commit_cache: dict[str, dict[str, str]] = {}
    result: dict[int, BlameInfo] = {}
    current_sha = ""
    current_line = 0

    for raw_line in output.splitlines():
        if raw_line.startswith("\t"):
            if current_sha and current_line > 0:
                meta = commit_cache.get(current_sha, {})
                result[current_line] = BlameInfo(
                    sha=current_sha,
                    short_sha=current_sha[:7],
                    author=meta.get("author", "unknown"),
                    email=meta.get("author-mail", "").strip("<>"),
                    date=meta.get("author-time", ""),
                    summary=meta.get("summary", ""),
                )
            continue

        header_match = re.match(r"^([0-9a-f]{40})\s+\d+\s+(\d+)", raw_line)
        if header_match:
            current_sha = header_match.group(1)
            current_line = int(header_match.group(2))
            commit_cache.setdefault(current_sha, {})
            continue

        if current_sha:
            key, _, val = raw_line.partition(" ")
            if key in ("author", "author-mail", "author-time", "summary"):
                commit_cache[current_sha][key] = val

    return result


def _annotate_findings(
    findings: list[Finding],
    blame_map: Optional[dict[int, BlameInfo]],
) -> tuple[AnnotatedFinding, ...]:
    annotated: list[AnnotatedFinding] = []
    for f in findings:
        blame = blame_map.get(f.line) if (blame_map and f.line is not None) else None
        annotated.append(
            AnnotatedFinding(
                rule_id=f.rule_id,
                severity=f.severity,
                message=f.message,
                line=f.line,
                suggestion=f.suggestion,
                blame=blame,
            )
        )
    return tuple(annotated)


def analyze_file_at_ref(
    repo_path: str | Path,
    file_path: str,
    *,
    ref: str = "HEAD",
    language: Optional[str] = None,
    include_blame: bool = True,
) -> tuple[str, tuple[AnnotatedFinding, ...]]:
    """Run DevFabric analyzer on ``file_path`` at ``ref`` with optional blame."""
    safe_ref = _validate_ref(ref)
    safe_path = _validate_rel_path(file_path)
    resolved_lang = _infer_language(safe_path, language)

    content = _read_file_at_ref(repo_path, safe_path, safe_ref)
    findings = default_registry.run(content, language=resolved_lang)
    blame_map: Optional[dict[int, BlameInfo]] = None
    if include_blame and findings:
        try:
            blame_map = get_file_blame(repo_path, safe_path, safe_ref)
        except VcsError:
            blame_map = None
    return resolved_lang, _annotate_findings(findings, blame_map)


def analyze_file_history(
    repo_path: str | Path,
    file_path: str,
    *,
    ref: str = "HEAD",
    language: Optional[str] = None,
    max_commits: int = 20,
    include_blame: bool = True,
) -> FileHistoryReport:
    """Track analysis results for ``file_path`` across Git commit history."""
    if max_commits < 1 or max_commits > 100:
        raise ValueError("max_commits must be between 1 and 100.")
    safe_ref = _validate_ref(ref)
    safe_path = _validate_rel_path(file_path)
    resolved_lang = _infer_language(safe_path, language)

    log_output = _run_git(
        repo_path,
        [
            "log",
            f"-n{max_commits}",
            "--follow",
            "--format=%H\t%an\t%aI\t%s",
            safe_ref,
            "--",
            safe_path,
        ],
    )
    entries = [line.split("\t", 3) for line in log_output.splitlines() if line.strip()]
    entries.reverse()  # Oldest -> newest for intuitive deltas

    points: list[CommitAnalysisPoint] = []
    prev_total: Optional[int] = None
    latest_findings: tuple[AnnotatedFinding, ...] = ()

    for idx, parts in enumerate(entries):
        if len(parts) < 4:
            continue
        sha, author, date, subject = parts
        try:
            content = _read_file_at_ref(repo_path, safe_path, sha)
        except VcsError:
            continue

        findings = default_registry.run(content, language=resolved_lang)
        sev = Counter(f.severity for f in findings)
        rule_counts = dict(Counter(f.rule_id for f in findings))
        total = len(findings)
        delta = 0 if prev_total is None else (total - prev_total)
        prev_total = total

        points.append(
            CommitAnalysisPoint(
                sha=sha,
                short_sha=sha[:7],
                author=author,
                date=date,
                subject=subject,
                findings_total=total,
                errors=sev.get("error", 0),
                warnings=sev.get("warning", 0),
                info=sev.get("info", 0),
                delta_from_previous=delta,
                rule_counts=rule_counts,
            )
        )

        if idx == len(entries) - 1:
            blame_map = None
            if include_blame and findings:
                try:
                    blame_map = get_file_blame(repo_path, safe_path, sha)
                except VcsError:
                    blame_map = None
            latest_findings = _annotate_findings(findings, blame_map)

    if len(points) >= 2:
        overall_delta = points[-1].findings_total - points[0].findings_total
        if overall_delta > 0:
            trend: TrendDirection = "degrading"
        elif overall_delta < 0:
            trend = "improving"
        else:
            trend = "stable"
    else:
        trend = "stable"

    try:
        refs = tuple(list_refs(repo_path))
    except VcsError:
        refs = ()

    return FileHistoryReport(
        file_path=safe_path,
        language=resolved_lang,
        ref=safe_ref,
        commit_count=len(points),
        trend=trend,
        points=tuple(points),
        latest_findings=latest_findings,
        refs=refs,
    )


def _finding_key(item: AnnotatedFinding) -> tuple[str, str]:
    return (item.rule_id, item.message)


def compare_refs(
    repo_path: str | Path,
    file_path: str,
    base_ref: str,
    head_ref: str = "HEAD",
    *,
    language: Optional[str] = None,
    include_blame: bool = True,
) -> RefComparisonReport:
    """Compare findings for ``file_path`` between ``base_ref`` and ``head_ref``."""
    safe_base = _validate_ref(base_ref)
    safe_head = _validate_ref(head_ref)
    safe_path = _validate_rel_path(file_path)

    resolved_lang, base_findings = analyze_file_at_ref(
        repo_path, safe_path, ref=safe_base, language=language, include_blame=False
    )
    _, head_findings = analyze_file_at_ref(
        repo_path, safe_path, ref=safe_head, language=resolved_lang, include_blame=include_blame
    )

    base_counter = Counter(_finding_key(f) for f in base_findings)
    head_counter = Counter(_finding_key(f) for f in head_findings)

    unchanged_count = sum((base_counter & head_counter).values())

    remaining_base = Counter(base_counter)
    introduced: list[AnnotatedFinding] = []
    for item in head_findings:
        key = _finding_key(item)
        if remaining_base[key] > 0:
            remaining_base[key] -= 1
        else:
            introduced.append(item)

    remaining_head = Counter(head_counter)
    resolved: list[AnnotatedFinding] = []
    for item in base_findings:
        key = _finding_key(item)
        if remaining_head[key] > 0:
            remaining_head[key] -= 1
        else:
            resolved.append(item)

    return RefComparisonReport(
        file_path=safe_path,
        language=resolved_lang,
        base_ref=safe_base,
        head_ref=safe_head,
        base_count=len(base_findings),
        head_count=len(head_findings),
        net_delta=len(head_findings) - len(base_findings),
        unchanged_count=unchanged_count,
        introduced=tuple(introduced),
        resolved=tuple(resolved),
    )
