"""Deterministic unit and API tests for code fingerprinting and duplicate detection."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.fingerprint import (
    FingerprintRegistry,
    compute_fingerprint,
    normalize_code,
)
from backend.fingerprint_api import create_fingerprint_router


def _build_client(max_code_length: int = 5000) -> TestClient:
    test_app = FastAPI()
    test_app.include_router(create_fingerprint_router(max_code_length=max_code_length))
    return TestClient(test_app)


def test_normalize_code_strips_comments_and_extra_whitespace():
    py_a = "def add(a, b):\n    # sum values\n    return a + b\n"
    py_b = "def add(a, b):\n  return   a + b  # inline\n"
    assert normalize_code(py_a, "python") == normalize_code(py_b, "python")
    assert compute_fingerprint(py_a, "python") == compute_fingerprint(py_b, "python")

    js_a = "/* header */\nconst x = 1; // comment\n"
    js_b = "const   x = 1;"
    assert compute_fingerprint(js_a, "javascript") == compute_fingerprint(js_b, "javascript")


def test_registry_flags_exact_and_near_duplicates_per_language():
    registry = FingerprintRegistry(max_entries=10)
    first = registry.check_and_register(
        "def total(items):\n    acc = 0\n    for x in items:\n        acc += x\n    return acc\n",
        "python",
        label="v1.py",
    )
    assert not first.is_duplicate
    assert not first.is_near_duplicate
    assert first.occurrences == 1

    # Same logic with formatting and comments -> exact duplicate.
    exact = registry.check_and_register(
        "def total(items):\n    # compute sum\n    acc = 0\n    for x in items:\n        acc += x\n    return acc\n",
        "python",
        label="v2.py",
    )
    assert exact.is_duplicate
    assert exact.is_near_duplicate
    assert exact.similarity == 1.0
    assert exact.matched_id == first.submission_id
    assert exact.matched_label == "v1.py"
    assert exact.occurrences == 2

    # Small modification -> near duplicate below 1.0.
    near = registry.check_and_register(
        "def total(items):\n    acc = 1\n    for x in items:\n        acc += x\n    return acc\n",
        "python",
        label="v3.py",
        similarity_threshold=0.6,
    )
    assert not near.is_duplicate
    assert near.is_near_duplicate
    assert 0.6 <= near.similarity < 1.0
    assert near.matched_id == first.submission_id

    # Different code -> distinct.
    other = registry.check_and_register("def ping():\n    return 'pong'\n", "python", label="ping.py")
    assert not other.is_duplicate
    assert not other.is_near_duplicate


def test_registry_respects_max_entries_eviction():
    registry = FingerprintRegistry(max_entries=2)
    r1 = registry.check_and_register("x = 1", "python", label="a.py")
    registry.check_and_register("x = 2", "python", label="b.py")
    registry.check_and_register("x = 3", "python", label="c.py")

    entries = registry.list_entries()
    assert len(entries) == 2
    assert all(entry["submission_id"] != r1.submission_id for entry in entries)


def test_fingerprint_api_roundtrip_and_validation():
    client = _build_client(max_code_length=50)

    empty = client.post("/api/ai/fingerprint", json={"code": "   ", "language": "python"})
    assert empty.status_code == 422

    too_long = client.post("/api/ai/fingerprint", json={"code": "a" * 51, "language": "python"})
    assert too_long.status_code == 422

    first = client.post(
        "/api/ai/fingerprint",
        json={"code": "def f(x):\n    return x\n", "language": "python", "label": "f.py"},
    )
    assert first.status_code == 200
    assert first.json()["is_duplicate"] is False

    second = client.post(
        "/api/ai/fingerprint",
        json={"code": "def f(x): # same\n  return x", "language": "python", "label": "copy.py"},
    )
    assert second.status_code == 200
    body = second.json()
    assert body["is_duplicate"] is True
    assert body["occurrences"] == 2
    assert body["matched_label"] == "f.py"

    listed = client.get("/api/ai/fingerprints")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
    assert "code" not in listed.json()["entries"][0]

    cleared = client.delete("/api/ai/fingerprints")
    assert cleared.status_code == 200
    assert cleared.json() == {"cleared": 1}
    assert client.get("/api/ai/fingerprints").json()["count"] == 0
