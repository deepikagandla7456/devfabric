"""In-memory session manager for real-time collaborative code reviews.

Coordinates multiple reviewers on a shared code snapshot with line-anchored
annotations, threaded replies, cursor presence, resolution tracking, and
optional automatic seeding from DevFabric's local static analyzer.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import uuid4

from backend.analyzer.rules import default_registry

AnnotationKind = Literal["comment", "suggestion", "issue", "question", "praise"]
ReviewStatus = Literal["open", "approved", "changes_requested", "closed"]

_REVIEWER_COLORS: tuple[str, ...] = (
    "#2563eb",
    "#059669",
    "#d97706",
    "#7c3aed",
    "#db2777",
    "#0891b2",
    "#ea580c",
    "#4f46e5",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_text(value: str, field_name: str, *, max_length: int = 4000) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    if len(cleaned) > max_length:
        raise ValueError(f"{field_name} exceeds maximum length of {max_length} characters.")
    return cleaned


@dataclass
class Participant:
    """A reviewer participating in a collaborative review session."""

    reviewer_id: str
    display_name: str
    color: str
    joined_at: str = field(default_factory=_utc_now_iso)
    active_line: Optional[int] = None


@dataclass
class Reply:
    """A threaded reply on a code review annotation."""

    reply_id: str
    author_id: str
    author_name: str
    body: str
    created_at: str = field(default_factory=_utc_now_iso)


@dataclass
class Annotation:
    """A line-anchored or file-level annotation within a review session."""

    annotation_id: str
    author_id: str
    author_name: str
    kind: AnnotationKind
    body: str
    line: Optional[int] = None
    created_at: str = field(default_factory=_utc_now_iso)
    resolved: bool = False
    resolved_by: Optional[str] = None
    replies: list[Reply] = field(default_factory=list)


@dataclass
class ReviewSession:
    """Shared collaborative code review session state."""

    session_id: str
    title: str
    code: str
    language: str
    created_by: str
    status: ReviewStatus = "open"
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)
    participants: dict[str, Participant] = field(default_factory=dict)
    annotations: list[Annotation] = field(default_factory=list)

    @property
    def line_count(self) -> int:
        return len(self.code.splitlines()) or 1


@dataclass(frozen=True)
class ReviewEvent:
    """Structured event broadcast to all connected reviewers in a session."""

    event_type: str
    session_id: str
    actor_id: str
    payload: dict[str, Any]
    timestamp: str = field(default_factory=_utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.event_type,
            "session_id": self.session_id,
            "actor_id": self.actor_id,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }


def serialize_annotation(item: Annotation) -> dict[str, Any]:
    return {
        "annotation_id": item.annotation_id,
        "author_id": item.author_id,
        "author_name": item.author_name,
        "kind": item.kind,
        "body": item.body,
        "line": item.line,
        "created_at": item.created_at,
        "resolved": item.resolved,
        "resolved_by": item.resolved_by,
        "replies": [
            {
                "reply_id": r.reply_id,
                "author_id": r.author_id,
                "author_name": r.author_name,
                "body": r.body,
                "created_at": r.created_at,
            }
            for r in item.replies
        ],
    }


def serialize_participant(item: Participant) -> dict[str, Any]:
    return {
        "reviewer_id": item.reviewer_id,
        "display_name": item.display_name,
        "color": item.color,
        "joined_at": item.joined_at,
        "active_line": item.active_line,
    }


def serialize_session(session: ReviewSession) -> dict[str, Any]:
    return {
        "session_id": session.session_id,
        "title": session.title,
        "code": session.code,
        "language": session.language,
        "status": session.status,
        "created_by": session.created_by,
        "created_at": session.created_at,
        "updated_at": session.updated_at,
        "line_count": session.line_count,
        "participant_count": len(session.participants),
        "annotation_count": len(session.annotations),
        "unresolved_count": sum(1 for a in session.annotations if not a.resolved),
        "participants": [serialize_participant(p) for p in session.participants.values()],
        "annotations": [serialize_annotation(a) for a in session.annotations],
    }


class ReviewSessionManager:
    """Thread-safe bounded store managing collaborative code review sessions."""

    def __init__(
        self,
        *,
        max_sessions: int = 100,
        max_annotations_per_session: int = 500,
    ) -> None:
        if max_sessions < 1:
            raise ValueError("max_sessions must be a positive integer.")
        if max_annotations_per_session < 1:
            raise ValueError("max_annotations_per_session must be a positive integer.")
        self._max_sessions = max_sessions
        self._max_annotations = max_annotations_per_session
        self._sessions: OrderedDict[str, ReviewSession] = OrderedDict()
        self._lock = threading.Lock()

    def _require_session(self, session_id: str) -> ReviewSession:
        session = self._sessions.get(session_id)
        if session is None:
            raise KeyError(f"Review session '{session_id}' not found.")
        self._sessions.move_to_end(session_id)
        return session

    def _assign_color(self, session: ReviewSession) -> str:
        used = {p.color for p in session.participants.values()}
        for color in _REVIEWER_COLORS:
            if color not in used:
                return color
        return _REVIEWER_COLORS[len(session.participants) % len(_REVIEWER_COLORS)]

    def _validate_line(self, session: ReviewSession, line: Optional[int]) -> Optional[int]:
        if line is None:
            return None
        if line < 1 or line > session.line_count:
            raise ValueError(f"Line {line} is out of range (1-{session.line_count}).")
        return line

    def create_session(
        self,
        *,
        title: str,
        code: str,
        language: str = "python",
        created_by: str = "anonymous",
        auto_analyze: bool = True,
    ) -> ReviewSession:
        clean_title = _clean_text(title, "title", max_length=200)
        if not code or not code.strip():
            raise ValueError("code must not be empty.")
        norm_lang = language.strip().lower() or "python"
        creator = _clean_text(created_by, "created_by", max_length=100)
        now = _utc_now_iso()

        session = ReviewSession(
            session_id=uuid4().hex[:12],
            title=clean_title,
            code=code,
            language=norm_lang,
            created_by=creator,
            created_at=now,
            updated_at=now,
        )

        if auto_analyze:
            for finding in default_registry.run(code, language=norm_lang):
                body = finding.message
                if finding.suggestion:
                    body = f"{body} Suggestion: {finding.suggestion}"
                session.annotations.append(
                    Annotation(
                        annotation_id=f"ann-{uuid4().hex[:8]}",
                        author_id="devfabric-analyzer",
                        author_name="DevFabric Analyzer",
                        kind="issue" if finding.severity in ("error", "warning") else "suggestion",
                        body=body,
                        line=finding.line,
                        created_at=now,
                    )
                )

        with self._lock:
            self._sessions[session.session_id] = session
            self._sessions.move_to_end(session.session_id)
            while len(self._sessions) > self._max_sessions:
                self._sessions.popitem(last=False)
        return session

    def get_session(self, session_id: str) -> Optional[ReviewSession]:
        with self._lock:
            return self._sessions.get(session_id)

    def list_sessions(self) -> list[ReviewSession]:
        with self._lock:
            return list(reversed(self._sessions.values()))

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def join_session(
        self,
        session_id: str,
        reviewer_id: str,
        display_name: str = "",
    ) -> tuple[Participant, ReviewEvent]:
        rid = _clean_text(reviewer_id, "reviewer_id", max_length=100)
        name = display_name.strip()[:100] or rid
        with self._lock:
            session = self._require_session(session_id)
            existing = session.participants.get(rid)
            if existing is not None:
                existing.display_name = name
                participant = existing
            else:
                participant = Participant(
                    reviewer_id=rid,
                    display_name=name,
                    color=self._assign_color(session),
                )
                session.participants[rid] = participant
            session.updated_at = _utc_now_iso()
            event = ReviewEvent(
                event_type="participant_joined",
                session_id=session.session_id,
                actor_id=rid,
                payload={"participant": serialize_participant(participant)},
            )
            return participant, event

    def leave_session(self, session_id: str, reviewer_id: str) -> Optional[ReviewEvent]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            removed = session.participants.pop(reviewer_id, None)
            if removed is None:
                return None
            session.updated_at = _utc_now_iso()
            return ReviewEvent(
                event_type="participant_left",
                session_id=session.session_id,
                actor_id=reviewer_id,
                payload={"reviewer_id": reviewer_id, "display_name": removed.display_name},
            )

    def update_cursor(
        self,
        session_id: str,
        reviewer_id: str,
        line: Optional[int],
    ) -> ReviewEvent:
        with self._lock:
            session = self._require_session(session_id)
            valid_line = self._validate_line(session, line)
            participant = session.participants.get(reviewer_id)
            if participant is not None:
                participant.active_line = valid_line
            session.updated_at = _utc_now_iso()
            return ReviewEvent(
                event_type="cursor_moved",
                session_id=session.session_id,
                actor_id=reviewer_id,
                payload={"reviewer_id": reviewer_id, "line": valid_line},
            )

    def add_annotation(
        self,
        session_id: str,
        *,
        author_id: str,
        author_name: str = "",
        body: str,
        line: Optional[int] = None,
        kind: AnnotationKind = "comment",
    ) -> tuple[Annotation, ReviewEvent]:
        aid = _clean_text(author_id, "author_id", max_length=100)
        name = author_name.strip()[:100] or aid
        clean_body = _clean_text(body, "body", max_length=4000)

        with self._lock:
            session = self._require_session(session_id)
            if len(session.annotations) >= self._max_annotations:
                raise ValueError(
                    f"Session reached maximum of {self._max_annotations} annotations."
                )
            valid_line = self._validate_line(session, line)
            annotation = Annotation(
                annotation_id=f"ann-{uuid4().hex[:8]}",
                author_id=aid,
                author_name=name,
                kind=kind,
                body=clean_body,
                line=valid_line,
            )
            session.annotations.append(annotation)
            session.updated_at = _utc_now_iso()
            event = ReviewEvent(
                event_type="annotation_added",
                session_id=session.session_id,
                actor_id=aid,
                payload={"annotation": serialize_annotation(annotation)},
            )
            return annotation, event

    def add_reply(
        self,
        session_id: str,
        annotation_id: str,
        *,
        author_id: str,
        author_name: str = "",
        body: str,
    ) -> tuple[Reply, ReviewEvent]:
        aid = _clean_text(author_id, "author_id", max_length=100)
        name = author_name.strip()[:100] or aid
        clean_body = _clean_text(body, "body", max_length=4000)

        with self._lock:
            session = self._require_session(session_id)
            target = next(
                (a for a in session.annotations if a.annotation_id == annotation_id), None
            )
            if target is None:
                raise KeyError(f"Annotation '{annotation_id}' not found.")
            reply = Reply(
                reply_id=f"rep-{uuid4().hex[:8]}",
                author_id=aid,
                author_name=name,
                body=clean_body,
            )
            target.replies.append(reply)
            session.updated_at = _utc_now_iso()
            event = ReviewEvent(
                event_type="reply_added",
                session_id=session.session_id,
                actor_id=aid,
                payload={
                    "annotation_id": annotation_id,
                    "reply": {
                        "reply_id": reply.reply_id,
                        "author_id": reply.author_id,
                        "author_name": reply.author_name,
                        "body": reply.body,
                        "created_at": reply.created_at,
                    },
                },
            )
            return reply, event

    def set_annotation_resolved(
        self,
        session_id: str,
        annotation_id: str,
        *,
        reviewer_id: str,
        resolved: bool,
    ) -> tuple[Annotation, ReviewEvent]:
        rid = _clean_text(reviewer_id, "reviewer_id", max_length=100)
        with self._lock:
            session = self._require_session(session_id)
            target = next(
                (a for a in session.annotations if a.annotation_id == annotation_id), None
            )
            if target is None:
                raise KeyError(f"Annotation '{annotation_id}' not found.")
            target.resolved = resolved
            target.resolved_by = rid if resolved else None
            session.updated_at = _utc_now_iso()
            event = ReviewEvent(
                event_type="annotation_resolved" if resolved else "annotation_reopened",
                session_id=session.session_id,
                actor_id=rid,
                payload={
                    "annotation_id": annotation_id,
                    "resolved": resolved,
                    "resolved_by": target.resolved_by,
                },
            )
            return target, event

    def set_status(
        self,
        session_id: str,
        *,
        status: ReviewStatus,
        reviewer_id: str,
    ) -> tuple[ReviewSession, ReviewEvent]:
        rid = _clean_text(reviewer_id, "reviewer_id", max_length=100)
        with self._lock:
            session = self._require_session(session_id)
            session.status = status
            session.updated_at = _utc_now_iso()
            event = ReviewEvent(
                event_type="status_changed",
                session_id=session.session_id,
                actor_id=rid,
                payload={"status": status, "updated_by": rid},
            )
            return session, event


default_review_manager = ReviewSessionManager()
