"""Team and workspace management for shared DevFabric analysis settings.

Provides a thread-safe, bounded store for workspaces with role-based member
management (``owner``, ``admin``, ``member``, ``viewer``), shared analyzer
settings (disabled rules, default language, fail-on threshold), and linked
analysis IDs.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal, Optional, Sequence
from uuid import uuid4

MemberRole = Literal["owner", "admin", "member", "viewer"]
SeverityThreshold = Literal["info", "warning", "error", "none"]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class WorkspaceMember:
    user_id: str
    display_name: str
    role: MemberRole
    joined_at: str = field(default_factory=_utc_now_iso)


@dataclass
class WorkspaceSettings:
    default_language: str = "python"
    disabled_rules: list[str] = field(default_factory=list)
    fail_on: SeverityThreshold = "error"
    auto_cache: bool = True


@dataclass
class Workspace:
    workspace_id: str
    name: str
    description: str
    owner_id: str
    members: dict[str, WorkspaceMember] = field(default_factory=dict)
    settings: WorkspaceSettings = field(default_factory=WorkspaceSettings)
    analysis_ids: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)


class WorkspaceStore:
    """Thread-safe, bounded LRU store for team workspaces."""

    def __init__(self, max_workspaces: int = 200) -> None:
        if max_workspaces < 1:
            raise ValueError("max_workspaces must be a positive integer.")
        self._max = max_workspaces
        self._workspaces: OrderedDict[str, Workspace] = OrderedDict()
        self._lock = threading.Lock()

    def create(
        self,
        *,
        name: str,
        owner_id: str,
        owner_name: str = "",
        description: str = "",
        settings: Optional[WorkspaceSettings] = None,
    ) -> Workspace:
        clean_name = name.strip()
        clean_owner = owner_id.strip()
        if not clean_name:
            raise ValueError("Workspace name must not be empty.")
        if not clean_owner:
            raise ValueError("owner_id must not be empty.")
        now = _utc_now_iso()
        ws = Workspace(
            workspace_id=f"ws-{uuid4().hex[:10]}",
            name=clean_name,
            description=description.strip(),
            owner_id=clean_owner,
            members={
                clean_owner: WorkspaceMember(
                    user_id=clean_owner,
                    display_name=owner_name.strip() or clean_owner,
                    role="owner",
                    joined_at=now,
                )
            },
            settings=settings or WorkspaceSettings(),
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._workspaces[ws.workspace_id] = ws
            self._workspaces.move_to_end(ws.workspace_id)
            while len(self._workspaces) > self._max:
                self._workspaces.popitem(last=False)
        return ws

    def get(self, workspace_id: str) -> Optional[Workspace]:
        with self._lock:
            return self._workspaces.get(workspace_id)

    def list(self, *, member_id: Optional[str] = None) -> list[Workspace]:
        with self._lock:
            items = list(reversed(self._workspaces.values()))
        if member_id:
            items = [ws for ws in items if member_id in ws.members]
        return items

    def delete(self, workspace_id: str) -> bool:
        with self._lock:
            return self._workspaces.pop(workspace_id, None) is not None

    def upsert_member(
        self,
        workspace_id: str,
        *,
        user_id: str,
        display_name: str = "",
        role: MemberRole = "member",
    ) -> WorkspaceMember:
        uid = user_id.strip()
        if not uid:
            raise ValueError("user_id must not be empty.")
        with self._lock:
            ws = self._workspaces.get(workspace_id)
            if ws is None:
                raise KeyError(f"Workspace '{workspace_id}' not found.")
            existing = ws.members.get(uid)
            if existing is not None:
                existing.role = role
                if display_name.strip():
                    existing.display_name = display_name.strip()
                member = existing
            else:
                member = WorkspaceMember(
                    user_id=uid,
                    display_name=display_name.strip() or uid,
                    role=role,
                )
                ws.members[uid] = member
            ws.updated_at = _utc_now_iso()
            return member

    def remove_member(self, workspace_id: str, user_id: str) -> bool:
        with self._lock:
            ws = self._workspaces.get(workspace_id)
            if ws is None:
                raise KeyError(f"Workspace '{workspace_id}' not found.")
            if user_id == ws.owner_id:
                raise ValueError("Cannot remove the workspace owner.")
            removed = ws.members.pop(user_id, None) is not None
            if removed:
                ws.updated_at = _utc_now_iso()
            return removed

    def update_settings(
        self,
        workspace_id: str,
        *,
        default_language: Optional[str] = None,
        disabled_rules: Optional[Sequence[str]] = None,
        fail_on: Optional[SeverityThreshold] = None,
        auto_cache: Optional[bool] = None,
    ) -> WorkspaceSettings:
        with self._lock:
            ws = self._workspaces.get(workspace_id)
            if ws is None:
                raise KeyError(f"Workspace '{workspace_id}' not found.")
            if default_language is not None:
                ws.settings.default_language = default_language.strip().lower() or "python"
            if disabled_rules is not None:
                ws.settings.disabled_rules = sorted({r.strip() for r in disabled_rules if r.strip()})
            if fail_on is not None:
                ws.settings.fail_on = fail_on
            if auto_cache is not None:
                ws.settings.auto_cache = auto_cache
            ws.updated_at = _utc_now_iso()
            return ws.settings


default_workspace_store = WorkspaceStore()
