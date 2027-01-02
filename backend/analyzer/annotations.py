"""Persistent in-memory annotations for DevFabric analysis results.

Allows developers to attach notes, tags, severity overrides, status tracking,
and threaded replies directly to specific analysis runs or findings.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal, Optional, Sequence
from uuid import uuid4

AnnotationStatus = Literal["open", "acknowledged", "resolved", "wont_fix"]
SeverityOverride = Literal["info", "warning", "error"]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AnnotationReply:
    """Reply attached to an analysis annotation."""

    reply_id: str
    author: str
    body: str
    created_at: str = field(default_factory=_utc_now_iso)


@dataclass
class ResultAnnotation:
    """Note and triage metadata attached to an analysis result or finding."""

    annotation_id: str
    analysis_id: str
    finding_key: str
    author: str
    note: str
    line: Optional[int] = None
    rule_id: str = ""
    status: AnnotationStatus = "open"
    severity_override: Optional[SeverityOverride] = None
    tags: tuple[str, ...] = ()
    replies: list[AnnotationReply] = field(default_factory=list)
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)


class AnnotationStore:
    """Thread-safe, bounded LRU store for analysis result annotations."""

    def __init__(self, max_entries: int = 1000) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be a positive integer.")
        self._max_entries = max_entries
        self._entries: OrderedDict[str, ResultAnnotation] = OrderedDict()
        self._lock = threading.Lock()

    def create(
        self,
        *,
        analysis_id: str,
        note: str,
        author: str = "anonymous",
        finding_key: str = "",
        line: Optional[int] = None,
        rule_id: str = "",
        status: AnnotationStatus = "open",
        severity_override: Optional[SeverityOverride] = None,
        tags: Sequence[str] = (),
    ) -> ResultAnnotation:
        clean_analysis = analysis_id.strip()
        clean_note = note.strip()
        if not clean_analysis:
            raise ValueError("analysis_id must not be empty.")
        if not clean_note:
            raise ValueError("note must not be empty.")
        if line is not None and line < 1:
            raise ValueError("line must be >= 1.")

        clean_tags = tuple(sorted({t.strip().lower() for t in tags if t.strip()}))
        now = _utc_now_iso()
        item = ResultAnnotation(
            annotation_id=f"note-{uuid4().hex[:10]}",
            analysis_id=clean_analysis,
            finding_key=finding_key.strip(),
            author=author.strip() or "anonymous",
            note=clean_note,
            line=line,
            rule_id=rule_id.strip(),
            status=status,
            severity_override=severity_override,
            tags=clean_tags,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._entries[item.annotation_id] = item
            self._entries.move_to_end(item.annotation_id)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
        return item

    def get(self, annotation_id: str) -> Optional[ResultAnnotation]:
        with self._lock:
            return self._entries.get(annotation_id)

    def list(
        self,
        *,
        analysis_id: Optional[str] = None,
        status: Optional[AnnotationStatus] = None,
        tag: Optional[str] = None,
        rule_id: Optional[str] = None,
    ) -> list[ResultAnnotation]:
        norm_tag = tag.strip().lower() if tag else None
        with self._lock:
            items = list(reversed(self._entries.values()))
        if analysis_id:
            items = [i for i in items if i.analysis_id == analysis_id]
        if status:
            items = [i for i in items if i.status == status]
        if norm_tag:
            items = [i for i in items if norm_tag in i.tags]
        if rule_id:
            items = [i for i in items if i.rule_id == rule_id]
        return items

    def update(
        self,
        annotation_id: str,
        *,
        note: Optional[str] = None,
        status: Optional[AnnotationStatus] = None,
        severity_override: Optional[SeverityOverride] = None,
        tags: Optional[Sequence[str]] = None,
    ) -> Optional[ResultAnnotation]:
        with self._lock:
            item = self._entries.get(annotation_id)
            if item is None:
                return None
            if note is not None:
                cleaned = note.strip()
                if not cleaned:
                    raise ValueError("note must not be empty.")
                item.note = cleaned
            if status is not None:
                item.status = status
            if severity_override is not None:
                item.severity_override = severity_override
            if tags is not None:
                item.tags = tuple(sorted({t.strip().lower() for t in tags if t.strip()}))
            item.updated_at = _utc_now_iso()
            return item

    def add_reply(
        self,
        annotation_id: str,
        *,
        author: str,
        body: str,
    ) -> Optional[AnnotationReply]:
        clean_body = body.strip()
        if not clean_body:
            raise ValueError("Reply body must not be empty.")
        with self._lock:
            item = self._entries.get(annotation_id)
            if item is None:
                return None
            reply = AnnotationReply(
                reply_id=f"rep-{uuid4().hex[:8]}",
                author=author.strip() or "anonymous",
                body=clean_body,
            )
            item.replies.append(reply)
            item.updated_at = _utc_now_iso()
            return reply

    def delete(self, annotation_id: str) -> bool:
        with self._lock:
            return self._entries.pop(annotation_id, None) is not None


default_annotation_store = AnnotationStore()
