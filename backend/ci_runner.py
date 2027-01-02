"""CI/CD command-line runner for automated DevFabric code analysis.

Scans source files or directories with DevFabric's local analyzer and emits
output in ``text``, ``json``, ``sarif`` (2.1.0), ``github`` workflow command,
or ``markdown`` formats. Exits non-zero when findings meet ``--fail-on``.

Usage::

    python -m backend.ci_runner --paths app.py backend --format sarif --output devfabric.sarif
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable, Literal, Optional, Sequence

from backend.analyzer.registry import Finding

FailLevel = Literal["info", "warning", "error", "none"]
OutputFormat = Literal["text", "json", "sarif", "github", "markdown"]

_SEVERITY_RANK: dict[str, int] = {"info": 1, "warning": 2, "error": 3}
_SARIF_LEVEL: dict[str, str] = {"info": "note", "warning": "warning", "error": "error"}
_GITHUB_LEVEL: dict[str, str] = {"info": "notice", "warning": "warning", "error": "error"}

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
    ".go": "go",
}
_IGNORED_DIRS: frozenset[str] = frozenset(
    {".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv", "dist", "build", ".pytest_cache"}
)


def _language_for_path(path: Path) -> Optional[str]:
    return _EXTENSION_LANGUAGES.get(path.suffix.lower())


def discover_files(paths: Sequence[str]) -> list[tuple[Path, str]]:
    """Expand files and directories into ``(path, language)`` pairs."""
    found: list[tuple[Path, str]] = []
    seen: set[Path] = set()

    for raw in paths:
        target = Path(raw)
        if not target.exists():
            continue
        if target.is_file():
            lang = _language_for_path(target)
            resolved = target.resolve()
            if lang and resolved not in seen:
                seen.add(resolved)
                found.append((target, lang))
        elif target.is_dir():
            for item in sorted(target.rglob("*")):
                if not item.is_file():
                    continue
                if any(part in _IGNORED_DIRS for part in item.parts):
                    continue
                lang = _language_for_path(item)
                resolved = item.resolve()
                if lang and resolved not in seen:
                    seen.add(resolved)
                    found.append((item, lang))
    return found


def _default_analyze(code: str, language: str, exclude_rules: Sequence[str]) -> list[Finding]:
    from backend.analyzer.rules import default_registry

    return default_registry.run(
        code,
        language=language,
        exclude_rule_ids=exclude_rules or None,
    )


def run_ci_scan(
    paths: Sequence[str],
    *,
    fail_on: FailLevel = "error",
    exclude_rules: Sequence[str] = (),
    analyzer_fn: Optional[Callable[[str, str, Sequence[str]], list[Finding]]] = None,
) -> tuple[dict[str, object], int]:
    """Scan ``paths`` and return ``(report_dict, exit_code)``."""
    runner = analyzer_fn or _default_analyze
    targets = discover_files(paths)
    results: list[dict[str, object]] = []
    counts = {"error": 0, "warning": 0, "info": 0}
    threshold = _SEVERITY_RANK.get(fail_on, 999)
    failing_count = 0

    for file_path, language in targets:
        try:
            code = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel_path = file_path.as_posix()
        findings = runner(code, language, exclude_rules)
        for f in findings:
            counts[f.severity] = counts.get(f.severity, 0) + 1
            if _SEVERITY_RANK.get(f.severity, 0) >= threshold:
                failing_count += 1
            results.append(
                {
                    "path": rel_path,
                    "language": language,
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "line": f.line,
                    "message": f.message,
                    "suggestion": f.suggestion,
                }
            )

    exit_code = 1 if (fail_on != "none" and failing_count > 0) else 0
    report: dict[str, object] = {
        "tool": "devfabric-ci",
        "files_scanned": len(targets),
        "finding_count": len(results),
        "severity_counts": counts,
        "fail_on": fail_on,
        "failing_count": failing_count,
        "status": "failed" if exit_code else "passed",
        "findings": results,
    }
    return report, exit_code


def format_text(report: dict[str, object]) -> str:
    findings = report["findings"]
    assert isinstance(findings, list)
    counts = report["severity_counts"]
    assert isinstance(counts, dict)
    lines = [
        f"DevFabric CI: scanned {report['files_scanned']} file(s), "
        f"{report['finding_count']} finding(s) "
        f"({counts['error']} error, {counts['warning']} warning, {counts['info']} info) "
        f"— status: {report['status']}"
    ]
    for item in findings:
        loc = f"{item['path']}:{item['line']}" if item.get("line") else str(item["path"])
        lines.append(f"  [{item['severity'].upper()}] {loc} ({item['rule_id']}): {item['message']}")
    return "\n".join(lines) + "\n"


def format_github(report: dict[str, object]) -> str:
    findings = report["findings"]
    assert isinstance(findings, list)
    lines: list[str] = []
    for item in findings:
        level = _GITHUB_LEVEL.get(str(item["severity"]), "notice")
        path = str(item["path"]).replace(",", "%2C")
        line_part = f",line={item['line']}" if item.get("line") else ""
        msg = str(item["message"]).replace("\n", " ")
        rule = str(item["rule_id"])
        lines.append(f"::{level} file={path}{line_part},title={rule}::{msg}")
    if not lines:
        lines.append(f"::notice title=DevFabric CI::No findings across {report['files_scanned']} file(s).")
    return "\n".join(lines) + "\n"


def format_sarif(report: dict[str, object]) -> str:
    findings = report["findings"]
    assert isinstance(findings, list)
    sarif_results = []
    rules_seen: dict[str, dict[str, object]] = {}

    for item in findings:
        rule_id = str(item["rule_id"])
        if rule_id not in rules_seen:
            rules_seen[rule_id] = {
                "id": rule_id,
                "shortDescription": {"text": str(item["message"])},
            }
        location: dict[str, object] = {
            "physicalLocation": {
                "artifactLocation": {"uri": str(item["path"])},
                "region": {"startLine": int(item["line"]) if item.get("line") else 1},
            }
        }
        sarif_results.append(
            {
                "ruleId": rule_id,
                "level": _SARIF_LEVEL.get(str(item["severity"]), "note"),
                "message": {"text": str(item["message"])},
                "locations": [location],
            }
        )

    payload = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "DevFabric",
                        "informationUri": "https://github.com/deepikagandla7456/devfabric",
                        "rules": list(rules_seen.values()),
                    }
                },
                "results": sarif_results,
            }
        ],
    }
    return json.dumps(payload, indent=2) + "\n"


def format_markdown(report: dict[str, object]) -> str:
    findings = report["findings"]
    assert isinstance(findings, list)
    counts = report["severity_counts"]
    assert isinstance(counts, dict)
    lines = [
        "## DevFabric CI Analysis",
        "",
        f"- **Status:** `{report['status']}` (threshold: `{report['fail_on']}`)",
        f"- **Files scanned:** {report['files_scanned']}",
        f"- **Findings:** {report['finding_count']} ({counts['error']} error, {counts['warning']} warning, {counts['info']} info)",
        "",
    ]
    if findings:
        lines.append("| File | Line | Severity | Rule | Message |")
        lines.append("| --- | --- | --- | --- | --- |")
        for item in findings:
            ln = item["line"] if item.get("line") is not None else "-"
            lines.append(
                f"| `{item['path']}` | {ln} | {item['severity']} | `{item['rule_id']}` | {item['message']} |"
            )
    else:
        lines.append("No issues found.")
    return "\n".join(lines) + "\n"


def render_report(report: dict[str, object], fmt: OutputFormat) -> str:
    if fmt == "json":
        return json.dumps(report, indent=2) + "\n"
    if fmt == "sarif":
        return format_sarif(report)
    if fmt == "github":
        return format_github(report)
    if fmt == "markdown":
        return format_markdown(report)
    return format_text(report)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="devfabric-ci",
        description="Run DevFabric static code analysis in CI/CD pipelines.",
    )
    parser.add_argument(
        "--paths",
        nargs="+",
        default=["."],
        help="Files or directories to analyze (default: current directory).",
    )
    parser.add_argument(
        "--fail-on",
        choices=("error", "warning", "info", "none"),
        default="error",
        help="Lowest severity that causes a non-zero exit code (default: error).",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "sarif", "github", "markdown"),
        default="text",
        help="Output format (default: text).",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Optional file path to write the rendered report.",
    )
    parser.add_argument(
        "--exclude-rules",
        default="",
        help="Comma-separated rule IDs to ignore.",
    )
    return parser


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    analyzer_fn: Optional[Callable[[str, str, Sequence[str]], list[Finding]]] = None,
) -> int:
    args = build_parser().parse_args(argv)
    excludes = [r.strip() for r in args.exclude_rules.split(",") if r.strip()]
    report, exit_code = run_ci_scan(
        args.paths,
        fail_on=args.fail_on,
        exclude_rules=excludes,
        analyzer_fn=analyzer_fn,
    )
    rendered = render_report(report, args.output_format)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
