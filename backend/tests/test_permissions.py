"""Tests for the granular code-level and result-level permission system."""

import pytest

from backend.permissions import PermissionDeniedError, PermissionPolicy, PermissionStore


def test_path_and_operation_permissions_with_deny_precedence():
    store = PermissionStore()
    store.set_policy(
        PermissionPolicy.from_dict(
            "reviewer",
            {
                "allow_paths": ["src/**", "tests/**"],
                "deny_paths": ["src/secrets/**", "*.env"],
                "allowed_operations": ["explain", "debug"],
            },
        )
    )

    policy = store.authorize("reviewer", operation="explain", path="src/app.py")
    assert policy is not None
    assert policy.principal == "reviewer"

    with pytest.raises(PermissionDeniedError, match="denied access to path"):
        store.authorize("reviewer", operation="debug", path="src/secrets/keys.py")

    with pytest.raises(PermissionDeniedError, match="denied access to path"):
        store.authorize("reviewer", operation="explain", path="docs/readme.md")

    with pytest.raises(PermissionDeniedError, match="not permitted to run"):
        store.authorize("reviewer", operation="generate-tests", path="src/app.py")


def test_debug_result_severity_filtering_and_redaction():
    store = PermissionStore()
    policy = store.set_policy(
        PermissionPolicy.from_dict(
            "auditor",
            {
                "allowed_severities": ["error"],
                "redact_suggestions": True,
            },
        )
    )

    details = [
        {"severity": "info", "message": "Debug print", "line": 1, "suggestion": "Remove print"},
        {"severity": "warning", "message": "Bare except", "line": 2, "suggestion": "Catch ValueError"},
        {"severity": "error", "message": "Use of eval()", "line": 3, "suggestion": "Avoid eval()"},
    ]

    filtered, meta = store.filter_debug_details(policy, details)
    assert len(filtered) == 1
    assert filtered[0]["severity"] == "error"
    assert filtered[0]["suggestion"] == "[REDACTED]"
    assert meta["filtered_findings"] == 2
    assert meta["redact_suggestions"] is True


def test_project_results_filtered_by_allowed_paths_and_severity():
    store = PermissionStore()
    policy = store.set_policy(
        PermissionPolicy.from_dict(
            "frontend-dev",
            {
                "allow_paths": ["frontend/**"],
                "deny_paths": ["frontend/secrets/**"],
                "allowed_severities": ["warning", "error"],
            },
        )
    )

    summaries = [
        {"path": "frontend/App.jsx", "finding_count": 2},
        {"path": "frontend/secrets/token.js", "finding_count": 1},
        {"path": "backend/db.py", "finding_count": 1},
    ]
    findings = [
        {"path": "frontend/App.jsx", "severity": "info", "message": "console.log", "suggestion": "Remove"},
        {"path": "frontend/App.jsx", "severity": "warning", "message": "Loose ==", "suggestion": "Use ==="},
        {"path": "frontend/secrets/token.js", "severity": "error", "message": "Hardcoded key", "suggestion": "Use env"},
        {"path": "backend/db.py", "severity": "error", "message": "SQL risk", "suggestion": "Parameterize"},
    ]

    f_summaries, f_findings, meta = store.filter_project_results(policy, summaries, findings)
    assert [s["path"] for s in f_summaries] == ["frontend/App.jsx"]
    assert len(f_findings) == 1
    assert f_findings[0]["message"] == "Loose =="
    assert meta["denied_files"] == 2
    assert meta["filtered_findings"] == 3


def test_env_permissions_loading(monkeypatch):
    monkeypatch.setenv(
        "DEVFABRIC_PERMISSIONS",
        '{"ci-bot": {"allow_paths": ["src/**"], "allowed_operations": ["debug"]}}',
    )
    store = PermissionStore()
    assert store.has_policies()
    assert store.authorize("ci-bot", operation="debug", path="src/main.py") is not None
    with pytest.raises(PermissionDeniedError):
        store.authorize("ci-bot", operation="explain", path="src/main.py")
