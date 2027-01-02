"""Tests for project management task creation and synchronization."""

import httpx
import pytest

from backend import pm_integration
from backend.pm_integration import AnalysisFindingInput, TaskSyncManager


def test_sync_creates_deduplicates_and_closes_resolved_tasks():
    manager = TaskSyncManager()
    findings = [
        AnalysisFindingInput(
            severity="error",
            message="Use of eval() introduces security risks.",
            path="app/auth.py",
            line=12,
            suggestion="Replace eval() with ast.literal_eval().",
        ),
        AnalysisFindingInput(
            severity="warning",
            message="Bare except clause catches system exits.",
            path="app/auth.py",
            line=18,
            suggestion="Catch specific exception types.",
        ),
    ]

    first = manager.sync_findings(provider="local", project="devfabric/core", findings=findings)
    assert first["created_count"] == 2
    assert first["closed_count"] == 0
    assert len(manager.list_tasks(provider="local", project="devfabric/core", status="open")) == 2

    # Re-syncing identical findings should not create duplicates
    second = manager.sync_findings(provider="local", project="devfabric/core", findings=findings)
    assert second["created_count"] == 0
    assert second["unchanged_count"] == 2
    assert second["closed_count"] == 0

    # Fixing the second finding should automatically close its tracked task
    third = manager.sync_findings(
        provider="local",
        project="devfabric/core",
        findings=[findings[0]],
        close_resolved=True,
    )
    assert third["created_count"] == 0
    assert third["unchanged_count"] == 1
    assert third["closed_count"] == 1
    assert len(manager.list_tasks(provider="local", project="devfabric/core", status="open")) == 1
    assert len(manager.list_tasks(provider="local", project="devfabric/core", status="closed")) == 1


def test_sync_respects_min_severity_and_rejects_unknown_provider():
    manager = TaskSyncManager()
    findings = [
        AnalysisFindingInput(severity="info", message="Console log found", path="index.js", line=3),
        AnalysisFindingInput(severity="error", message="Syntax error", path="index.js", line=9),
    ]

    summary = manager.sync_findings(
        provider="local",
        project="web",
        findings=findings,
        min_severity="error",
    )
    assert summary["created_count"] == 1
    assert summary["created"][0]["severity"] == "error"

    with pytest.raises(ValueError, match="Unsupported provider"):
        manager.sync_findings(provider="trello", project="web", findings=findings)


def test_github_adapter_creates_and_closes_issues(monkeypatch):
    calls = []

    def fake_post(url, *, headers=None, json=None, timeout=None):
        calls.append(("POST", url, headers, json))
        req = httpx.Request("POST", url)
        return httpx.Response(
            201,
            json={"number": 42, "html_url": "https://github.com/org/repo/issues/42"},
            request=req,
        )

    def fake_patch(url, *, headers=None, json=None, timeout=None):
        calls.append(("PATCH", url, headers, json))
        req = httpx.Request("PATCH", url)
        return httpx.Response(200, json={"number": 42, "state": "closed"}, request=req)

    monkeypatch.setenv("GITHUB_TOKEN", "ghp_test_token")
    monkeypatch.setattr(pm_integration.httpx, "post", fake_post)
    monkeypatch.setattr(pm_integration.httpx, "patch", fake_patch)

    manager = TaskSyncManager()
    finding = AnalysisFindingInput(
        severity="error",
        message="SQL injection risk",
        path="db.py",
        line=25,
        suggestion="Use parameterized queries.",
    )

    created = manager.sync_findings(provider="github", project="org/repo", findings=[finding])
    assert created["created_count"] == 1
    assert created["created"][0]["external_id"] == "42"
    assert calls[0][0] == "POST"
    assert calls[0][1] == "https://api.github.com/repos/org/repo/issues"

    closed = manager.sync_findings(provider="github", project="org/repo", findings=[], close_resolved=True)
    assert closed["closed_count"] == 1
    assert calls[1][0] == "PATCH"
    assert calls[1][1] == "https://api.github.com/repos/org/repo/issues/42"
    assert calls[1][3] == {"state": "closed"}
