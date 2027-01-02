"""Tests for multi-modal code analysis (code, comments, docs, and commit history)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import CommitRecord, analyze_multimodal
from backend.analyzer.multimodal_api import create_multimodal_router

_app = FastAPI()
_app.include_router(create_multimodal_router(max_code_length=50_000))
client = TestClient(_app)


def test_python_full_multimodal_correlation() -> None:
    code = (
        "import os\n"
        "\n"
        "def verify_token(token):\n"
        "    # SECURITY: FIXME validate expiration before trusting token\n"
        "    return eval(token)\n"
        "\n"
        "def helper(x: int) -> int:\n"
        '    """Double an integer."""\n'
        "    return x * 2\n"
    )
    docs = (
        "# Auth Service\n"
        "Call `verify_token` and `legacy_logout` to manage sessions.\n"
    )
    commits = [
        CommitRecord(
            sha="aaa1111",
            author="dev1",
            date="2027-01-01",
            message="fix(auth): patch verify_token crash on empty input (#42)",
        ),
        "fix(auth): security regression in verify_token parsing (#45)",
        "feat(auth)!: change token validation format",
    ]

    report = analyze_multimodal(
        code,
        "python",
        documentation=docs,
        commit_messages=commits,
    )

    assert report.language == "python"
    assert set(report.modalities_present) == {
        "code",
        "comments",
        "documentation",
        "commit_history",
    }
    assert report.alignment_status == "at_risk"
    assert report.metadata["provider"] == "local-multimodal-analyzer"
    assert report.code.imports == ("os",)
    assert {s.name for s in report.code.symbols} == {"verify_token", "helper"}
    assert report.comments.marker_counts["SECURITY"] == 1
    assert report.comments.marker_counts["FIXME"] == 1
    assert "legacy_logout" in report.documentation.unmatched_references
    assert report.commit_history.breaking_changes == 1
    assert report.commit_history.fix_commits == 2
    assert report.commit_history.security_commits >= 1
    assert report.commit_history.issue_refs == ("#42", "#45")

    categories = {insight.category for insight in report.insights}
    assert "doc-drift" in categories
    assert "comment-finding-overlap" in categories
    assert "fix-hotspot" in categories
    assert "security-correlation" in categories


def test_aligned_well_documented_python_code() -> None:
    code = (
        "def add(a: int, b: int) -> int:\n"
        '    """Add two integers and return the result."""\n'
        "    # Explicit arithmetic keeps behavior predictable.\n"
        "    return a + b\n"
    )
    report = analyze_multimodal(
        code,
        "python",
        documentation="# Math\nProvides `add`.\n",
        commit_messages=[
            "feat(math): introduce add helper",
            "docs(math): document add usage",
        ],
    )

    assert report.alignment_status == "aligned"
    assert report.documentation.coverage_ratio == 1.0
    assert report.scores.overall_score >= 85
    assert report.insights == ()


def test_js_ts_ignores_urls_in_strings_and_detects_jsdoc() -> None:
    code = (
        'const endpoint = "https://example.com/api";\n'
        "/**\n"
        " * Fetch a user record by ID.\n"
        " */\n"
        "export async function fetchUser(id: string) {\n"
        "    // TODO: add retry backoff\n"
        "    return fetch(`${endpoint}/${id}`);\n"
        "}\n"
    )
    report = analyze_multimodal(code, "typescript")

    assert report.language == "typescript"
    # URL '//' inside string literal must not be counted as a comment.
    assert any("TODO" in c.markers for c in report.comments.items)
    assert not any("example.com" in c.text for c in report.comments.items)

    func_symbols = [s for s in report.code.symbols if s.name == "fetchUser"]
    assert len(func_symbols) == 1
    assert func_symbols[0].has_docstring is True
    assert func_symbols[0].is_async is True


def test_deprecation_alignment_across_comments_and_commits() -> None:
    code = (
        "def old_login(user: str) -> bool:\n"
        '    """Legacy login path."""\n'
        "    # DEPRECATED: temporary workaround until OAuth rollout\n"
        "    return bool(user)\n"
    )
    report = analyze_multimodal(
        code,
        "python",
        commit_messages=["chore(auth): keep deprecated workaround for old_login"],
    )

    categories = {insight.category for insight in report.insights}
    assert "deprecation-alignment" in categories


def test_undocumented_changed_symbol_and_commit_doc_gap() -> None:
    code = (
        "def process_payment(amount):\n"
        "    return amount * 1.0\n"
    )
    report = analyze_multimodal(
        code,
        "python",
        commit_messages=["feat(billing): update process_payment rounding"],
    )

    categories = {insight.category for insight in report.insights}
    assert "undocumented-changed-symbol" in categories
    assert "commit-doc-gap" in categories


def test_code_only_and_python_syntax_error() -> None:
    clean = analyze_multimodal("x = 1\n", "python")
    assert clean.modalities_present == ("code",)
    assert clean.scores.code_health == 100

    broken = analyze_multimodal("def broken(:\n    pass\n", "python")
    assert broken.code.syntax_error is not None
    assert broken.alignment_status == "at_risk"
    assert any(i.category == "syntax" for i in broken.insights)


def test_api_endpoint_success_with_mixed_commits() -> None:
    response = client.post(
        "/api/ai/analyze-multimodal",
        json={
            "code": (
                "def greet(name: str) -> str:\n"
                '    """Return a greeting."""\n'
                "    # NOTE: simple formatter\n"
                '    return f"Hello, {name}!"\n'
            ),
            "language": "PYTHON",
            "documentation": "# Greetings\nUses `greet`.\n",
            "commit_messages": [
                {"sha": "1234abc", "author": "alice", "message": "feat: add greet"},
                "docs: document greet",
            ],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["language"] == "python"
    assert body["alignment_status"] == "aligned"
    assert body["commit_history"]["commit_count"] == 2
    assert body["commit_history"]["commits"][0]["sha"] == "1234abc"
    assert body["metadata"]["provider"] == "local-multimodal-analyzer"


def test_api_endpoint_validation_errors() -> None:
    empty = client.post("/api/ai/analyze-multimodal", json={"code": "   ", "language": "python"})
    assert empty.status_code == 422

    bad_lang = client.post("/api/ai/analyze-multimodal", json={"code": "x = 1", "language": "ruby"})
    assert bad_lang.status_code == 422

    too_many_commits = client.post(
        "/api/ai/analyze-multimodal",
        json={
            "code": "x = 1\n",
            "language": "python",
            "commit_messages": [f"chore: commit {i}" for i in range(101)],
        },
    )
    assert too_many_commits.status_code == 422
