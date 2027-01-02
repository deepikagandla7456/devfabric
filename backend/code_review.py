"""Automated PR code review assistant for DevFabric."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class DiffFileChange:
    """Parsed changes for a single file in a PR or unified diff."""

    path: str
    added_lines: list[tuple[int, str]] = field(default_factory=list)
    removed_count: int = 0


@dataclass
class ReviewComment:
    """Inline or file-level automated PR review comment."""

    path: str
    line: Optional[int]
    severity: str  # "info" | "warning" | "error"
    category: str  # "security" | "correctness" | "maintainability" | "testing"
    message: str
    suggestion: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "line": self.line,
            "severity": self.severity,
            "category": self.category,
            "message": self.message,
            "suggestion": self.suggestion,
        }


_SECRET_PATTERNS = (
    re.compile(r"\b(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b"),
    re.compile(r"""(?:password|passwd|api_key|secret_key|token)\s*=\s*["'][^"']{6,}["']""", re.I),
)


def _infer_language(path: str) -> str:
    lower = path.lower()
    if lower.endswith(".py"):
        return "python"
    if lower.endswith((".ts", ".tsx")):
        return "typescript"
    if lower.endswith((".js", ".jsx", ".mjs", ".cjs")):
        return "javascript"
    return "generic"


def _is_test_file(path: str) -> bool:
    lower = path.replace("\\", "/").lower()
    name = lower.rsplit("/", 1)[-1]
    return (
        "/tests/" in lower
        or "/test/" in lower
        or name.startswith("test_")
        or ".test." in name
        or ".spec." in name
    )


def parse_unified_diff(diff_text: str) -> list[DiffFileChange]:
    """Parse a unified git diff into per-file added lines and removal counts."""
    files: list[DiffFileChange] = []
    current: Optional[DiffFileChange] = None
    new_line_no = 0
    hunk_re = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

    for raw_line in diff_text.splitlines():
        if raw_line.startswith("+++ "):
            target = raw_line[4:].strip()
            if target == "/dev/null":
                current = None
                continue
            if target.startswith("b/"):
                target = target[2:]
            current = DiffFileChange(path=target)
            files.append(current)
            new_line_no = 1
            continue

        if raw_line.startswith("--- ") or raw_line.startswith("diff --git "):
            continue

        hunk_match = hunk_re.match(raw_line)
        if hunk_match:
            new_line_no = int(hunk_match.group(1))
            continue

        if current is None:
            continue

        if raw_line.startswith("+"):
            current.added_lines.append((new_line_no, raw_line[1:]))
            new_line_no += 1
        elif raw_line.startswith("-"):
            current.removed_count += 1
        elif raw_line.startswith(" "):
            new_line_no += 1

    return files


def review_pull_request(
    *,
    title: str = "",
    description: str = "",
    diff: Optional[str] = None,
    files: Optional[list[tuple[str, str]]] = None,
) -> dict[str, Any]:
    """Run automated pre-review checks on a PR diff or file set."""
    changes: list[DiffFileChange] = []
    if diff and diff.strip():
        changes.extend(parse_unified_diff(diff))
    if files:
        for path, content in files:
            added = [(idx, line) for idx, line in enumerate(content.splitlines(), start=1)]
            changes.append(DiffFileChange(path=path, added_lines=added))

    comments: list[ReviewComment] = []
    total_additions = 0
    total_deletions = 0
    has_source_changes = False
    has_test_changes = False

    for change in changes:
        total_additions += len(change.added_lines)
        total_deletions += change.removed_count
        lang = _infer_language(change.path)

        if _is_test_file(change.path):
            has_test_changes = True
        elif lang in {"python", "javascript", "typescript"}:
            has_source_changes = True

        if len(change.added_lines) > 300:
            comments.append(
                ReviewComment(
                    path=change.path,
                    line=None,
                    severity="warning",
                    category="maintainability",
                    message=f"Large diff ({len(change.added_lines)} added lines) in a single file.",
                    suggestion="Consider splitting into smaller, focused commits or helper modules.",
                )
            )

        for line_no, text in change.added_lines:
            stripped = text.strip()
            if not stripped:
                continue

            for secret_re in _SECRET_PATTERNS:
                if secret_re.search(text):
                    comments.append(
                        ReviewComment(
                            path=change.path,
                            line=line_no,
                            severity="error",
                            category="security",
                            message="Potential hardcoded credential or secret detected in added code.",
                            suggestion="Move secrets to environment variables or a secret manager.",
                        )
                    )
                    break

            if "eval(" in text or (lang == "python" and "exec(" in text):
                comments.append(
                    ReviewComment(
                        path=change.path,
                        line=line_no,
                        severity="error",
                        category="security",
                        message="Dynamic code execution (`eval`/`exec`) introduces injection risk.",
                        suggestion="Replace with safe parsing (e.g., `ast.literal_eval` or `JSON.parse`).",
                    )
                )

            if lang == "python":
                if "shell=True" in text:
                    comments.append(
                        ReviewComment(
                            path=change.path,
                            line=line_no,
                            severity="error",
                            category="security",
                            message="`subprocess` with `shell=True` can enable command injection.",
                            suggestion="Pass an argument list with `shell=False`.",
                        )
                    )
                if re.match(r"^except\s*:\s*$", stripped):
                    comments.append(
                        ReviewComment(
                            path=change.path,
                            line=line_no,
                            severity="warning",
                            category="correctness",
                            message="Bare `except:` catches `KeyboardInterrupt` and `SystemExit`.",
                            suggestion="Catch specific exception classes such as `ValueError` or `OSError`.",
                        )
                    )
                if re.match(r"^def\s+\w+\([^)]*=\s*(\[\]|\{\})", stripped):
                    comments.append(
                        ReviewComment(
                            path=change.path,
                            line=line_no,
                            severity="warning",
                            category="correctness",
                            message="Mutable default argument is shared across function calls.",
                            suggestion="Default to `None` and initialize inside the function body.",
                        )
                    )
                if stripped.startswith("print("):
                    comments.append(
                        ReviewComment(
                            path=change.path,
                            line=line_no,
                            severity="info",
                            category="maintainability",
                            message="Debug `print()` statement added.",
                            suggestion="Use structured logging or remove before merging.",
                        )
                    )

            if lang in {"javascript", "typescript"}:
                if re.search(r"(?<![=!])==(?!=)", text):
                    comments.append(
                        ReviewComment(
                            path=change.path,
                            line=line_no,
                            severity="warning",
                            category="correctness",
                            message="Loose equality `==` can cause unexpected type coercion.",
                            suggestion="Use strict equality `===`.",
                        )
                    )
                if "console.log(" in text:
                    comments.append(
                        ReviewComment(
                            path=change.path,
                            line=line_no,
                            severity="info",
                            category="maintainability",
                            message="Leftover `console.log()` statement.",
                            suggestion="Remove debug logging before merging.",
                        )
                    )
                if "dangerouslySetInnerHTML" in text or ".innerHTML" in text:
                    comments.append(
                        ReviewComment(
                            path=change.path,
                            line=line_no,
                            severity="error",
                            category="security",
                            message="Direct HTML injection sink (`innerHTML` / `dangerouslySetInnerHTML`).",
                            suggestion="Sanitize HTML or render text nodes safely.",
                        )
                    )

            if "TODO" in text or "FIXME" in text:
                comments.append(
                    ReviewComment(
                        path=change.path,
                        line=line_no,
                        severity="info",
                        category="maintainability",
                        message="Unresolved `TODO`/`FIXME` comment introduced.",
                        suggestion="Link an issue or resolve before merging.",
                    )
                )

    if has_source_changes and not has_test_changes:
        comments.append(
            ReviewComment(
                path=changes[0].path if changes else "PR",
                line=None,
                severity="warning",
                category="testing",
                message="Source files were modified without accompanying test changes.",
                suggestion="Add or update unit tests covering the changed behavior.",
            )
        )

    error_count = sum(1 for c in comments if c.severity == "error")
    warning_count = sum(1 for c in comments if c.severity == "warning")
    info_count = sum(1 for c in comments if c.severity == "info")

    if error_count > 0:
        verdict = "request_changes"
    elif warning_count > 0 or info_count > 0:
        verdict = "comment"
    else:
        verdict = "approve"

    pr_label = title.strip() or "Pull Request"
    summary_lines = [
        f"## Automated Pre-Review: {pr_label}",
        f"- **Verdict:** `{verdict}`",
        f"- **Files reviewed:** {len(changes)} (+{total_additions} / -{total_deletions} lines)",
        f"- **Findings:** {error_count} error(s), {warning_count} warning(s), {info_count} info",
    ]
    if description.strip():
        summary_lines.append(f"- **Context:** {description.strip()[:160]}")

    checklist = [
        {"item": "No critical security or injection issues", "passed": error_count == 0},
        {"item": "Tests included for source changes", "passed": (not has_source_changes) or has_test_changes},
        {"item": "No unresolved warnings", "passed": warning_count == 0},
    ]

    return {
        "verdict": verdict,
        "summary": "\n".join(summary_lines),
        "comments": [c.to_dict() for c in comments],
        "checklist": checklist,
        "stats": {
            "files_reviewed": len(changes),
            "additions": total_additions,
            "deletions": total_deletions,
            "errors": error_count,
            "warnings": warning_count,
            "info": info_count,
        },
        "metadata": {
            "provider": "local-review-assistant",
        },
    }
