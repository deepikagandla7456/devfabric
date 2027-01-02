"""Analysis history store with full-text search, multi-facet filtering, and pagination."""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Optional, Sequence
from uuid import uuid4

Operation = Literal["explain", "debug", "refactor", "generate_tests", "custom"]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class HistoryEntry:
    """Recorded snapshot of a single DevFabric analysis run."""

    entry_id: str
    operation: Operation
    language: str
    summary: str
    finding_count: int
    error_count: int
    warning_count: int
    info_count: int
    file_path: str = ""
    tags: tuple[str, ...] = ()
    code_preview: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_utc_now_iso)


class HistoryStore:
    """Thread-safe, bounded LRU store supporting search and filtering."""

    def __init__(self, max_entries: int = 1000) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be a positive integer.")
        self._max_entries = max_entries
        self._entries: OrderedDict[str, HistoryEntry] = OrderedDict()
        self._lock = threading.Lock()

    def record(
        self,
        *,
        operation: Operation,
        language: str,
        summary: str,
        finding_count: int = 0,
        error_count: int = 0,
        warning_count: int = 0,
        info_count: int = 0,
        file_path: str = "",
        tags: Sequence[str] = (),
        code_preview: str = "",
        payload: Optional[dict[str, Any]] = None,
    ) -> HistoryEntry:
        clean_summary = summary.strip()
        if not clean_summary:
            raise ValueError("summary must not be empty.")
        entry = HistoryEntry(
            entry_id=f"hist-{uuid4().hex[:10]}",
            operation=operation,
            language=language.strip().lower() or "python",
            summary=clean_summary,
            finding_count=max(0, finding_count),
            error_count=max(0, error_count),
            warning_count=max(0, warning_count),
            info_count=max(0, info_count),
            file_path=file_path.strip(),
            tags=tuple(sorted({t.strip().lower() for t in tags if t.strip()})),
            code_preview=code_preview[:500],
            payload=dict(payload or {}),
        )
        with self._lock:
            self._entries[entry.entry_id] = entry
            self._entries.move_to_end(entry.entry_id)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
        return entry

    def get(self, entry_id: str) -> Optional[HistoryEntry]:
        with self._lock:
            return self._entries.get(entry_id)

    def delete(self, entry_id: str) -> bool:
        with self._lock:
            return self._entries.pop(entry_id, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def search(
        self,
        *,
        q: Optional[str] = None,
        language: Optional[str] = None,
        operation: Optional[Operation] = None,
        tag: Optional[str] = None,
        min_findings: Optional[int] = None,
        has_errors: Optional[bool] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        offset: int = 0,
        limit: int = 25,
    ) -> tuple[list[HistoryEntry], int]:
        """Return ``(page_items, total_matching)`` ordered newest first."""
        norm_q = q.strip().lower() if q else ""
        norm_lang = language.strip().lower() if language else ""
        norm_tag = tag.strip().lower() if tag else ""

        with self._lock:
            items = list(reversed(self._entries.values()))

        filtered: list[HistoryEntry] = []
        for entry in items:
            if norm_lang and entry.language != norm_lang:
                continue
            if operation and entry.operation != operation:
                continue
            if norm_tag and norm_tag not in entry.tags:
                continue
            if min_findings is not None and entry.finding_count < min_findings:
                continue
            if has_errors is True and entry.error_count == 0:
                continue
            if has_errors is False and entry.error_count > 0:
                continue
            if since and entry.created_at < since:
                continue
            if until and entry.created_at > until:
                continue
            if norm_q:
                haystack = " ".join(
                    [entry.summary, entry.file_path, entry.code_preview, " ".join(entry.tags)]
                ).lower()
                if norm_q not in haystack:
                    continue
            filtered.append(entry)

        total = len(filtered)
        safe_offset = max(0, offset)
        safe_limit = max(1, min(100, limit))
        return filtered[safe_offset : safe_offset + safe_limit], total


default_history_store = HistoryStore()
