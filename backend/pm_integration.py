"""Project management integration for syncing DevFabric analysis findings to tasks."""

from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

SEVERITY_ORDER = {"info": 0, "warning": 1, "error": 2}
SUPPORTED_PROVIDERS = {"local", "github", "jira", "linear"}


@dataclass
class AnalysisFindingInput:
    """Normalized analysis finding eligible for task creation/sync."""

    severity: str
    message: str
    path: str = "snippet"
    line: Optional[int] = None
    suggestion: str = ""

    def fingerprint(self) -> str:
        raw = f"{self.path}|{self.line or ''}|{self.severity.lower()}|{self.message.strip()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def task_title(self) -> str:
        loc = f"{self.path}:{self.line}" if self.line else self.path
        prefix = f"[{self.severity.upper()}]"
        summary = self.message.strip()
        if len(summary) > 72:
            summary = f"{summary[:69]}..."
        return f"{prefix} {loc} - {summary}"

    def task_description(self) -> str:
        parts = [
            f"**Severity:** {self.severity.upper()}",
            f"**Location:** `{self.path}`" + (f" (line {self.line})" if self.line else ""),
            f"**Finding:** {self.message.strip()}",
        ]
        if self.suggestion.strip():
            parts.append(f"**Suggested fix:** {self.suggestion.strip()}")
        parts.append(f"**Fingerprint:** `{self.fingerprint()}`")
        return "\n".join(parts)


@dataclass
class TrackedTask:
    """Task record synchronized with a project management tool."""

    id: str
    provider: str
    project: str
    fingerprint: str
    title: str
    description: str
    severity: str
    status: str = "open"
    external_id: str = ""
    external_url: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider": self.provider,
            "project": self.project,
            "fingerprint": self.fingerprint,
            "title": self.title,
            "description": self.description,
            "severity": self.severity,
            "status": self.status,
            "external_id": self.external_id,
            "external_url": self.external_url,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class ProjectManagementClient:
    """Adapter for creating, updating, and closing tasks in PM tools."""

    def create_task(
        self,
        *,
        provider: str,
        project: str,
        finding: AnalysisFindingInput,
    ) -> tuple[str, str]:
        if provider == "local":
            task_num = uuid.uuid4().hex[:6].upper()
            return f"LOCAL-{task_num}", f"local://projects/{project}/tasks/LOCAL-{task_num}"

        if provider == "github":
            token = os.getenv("GITHUB_TOKEN", "").strip()
            if not token:
                raise RuntimeError("GITHUB_TOKEN is required to sync tasks with GitHub Issues.")
            resp = httpx.post(
                f"https://api.github.com/repos/{project}/issues",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                },
                json={
                    "title": finding.task_title(),
                    "body": finding.task_description(),
                    "labels": ["devfabric", f"severity:{finding.severity.lower()}"],
                },
                timeout=15.0,
            )
            resp.raise_for_status()
            data = resp.json()
            return str(data["number"]), data.get("html_url", "")

        if provider == "jira":
            base_url = os.getenv("JIRA_BASE_URL", "").strip().rstrip("/")
            token = os.getenv("JIRA_API_TOKEN", "").strip()
            email = os.getenv("JIRA_EMAIL", "").strip()
            if not (base_url and token and email):
                raise RuntimeError("JIRA_BASE_URL, JIRA_EMAIL, and JIRA_API_TOKEN are required.")
            resp = httpx.post(
                f"{base_url}/rest/api/3/issue",
                auth=(email, token),
                json={
                    "fields": {
                        "project": {"key": project},
                        "summary": finding.task_title(),
                        "description": {
                            "type": "doc",
                            "version": 1,
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [{"type": "text", "text": finding.task_description()}],
                                }
                            ],
                        },
                        "issuetype": {"name": "Task"},
                    }
                },
                timeout=15.0,
            )
            resp.raise_for_status()
            data = resp.json()
            key = data["key"]
            return key, f"{base_url}/browse/{key}"

        if provider == "linear":
            token = os.getenv("LINEAR_API_KEY", "").strip()
            if not token:
                raise RuntimeError("LINEAR_API_KEY is required to sync tasks with Linear.")
            resp = httpx.post(
                "https://api.linear.app/graphql",
                headers={"Authorization": token, "Content-Type": "application/json"},
                json={
                    "query": (
                        "mutation IssueCreate($input: IssueCreateInput!) { "
                        "issueCreate(input: $input) { success issue { id identifier url } } }"
                    ),
                    "variables": {
                        "input": {
                            "teamId": project,
                            "title": finding.task_title(),
                            "description": finding.task_description(),
                        }
                    },
                },
                timeout=15.0,
            )
            resp.raise_for_status()
            issue = resp.json()["data"]["issueCreate"]["issue"]
            return issue["identifier"], issue.get("url", "")

        raise ValueError(f"Unsupported project management provider: {provider}")

    def update_task_status(
        self,
        *,
        provider: str,
        project: str,
        external_id: str,
        status: str,
    ) -> None:
        if provider == "local":
            return

        if provider == "github":
            token = os.getenv("GITHUB_TOKEN", "").strip()
            if not token:
                raise RuntimeError("GITHUB_TOKEN is required to update GitHub Issues.")
            state = "closed" if status == "closed" else "open"
            resp = httpx.patch(
                f"https://api.github.com/repos/{project}/issues/{external_id}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                },
                json={"state": state},
                timeout=15.0,
            )
            resp.raise_for_status()
            return

        if provider in {"jira", "linear"}:
            # External status transitions are workflow-specific; local state tracks sync.
            return

        raise ValueError(f"Unsupported project management provider: {provider}")


