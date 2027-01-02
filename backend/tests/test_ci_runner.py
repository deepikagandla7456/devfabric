"""Tests for the CI/CD runner, formatters, and exit-code gating."""

from __future__ import annotations

import json
from pathlib import Path

from backend.analyzer.registry import Finding
from backend.ci_runner import (
    discover_files,
    format_github,
    format_markdown,
    format_sarif,
    main,
    run_ci_scan,
)


def _stub_analyzer(code: str, language: str, exclude_rules):
    findings = []
    if "eval(" in code and "python.dangerous-eval-exec" not in exclude_rules:
        findings.append(
            Finding(
                rule_id="python.dangerous-eval-exec",
                severity="error",
                message="Avoid eval().",
                line=1,
                suggestion="Use ast.literal_eval().",
            )
        )
    if "print(" in code and "python.print-call" not in exclude_rules:
        findings.append(
            Finding(
                rule_id="python.print-call",
                severity="warning",
                message="Use logging instead of print().",
                line=2,
                suggestion="Replace with logging.info().",
            )
        )
    return findings


def test_discover_files_skips_ignored_dirs(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "app.py").write_text("x = 1\n", encoding="utf-8")
    (src / "util.ts").write_text("export const x = 1;\n", encoding="utf-8")
    (src / "notes.txt").write_text("ignore me\n", encoding="utf-8")

    nm = tmp_path / "node_modules"
    nm.mkdir()
    (nm / "pkg.js").write_text("console.log(1);\n", encoding="utf-8")

    found = discover_files([str(tmp_path)])
    names = {(p.name, lang) for p, lang in found}
    assert names == {("app.py", "python"), ("util.ts", "typescript")}


def test_severity_gating_and_exclude_rules(tmp_path: Path) -> None:
    target = tmp_path / "sample.py"
    target.write_text("x = eval('1')\nprint(x)\n", encoding="utf-8")

    report, code_err = run_ci_scan(
        [str(target)], fail_on="error", analyzer_fn=_stub_analyzer
    )
    assert code_err == 1
    assert report["status"] == "failed"
    assert report["finding_count"] == 2

    _, code_none = run_ci_scan(
        [str(target)], fail_on="none", analyzer_fn=_stub_analyzer
    )
    assert code_none == 0

    report_excl, code_excl = run_ci_scan(
        [str(target)],
        fail_on="error",
        exclude_rules=["python.dangerous-eval-exec"],
        analyzer_fn=_stub_analyzer,
    )
    assert code_excl == 0
    assert report_excl["finding_count"] == 1


def test_formatters_sarif_github_and_markdown(tmp_path: Path) -> None:
    target = tmp_path / "sample.py"
    target.write_text("x = eval('1')\n", encoding="utf-8")
    report, _ = run_ci_scan([str(target)], fail_on="error", analyzer_fn=_stub_analyzer)

    sarif = json.loads(format_sarif(report))
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "DevFabric"
    assert sarif["runs"][0]["results"][0]["level"] == "error"

    gh = format_github(report)
    assert "::error file=" in gh
    assert "line=1" in gh

    md = format_markdown(report)
    assert "## DevFabric CI Analysis" in md
    assert "python.dangerous-eval-exec" in md


def test_cli_main_writes_output_file(tmp_path: Path) -> None:
    src = tmp_path / "a.py"
    src.write_text("x = eval('1')\n", encoding="utf-8")
    out = tmp_path / "out" / "report.sarif"

    exit_code = main(
        ["--paths", str(src), "--format", "sarif", "--fail-on", "error", "--output", str(out)],
        analyzer_fn=_stub_analyzer,
    )
    assert exit_code == 1
    assert out.exists()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["version"] == "2.1.0"
