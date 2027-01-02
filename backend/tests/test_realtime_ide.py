"""Tests for real-time WebSocket IDE analysis and sub-100ms fast-path diagnostics."""

from __future__ import annotations

import asyncio
import time

from fastapi.testclient import TestClient

from app import app
from backend.realtime_ide import RealtimeAnalysisRequest, RealtimeIdeSession

client = TestClient(app)


def _receive_until_terminal(ws) -> list[dict]:
    frames: list[dict] = []
    while True:
        frame = ws.receive_json()
        frames.append(frame)
        if frame.get("type") in {"result", "cancelled", "error"}:
            return frames


def test_websocket_ide_analyze_python_javascript_typescript_under_100ms():
    samples = [
        ("file:///main.py", "python", "def bad(items=[]):\n    return eval(items[0])\n"),
        ("file:///app.js", "javascript", "if (x == 1) { console.log(x); }"),
        ("file:///mod.ts", "typescript", "export function check(x: any): boolean { return x == 1; }"),
    ]

    with client.websocket_connect("/api/ws/ide-analyze") as ws:
        for idx, (uri, lang, code) in enumerate(samples, start=1):
            ws.send_json(
                {
                    "request_id": f"req-{idx}",
                    "version": idx,
                    "uri": uri,
                    "code": code,
                    "language": lang,
                    "operation": "debug",
                }
            )
            frames = _receive_until_terminal(ws)
            assert frames[0]["type"] == "ack"
            result = frames[-1]
            assert result["type"] == "result"
            assert result["version"] == idx
            assert result["count"] >= 1
            assert result["latency_ms"] < 100.0


def test_websocket_ide_analyze_caches_unchanged_code_and_rejects_stale_versions():
    with client.websocket_connect("/api/ws/ide-analyze") as ws:
        code = "def add(a: int, b: int) -> int:\n    return a + b\n"
        ws.send_json(
            {
                "request_id": "r1",
                "version": 2,
                "uri": "file:///calc.py",
                "code": code,
                "language": "python",
                "operation": "both",
            }
        )
        first = _receive_until_terminal(ws)[-1]
        assert first["type"] == "result"
        assert first["cached"] is False
        assert "add" in first["analysis"]

        # Same code at newer version -> served from LRU cache
        ws.send_json(
            {
                "request_id": "r2",
                "version": 3,
                "uri": "file:///calc.py",
                "code": code,
                "language": "python",
                "operation": "both",
            }
        )
        second = _receive_until_terminal(ws)[-1]
        assert second["type"] == "result"
        assert second["cached"] is True
        assert second["latency_ms"] < 100.0

        # Out-of-order stale version=1 -> cancelled immediately
        ws.send_json(
            {
                "request_id": "r-stale",
                "version": 1,
                "uri": "file:///calc.py",
                "code": "x = 1",
                "language": "python",
            }
        )
        stale = _receive_until_terminal(ws)[-1]
        assert stale["type"] == "cancelled"
        assert stale["reason"] == "stale_version"


def test_websocket_ide_analyze_handles_cancel_and_invalid_payloads():
    with client.websocket_connect("/api/ws/ide-analyze") as ws:
        ws.send_json({"type": "cancel", "uri": "file:///doc.py", "version": 5, "request_id": "c1"})
        cancelled = ws.receive_json()
        assert cancelled["type"] == "cancelled"
        assert cancelled["reason"] == "client_cancelled"

        # Invalid payload (missing code) returns error without closing socket
        ws.send_json({"request_id": "bad", "version": 1})
        err = ws.receive_json()
        assert err["type"] == "error"

        # Connection remains usable after error
        ws.send_json(
            {
                "request_id": "ok",
                "version": 6,
                "uri": "file:///doc.py",
                "code": "x = 1\n",
                "language": "python",
            }
        )
        res = _receive_until_terminal(ws)[-1]
        assert res["type"] == "result"


def test_realtime_session_suppresses_work_superseded_mid_flight():
    def slow_debug(code: str, language: str) -> dict:
        time.sleep(0.03)
        return {"details": [{"severity": "info", "message": code}]}

    session = RealtimeIdeSession(
        debug_runner=slow_debug,
        explain_runner=lambda c, l: {"analysis": c, "suggestions": []},
    )

    async def scenario():
        task1 = asyncio.create_task(
            session.process_request(
                RealtimeAnalysisRequest(
                    request_id="old",
                    version=1,
                    uri="file:///race.py",
                    code="old = 1",
                    language="python",
                )
            )
        )
        await asyncio.sleep(0.005)
        frames2 = await session.process_request(
            RealtimeAnalysisRequest(
                request_id="new",
                version=2,
                uri="file:///race.py",
                code="new = 2",
                language="python",
            )
        )
        frames1 = await task1
        return frames1, frames2

    frames1, frames2 = asyncio.run(scenario())
    assert frames1[-1]["type"] == "cancelled"
    assert frames1[-1]["reason"] == "superseded_during_analysis"
    assert frames2[-1]["type"] == "result"
    assert frames2[-1]["version"] == 2