class TaskSyncManager:
    """Idempotent task store and sync engine for analysis findings."""

    def __init__(self, client: Optional[ProjectManagementClient] = None) -> None:
        self._tasks: dict[tuple[str, str, str], TrackedTask] = {}
        self._client = client or ProjectManagementClient()

    def list_tasks(
        self,
        *,
        provider: Optional[str] = None,
        project: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[TrackedTask]:
        items = list(self._tasks.values())
        if provider:
            p = provider.strip().lower()
            items = [t for t in items if t.provider == p]
        if project:
            items = [t for t in items if t.project == project.strip()]
        if status:
            s = status.strip().lower()
            items = [t for t in items if t.status == s]
        return items

    def sync_findings(
        self,
        *,
        provider: str,
        project: str,
        findings: list[AnalysisFindingInput],
        close_resolved: bool = True,
        min_severity: str = "info",
    ) -> dict[str, Any]:
        norm_provider = provider.strip().lower()
        if norm_provider not in SUPPORTED_PROVIDERS:
            raise ValueError(
                f"Unsupported provider '{provider}'. Choose one of: {', '.join(sorted(SUPPORTED_PROVIDERS))}."
            )

        min_rank = SEVERITY_ORDER.get(min_severity.strip().lower(), 0)
        eligible = [
            f for f in findings
            if SEVERITY_ORDER.get(f.severity.strip().lower(), 0) >= min_rank
        ]

        now = datetime.now(timezone.utc).isoformat()
        seen_fingerprints: set[str] = set()
        created: list[dict[str, Any]] = []
        updated: list[dict[str, Any]] = []
        closed: list[dict[str, Any]] = []
        unchanged: list[dict[str, Any]] = []

        for finding in eligible:
            fp = finding.fingerprint()
            seen_fingerprints.add(fp)
            key = (norm_provider, project, fp)
            existing = self._tasks.get(key)

            new_title = finding.task_title()
            new_desc = finding.task_description()

            if existing is None:
                ext_id, ext_url = self._client.create_task(
                    provider=norm_provider,
                    project=project,
                    finding=finding,
                )
                task = TrackedTask(
                    id=f"task-{uuid.uuid4().hex[:8]}",
                    provider=norm_provider,
                    project=project,
                    fingerprint=fp,
                    title=new_title,
                    description=new_desc,
                    severity=finding.severity.lower(),
                    status="open",
                    external_id=ext_id,
                    external_url=ext_url,
                    created_at=now,
                    updated_at=now,
                )
                self._tasks[key] = task
                created.append(task.to_dict())
            elif existing.status != "open" or existing.title != new_title or existing.description != new_desc:
                if existing.status != "open":
                    self._client.update_task_status(
                        provider=norm_provider,
                        project=project,
                        external_id=existing.external_id,
                        status="open",
                    )
                existing.status = "open"
                existing.title = new_title
                existing.description = new_desc
                existing.severity = finding.severity.lower()
                existing.updated_at = now
                updated.append(existing.to_dict())
            else:
                unchanged.append(existing.to_dict())

        if close_resolved:
            for (t_provider, t_project, fp), task in self._tasks.items():
                if (
                    t_provider == norm_provider
                    and t_project == project
                    and task.status == "open"
                    and fp not in seen_fingerprints
                ):
                    self._client.update_task_status(
                        provider=norm_provider,
                        project=project,
                        external_id=task.external_id,
                        status="closed",
                    )
                    task.status = "closed"
                    task.updated_at = now
                    closed.append(task.to_dict())

        return {
            "provider": norm_provider,
            "project": project,
            "created_count": len(created),
            "updated_count": len(updated),
            "closed_count": len(closed),
            "unchanged_count": len(unchanged),
            "created": created,
            "updated": updated,
            "closed": closed,
            "tasks": [t.to_dict() for t in self.list_tasks(provider=norm_provider, project=project)],
        }
