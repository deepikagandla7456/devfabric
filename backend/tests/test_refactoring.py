"""Tests for safe automatic refactoring with conflict resolution and rollback."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import (
    RefactoringPatch,
    SnapshotStore,
    apply_refactorings,
    propose_refactorings,
    rollback_refactoring,
)
from backend.analyzer.refactoring_api import create_refactoring_router


def _make_client(store: SnapshotStore | None = None) -> tuple[TestClient, SnapshotStore]:
    backing = store or SnapshotStore(max_entries=50)
    app = FastAPI()
    app.include_router(create_refactoring_router(max_code_length=50_000, snapshot_store=backing))
    return TestClient(app), backing


def test_python_propose_and_apply_safe_refactorings() -> None:
    code = (
        "def check(value):   \n"
        "    if value == None:\n"
        "        return False\n"
        "    try:\n"
        "        return value == True\n"
        "    except:\n"
        "        return False\n"
    )
    patches = propose_refactorings(code, "python", safe_only=True)
    rule_ids = {p.rule_id for p in patches}
    assert "python.trailing-whitespace" in rule_ids
    assert "python.none-is-comparison" in rule_ids
    assert "python.bare-except" in rule_ids
    assert "python.bool-literal-comparison" not in rule_ids  # review, not safe

    store = SnapshotStore()
    result = apply_refactorings(code, patches, language="python", snapshot_store=store)
    assert result.applied is True
    assert result.rolled_back is False
    assert "value is None" in result.code
    assert "except Exception:" in result.code
    assert "   \n" not in result.code
    assert "--- before" in result.diff
    assert "+++ after" in result.diff

    # Explicit one-click rollback restores exact original code.
    restored = rollback_refactoring(result.snapshot.snapshot_id, snapshot_store=store)
    assert restored is not None
    assert restored.restored is True
    assert restored.code == code
    assert restored.restored_hash == result.snapshot.original_hash


def test_js_refactor_ignores_strings_and_null_equality() -> None:
    code = (
        'var msg = "var x = 1; a == b";\n'
        "if (msg == null) {\n"
        "    if (msg != 'ok') {\n"
        "        var done = true;\n"
        "    }\n"
        "}\n"
    )
    patches = propose_refactorings(code, "javascript", safe_only=True)
    result = apply_refactorings(code, patches, language="javascript", snapshot_store=SnapshotStore())

    assert result.applied is True
    assert 'let msg = "var x = 1; a == b";' in result.code
    assert "msg == null" in result.code  # idiomatic null check preserved
    assert "msg !== 'ok'" in result.code
    assert "let done = true;" in result.code


def test_conflict_resolution_strategies() -> None:
    code = "if x == None:\n    pass\n"
    low_patch = RefactoringPatch(
        patch_id="p-low",
        rule_id="custom.low",
        title="Low confidence edit",
        description="",
        language="python",
        start_line=1,
        end_line=1,
        original_text="if x == None:",
        replacement_text="if not x:",
        confidence="low",
        safety="review",
    )
    high_patch = RefactoringPatch(
        patch_id="p-high",
        rule_id="python.none-is-comparison",
        title="High confidence edit",
        description="",
        language="python",
        start_line=1,
        end_line=1,
        original_text="if x == None:",
        replacement_text="if x is None:",
        confidence="high",
        safety="safe",
    )

    hc = apply_refactorings(
        code, [low_patch, high_patch], language="python", conflict_strategy="highest_confidence", snapshot_store=None
    )
    assert hc.applied is True
    assert "if x is None:" in hc.code
    assert len(hc.conflicts) == 1
    assert hc.conflicts[0].resolution == "kept_highest_confidence"

    fw = apply_refactorings(
        code, [low_patch, high_patch], language="python", conflict_strategy="first_wins", snapshot_store=None
    )
    assert "if not x:" in fw.code
    assert fw.conflicts[0].resolution == "kept_first"

    skip = apply_refactorings(
        code, [low_patch, high_patch], language="python", conflict_strategy="skip_conflicts", snapshot_store=None
    )
    assert skip.applied is False
    assert skip.code == code
    assert skip.conflicts[0].resolution == "skipped_all"

    fail = apply_refactorings(
        code, [low_patch, high_patch], language="python", conflict_strategy="fail_on_conflict", snapshot_store=None
    )
    assert fail.applied is False
    assert fail.rolled_back is True
    assert fail.code == code
    assert fail.conflicts[0].resolution == "manual_required"


def test_automatic_rollback_on_invalid_python_result() -> None:
    code = "def ok():\n    return 1\n"
    bad_patch = RefactoringPatch(
        patch_id="bad-1",
        rule_id="test.bad",
        title="Introduce syntax error",
        description="",
        language="python",
        start_line=1,
        end_line=1,
        original_text="def ok():",
        replacement_text="def ok(:",
        confidence="high",
        safety="safe",
    )
    result = apply_refactorings(code, [bad_patch], language="python", snapshot_store=SnapshotStore())

    assert result.applied is False
    assert result.rolled_back is True
    assert result.code == code
    assert result.validation_error is not None
    assert "Python syntax error" in result.validation_error


def test_automatic_rollback_on_invalid_js_brackets() -> None:
    code = "function ok() {\n  return 1;\n}\n"
    bad_patch = RefactoringPatch(
        patch_id="bad-js-1",
        rule_id="test.bad",
        title="Drop opening brace",
        description="",
        language="javascript",
        start_line=1,
        end_line=1,
        original_text="function ok() {",
        replacement_text="function ok()",
        confidence="high",
        safety="safe",
    )
    result = apply_refactorings(code, [bad_patch], language="javascript", snapshot_store=SnapshotStore())

    assert result.applied is False
    assert result.rolled_back is True
    assert result.code == code
    assert result.validation_error is not None


def test_stale_patch_is_skipped_safely() -> None:
    code = "x = 1\n"
    stale = RefactoringPatch(
        patch_id="stale-1",
        rule_id="test.stale",
        title="Stale",
        description="",
        language="python",
        start_line=1,
        end_line=1,
        original_text="x = 999",
        replacement_text="x = 2",
    )
    result = apply_refactorings(code, [stale], language="python", snapshot_store=None)
    assert result.applied is False
    assert result.code == code
    assert len(result.skipped_patches) == 1
    assert "stale" in result.skipped_patches[0].reason.lower()


def test_api_propose_apply_inspect_and_rollback_flow() -> None:
    client, _ = _make_client()
    original = "if x == None:\n    pass\n"

    propose_res = client.post(
        "/api/ai/refactor/propose",
        json={"code": original, "language": "PYTHON"},
    )
    assert propose_res.status_code == 200
    proposed = propose_res.json()
    assert proposed["count"] == 1
    assert proposed["patches"][0]["rule_id"] == "python.none-is-comparison"

    apply_res = client.post(
        "/api/ai/refactor/apply",
        json={"code": original, "language": "python"},
    )
    assert apply_res.status_code == 200
    applied = apply_res.json()
    assert applied["applied"] is True
    assert "if x is None:" in applied["code"]
    snapshot_id = applied["snapshot"]["snapshot_id"]

    snap_res = client.get(f"/api/ai/refactor/snapshots/{snapshot_id}")
    assert snap_res.status_code == 200
    assert snap_res.json()["snapshot_id"] == snapshot_id

    rollback_res = client.post(
        "/api/ai/refactor/rollback",
        json={"snapshot_id": snapshot_id},
    )
    assert rollback_res.status_code == 200
    assert rollback_res.json()["code"] == original

    missing_res = client.post(
        "/api/ai/refactor/rollback",
        json={"snapshot_id": "nonexistent"},
    )
    assert missing_res.status_code == 404


def test_api_validation_errors() -> None:
    client, _ = _make_client()
    empty = client.post("/api/ai/refactor/propose", json={"code": "   ", "language": "python"})
    assert empty.status_code == 422

    bad_lang = client.post("/api/ai/refactor/apply", json={"code": "x = 1", "language": "ruby"})
    assert bad_lang.status_code == 422
