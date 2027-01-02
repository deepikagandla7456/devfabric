"""Real-time WebSocket IDE analysis session and fast-path dispatcher.

Provides low-latency (<100ms local path) streaming diagnostics and explanations
over a persistent WebSocket connection with version-based stale-response
suppression and content-hash caching.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections import OrderedDict
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel, Field, field_validator

MAX_CODE_LENGTH = 50_000


class RealtimeAnalysisRequest(BaseModel):
    """Incoming WebSocket frame from an IDE client."""

    request_id: str = Field(..., min_length=1, max_length=128)
    version: int = Field(1, ge=0)
    uri: str = Field("untitled", min_length=1, max_length=512)
    code: str = Field(...)
    language: str = Field("python", min_length=1, max_length=32)
    operation: Literal["debug", "explain", "both"] = "debug"
    local_only: bool = True

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        if len(value) > MAX_CODE_LENGTH:
            raise ValueError(f"Source code exceeds maximum length of {MAX_CODE_LENGTH} characters.")
        return value


class _ResultLRU:
    """Small bounded LRU cache for instant repeated-edit responses."""

    def __init__(self, max_entries: int = 128) -> None:
        self._max_entries = max(1, max_entries)
        self._entries: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def get(self, key: str) -> Optional[dict[str, Any]]:
        value = self._entries.get(key)
        if value is not None:
            self._entries.move_to_end(key)
        return value

    def put(self, key: str, value: dict[str, Any]) -> None:
        self._entries[key] = value
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)


def _cache_key(req: RealtimeAnalysisRequest) -> str:
    digest = hashlib.sha256(req.code.encode("utf-8", errors="replace")).hexdigest()
    return f"{req.language.lower()}:{req.operation}:{int(req.local_only)}:{digest}"


class RealtimeIdeSession:
    """Manages per-connection document versions, cancellation, and caching."""

    def __init__(
        self,
        *,
        debug_runner: Callable[[str, str], dict[str, Any]],
        explain_runner: Callable[[str, str], dict[str, Any]],
        cache_size: int = 128,
    ) -> None:
        self._debug_runner = debug_runner
        self._explain_runner = explain_runner
        self._latest_versions: dict[str, int] = {}
        self._cache = _ResultLRU(max_entries=cache_size)

    def register_version(self, uri: str, version: int) -> bool:
        """Record version for ``uri``. Returns False if ``version`` is already stale."""
        current = self._latest_versions.get(uri, -1)
        if version < current:
            return False
        self._latest_versions[uri] = version
        return True

    def is_stale(self, uri: str, version: int) -> bool:
        """Return True when a newer document version has superseded ``version``."""
        return version < self._latest_versions.get(uri, -1)

    def _compute_payload(self, req: RealtimeAnalysisRequest) -> tuple[dict[str, Any], bool]:
        key = _cache_key(req)
        cached = self._cache.get(key)
        if cached is not None:
            return cached, True

        language = req.language.strip().lower()
        diagnostics: list[dict[str, Any]] = []
        analysis_text = ""
        suggestions: list[str] = []

        if not req.code.strip():
            result = {
                "diagnostics": [],
                "count": 0,
                "analysis": "",
                "suggestions": [],
            }
            self._cache.put(key, result)
            return result, False

        if req.operation in {"debug", "both"}:
            debug_res = self._debug_runner(req.code, language)
            diagnostics = list(debug_res.get("details", []))

        if req.operation in {"explain", "both"}:
            explain_res = self._explain_runner(req.code, language)
            analysis_text = str(explain_res.get("analysis", ""))
            suggestions = list(explain_res.get("suggestions", []))

        result = {
            "diagnostics": diagnostics,
            "count": len(diagnostics),
            "analysis": analysis_text,
            "suggestions": suggestions,
        }
        self._cache.put(key, result)
        return result, False

    async def process_request(self, req: RealtimeAnalysisRequest) -> list[dict[str, Any]]:
        """Process a single IDE analysis frame and return ordered outbound frames."""
        started = time.perf_counter()

        if not self.register_version(req.uri, req.version):
            return [
                {
                    "type": "cancelled",
                    "request_id": req.request_id,
                    "version": req.version,
                    "uri": req.uri,
                    "reason": "stale_version",
                }
            ]

        frames: list[dict[str, Any]] = [
            {
                "type": "ack",
                "request_id": req.request_id,
                "version": req.version,
                "uri": req.uri,
            }
        ]

        computed, was_cached = await asyncio.to_thread(self._compute_payload, req)

        if self.is_stale(req.uri, req.version):
            return [
                {
                    "type": "cancelled",
                    "request_id": req.request_id,
                    "version": req.version,
                    "uri": req.uri,
                    "reason": "superseded_during_analysis",
                }
            ]

        for idx, diag in enumerate(computed["diagnostics"]):
            frames.append(
                {
                    "type": "diagnostic",
                    "request_id": req.request_id,
                    "version": req.version,
                    "uri": req.uri,
                    "index": idx,
                    "diagnostic": diag,
                }
            )

        latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
        frames.append(
            {
                "type": "result",
                "request_id": req.request_id,
                "version": req.version,
                "uri": req.uri,
                "language": req.language.lower(),
                "operation": req.operation,
                "diagnostics": computed["diagnostics"],
                "count": computed["count"],
                "analysis": computed["analysis"],
                "suggestions": computed["suggestions"],
                "cached": was_cached,
                "latency_ms": latency_ms,
            }
        )
        return frames
