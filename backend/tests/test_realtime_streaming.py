"""Tests for real-time SSE streaming across explain, debug, and test generation."""

import json

from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events = []
    for frame in raw_text.replace("\r\n", "\n").split("\n\n"):
        if not frame.strip():
            continue
        event_name = None
        data_lines = []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if event_name and data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def test_explain_stream_emits_deltas_and_final_result_locally():
    resp = client.post(
        "/api/ai/explain/stream",
        json={"code": "def add(a, b):\n    return a + b\n", "language": "python"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(resp.text)
    deltas = [data["text"] for name, data in events if name == "delta"]
    results = [data for name, data in events if name == "result"]

    assert len(deltas) >= 1
    assert len(results) == 1
    assert "".join(deltas) == results[0]["analysis"]


def test_debug_stream_emits_incremental_findings_and_result():
    code = (
        "def bad(items=[]):\n"
        "    try:\n"
        "        return eval(items[0])\n"
        "    except:\n"
        "        pass\n"
    )
    resp = client.post(
        "/api/ai/debug/stream",
        json={"code": code, "query": "debug", "language": "python"},
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)

    findings = [data for name, data in events if name == "finding"]
    results = [data for name, data in events if name == "result"]

    assert len(findings) >= 2
    assert len(results) == 1
    assert results[0]["count"] == len(findings)


def test_generate_tests_stream_emits_incremental_tests_and_result():
    code = "def mul(a, b):\n    return a * b\n\ndef div(a, b):\n    return a / b\n"
    resp = client.post(
        "/api/ai/generate-tests/stream",
        json={"code": code, "language": "python", "framework": "pytest"},
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)

    tests = [data for name, data in events if name == "test"]
    results = [data for name, data in events if name == "result"]

    assert len(tests) == 2
    assert len(results) == 1
    assert results[0]["count"] == 2
    assert [t["code"] for t in tests] == results[0]["tests"]
