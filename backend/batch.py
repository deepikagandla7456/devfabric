"""Batch multi-file analysis orchestration and combined report builder."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Optional, Sequence

BatchOperation = Literal["explain", "debug", "generate-tests"]

EXTENSION_LANGUAGES: dict[str, str] = {
    "py": "python",
    "js": "javascript",
    "jsx": "javascript",
    "mjs": "javascript",
    "cjs": "javascript",
    "ts": "typescript",
    "tsx": "typescript",
    "java": "java",
    "cpp": "cpp",
    "cc": "cpp",
    "cxx": "cpp",
    "go": "go",
}

DEFAULT_FRAMEWORKS: dict[str, str] = {
    "python": "pytest",
    "javascript": "jest",
    "typescript": "jest",
    "java": "junit",
    "cpp": "googletest",
    "go": "testing",
}


def detect_language(filename: str, explicit_language: Optional[str] = None) -> Optional[str]:
    """Return normalized language from ``explicit_language`` or file extension."""
    if explicit_language and explicit_language.strip():
        return explicit_language.strip().lower()
    _, sep, ext = filename.rpartition(".")
    if not sep:
        return None
    return EXTENSION_LANGUAGES.get(ext.lower())


@dataclass(frozen=True)
class BatchFileInput:
    """Single source file submitted as part of a batch request."""

    filename: str
    code: str
    language: Optional[str] = None
    context: str = ""
    framework: Optional[str] = None


@dataclass(frozen=True)
class BatchFileResult:
    """Per-file outcome inside a combined batch analysis report."""

    filename: str
    language: Optional[str]
    status: Literal["ok", "error"]
    error: str = ""
    analysis: str = ""
    suggestions: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BatchReport:
    """Combined report across all submitted files."""

    operation: BatchOperation
    total_files: int
    succeeded: int
    failed: int
    total_issues: int
    total_tests: int
    languages: dict[str, int]
    results: list[BatchFileResult]


def run_batch_analysis(
    files: Sequence[BatchFileInput],
    *,
    operation: BatchOperation = "explain",
    max_file_length: int = 50_000,
    max_total_length: int = 200_000,
    supported_languages: Sequence[str] = tuple(DEFAULT_FRAMEWORKS.keys()),
    normalize_path: Optional[Callable[[str], str]] = None,
    explain_fn: Optional[Callable[..., tuple[str, list[str], dict[str, Any]]]] = None,
    debug_fn: Optional[Callable[..., tuple[list[Any], dict[str, Any]]]] = None,
    generate_tests_fn: Optional[Callable[..., tuple[list[str], dict[str, Any]]]] = None,
) -> BatchReport:
    """Analyze multiple files and isolate per-file failures in a combined report."""
    total_chars = sum(len(item.code) for item in files)
    if total_chars > max_total_length:
        raise ValueError(
            f"Combined batch size ({total_chars} chars) exceeds limit of {max_total_length} characters."
        )

    allowed = {lang.lower() for lang in supported_languages}
    results: list[BatchFileResult] = []
    language_counts: dict[str, int] = {}
    succeeded = 0
    failed = 0
    total_issues = 0
    total_tests = 0

    for item in files:
        safe_name = item.filename
        if normalize_path is not None:
            try:
                safe_name = normalize_path(item.filename)
            except ValueError as exc:
                failed += 1
                results.append(BatchFileResult(filename=item.filename, language=None, status="error", error=str(exc)))
                continue

        if not item.code or not item.code.strip():
            failed += 1
            results.append(
                BatchFileResult(
                    filename=safe_name,
                    language=detect_language(safe_name, item.language),
                    status="error",
                    error="Source code must not be empty.",
                )
            )
            continue

        if len(item.code) > max_file_length:
            failed += 1
            results.append(
                BatchFileResult(
                    filename=safe_name,
                    language=detect_language(safe_name, item.language),
                    status="error",
                    error=f"Source code exceeds maximum length of {max_file_length} characters.",
                )
            )
            continue

        language = detect_language(safe_name, item.language)
        if language is None or language not in allowed:
            failed += 1
            results.append(
                BatchFileResult(
                    filename=safe_name,
                    language=language,
                    status="error",
                    error=f"Unsupported or unknown language for '{safe_name}'.",
                )
            )
            continue

        language_counts[language] = language_counts.get(language, 0) + 1

        try:
            if operation == "explain":
                if explain_fn is None:
                    raise RuntimeError("Explain analyzer is not configured.")
                analysis, suggestions, metadata = explain_fn(
                    code=item.code,
                    query="explain",
                    context=item.context,
                    language=language,
                )
                results.append(
                    BatchFileResult(
                        filename=safe_name,
                        language=language,
                        status="ok",
                        analysis=analysis,
                        suggestions=list(suggestions),
                        metadata=dict(metadata),
                    )
                )
            elif operation == "debug":
                if debug_fn is None:
                    raise RuntimeError("Debug analyzer is not configured.")
                details, metadata = debug_fn(item.code, "debug", item.context, language)
                formatted_issues = [
                    f"[{entry.severity.upper()}]"
                    + (f" (Line {entry.line})" if getattr(entry, "line", None) else "")
                    + f" {entry.message}"
                    for entry in details
                ]
                total_issues += len(formatted_issues)
                results.append(
                    BatchFileResult(
                        filename=safe_name,
                        language=language,
                        status="ok",
                        issues=formatted_issues,
                        metadata=dict(metadata),
                    )
                )
            else:
                if generate_tests_fn is None:
                    raise RuntimeError("Test generator is not configured.")
                framework = (item.framework or DEFAULT_FRAMEWORKS.get(language, "pytest")).strip().lower()
                tests, metadata = generate_tests_fn(item.code, language, framework)
                total_tests += len(tests)
                results.append(
                    BatchFileResult(
                        filename=safe_name,
                        language=language,
                        status="ok",
                        tests=list(tests),
                        metadata={**dict(metadata), "framework": framework},
                    )
                )
            succeeded += 1
        except Exception as exc:
            failed += 1
            results.append(
                BatchFileResult(
                    filename=safe_name,
                    language=language,
                    status="error",
                    error=str(exc),
                )
            )

    return BatchReport(
        operation=operation,
        total_files=len(files),
        succeeded=succeeded,
        failed=failed,
        total_issues=total_issues,
        total_tests=total_tests,
        languages=language_counts,
        results=results,
    )
