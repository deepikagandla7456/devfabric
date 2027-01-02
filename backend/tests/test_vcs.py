"""Tests for Git version control integration using a temporary repository."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import (
    analyze_file_at_ref,
    analyze_file_history,
    compare_refs,
    list_refs,
)
from backend.analyzer.vcs_api import create_vcs_router


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


@pytest.fixture()
def sample_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Alice")
    _git(repo, "config", "user.email", "alice@example.com")

    target = repo / "service.py"
    target.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    _git(repo, "add", "service.py")
    _git(repo, "commit", "-m", "feat: clean initial implementation")
    _git(repo, "tag", "v1.0.0")

    # Second commit introduces an eval() issue and == None.
    _git(repo, "config", "user.name", "Bob")
    _git(repo, "config", "user.email", "bob@example.com")
    target.write_text(
        "def add(a: int, b: int) -> int:\n"
        "    if a == None:\n"
        "        return eval(str(b))\n"
        "    return a + b\n",
        encoding="utf-8",
    )
    _git(repo, "add", "service.py")
    _git(repo, "commit", "-m", "feat: unsafe fallback")

    # Branch that resolves the eval() issue.
    _git(repo, "checkout", "-b", "fix/remove-eval")
    target.write_text(
        "def add(a: int, b: int) -> int:\n"
        "    if a is None:\n"
        "        return b\n"
        "    return a + b\n",
        encoding="utf-8",
    )
    _git(repo, "add", "service.py")
    _git(repo, "commit", "-m", "fix: remove eval and use is None")
    _git(repo, "checkout", "main")
    return repo


def test_list_refs_and_analyze_with_blame(sample_repo: Path) -> None:
    refs = list_refs(sample_repo)
    names = {(r.kind, r.name) for r in refs}
    assert ("branch", "main") in names
    assert ("branch", "fix/remove-eval") in names
    assert ("tag", "v1.0.0") in names

    lang, findings = analyze_file_at_ref(sample_repo, "service.py", ref="HEAD", include_blame=True)
    assert lang == "python"
    assert len(findings) >= 1
    assert all(f.blame is not None and f.blame.author == "Bob" for f in findings)


def test_history_and_ref_comparison(sample_repo: Path) -> None:
    history = analyze_file_history(sample_repo, "service.py", ref="main", max_commits=10)
    assert history.commit_count == 2
    assert history.trend == "degrading"
    assert history.points[0].findings_total == 0
    assert history.points[1].findings_total >= 1
    assert history.points[1].delta_from_previous > 0

    vs_tag = compare_refs(sample_repo, "service.py", "v1.0.0", "main")
    assert vs_tag.net_delta > 0
    assert len(vs_tag.introduced) >= 1
    assert vs_tag.introduced[0].blame is not None
    assert vs_tag.introduced[0].blame.author == "Bob"

    vs_fix = compare_refs(sample_repo, "service.py", "main", "fix/remove-eval")
    assert vs_fix.net_delta < 0
    assert len(vs_fix.resolved) >= 1


def test_api_vcs_endpoints_and_safety_validation(sample_repo: Path) -> None:
    app = FastAPI()
    app.include_router(create_vcs_router(repo_path=sample_repo))
    client = TestClient(app)

    refs = client.get("/api/vcs/refs")
    assert refs.status_code == 200
    assert any(r["name"] == "v1.0.0" for r in refs.json())

    hist = client.post(
        "/api/vcs/history",
        json={"file_path": "service.py", "ref": "main", "max_commits": 5},
    )
    assert hist.status_code == 200
    assert hist.json()["commit_count"] == 2
    assert hist.json()["trend"] == "degrading"

    comp = client.post(
        "/api/vcs/compare",
        json={"file_path": "service.py", "base_ref": "v1.0.0", "head_ref": "main"},
    )
    assert comp.status_code == 200
    assert comp.json()["net_delta"] > 0

    traversal = client.post(
        "/api/vcs/analyze-ref",
        json={"file_path": "../secret.py", "ref": "HEAD"},
    )
    assert traversal.status_code == 422

    opt_inject = client.post(
        "/api/vcs/analyze-ref",
        json={"file_path": "service.py", "ref": "--exec=bad"},
    )
    assert opt_inject.status_code == 422
