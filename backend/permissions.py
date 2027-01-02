"""Granular code-level and result-level permission system for DevFabric."""

from __future__ import annotations

import fnmatch
import json
import os
import posixpath
from dataclasses import dataclass, field
from typing import Any, Optional


class PermissionDeniedError(PermissionError):
    """Raised when a principal lacks permission for a code path or operation."""


def _normalize_glob_path(path: str) -> str:
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    normalized = posixpath.normpath(cleaned)
    return "" if normalized == "." else normalized


def _matches_any_pattern(path: str, patterns: tuple[str, ...]) -> bool:
    norm_path = _normalize_glob_path(path)
    if not norm_path:
        return False
    for pattern in patterns:
        norm_pat = _normalize_glob_path(pattern)
        if not norm_pat:
            continue
        if norm_pat == "*" or norm_pat == "**":
            return True
        if fnmatch.fnmatch(norm_path, norm_pat):
            return True
        # Handle directory prefix globs like "secrets/**" matching "secrets/key.py"
        if norm_pat.endswith("/**"):
            prefix = norm_pat[:-3].rstrip("/")
            if norm_path == prefix or norm_path.startswith(f"{prefix}/"):
                return True
    return False


@dataclass(frozen=True)
class PermissionPolicy:
    """Granular access policy for code paths, operations, and analysis results."""

    principal: str
    allow_paths: tuple[str, ...] = ("*",)
    deny_paths: tuple[str, ...] = ()
    allowed_operations: tuple[str, ...] = ("*",)
    allowed_severities: tuple[str, ...] = ("info", "warning", "error")
    redact_suggestions: bool = False
    redact_snippets: bool = False

    @classmethod
    def from_dict(cls, principal: str, data: dict[str, Any]) -> "PermissionPolicy":
        return cls(
            principal=principal,
            allow_paths=tuple(data.get("allow_paths") or ("*",)),
            deny_paths=tuple(data.get("deny_paths") or ()),
            allowed_operations=tuple(
                op.strip().lower() for op in (data.get("allowed_operations") or ("*",)) if op.strip()
            )
            or ("*",),
            allowed_severities=tuple(
                sev.strip().lower()
                for sev in (data.get("allowed_severities") or ("info", "warning", "error"))
                if sev.strip()
            ),
            redact_suggestions=bool(data.get("redact_suggestions", False)),
            redact_snippets=bool(data.get("redact_snippets", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "principal": self.principal,
            "allow_paths": list(self.allow_paths),
            "deny_paths": list(self.deny_paths),
            "allowed_operations": list(self.allowed_operations),
            "allowed_severities": list(self.allowed_severities),
            "redact_suggestions": self.redact_suggestions,
            "redact_snippets": self.redact_snippets,
        }

    def allows_operation(self, operation: str) -> bool:
        op = operation.strip().lower()
        return "*" in self.allowed_operations or op in self.allowed_operations

    def allows_path(self, path: str) -> bool:
        if _matches_any_pattern(path, self.deny_paths):
            return False
        return _matches_any_pattern(path, self.allow_paths)

    def allows_severity(self, severity: str) -> bool:
        sev = severity.strip().lower()
        return "*" in self.allowed_severities or sev in self.allowed_severities


class PermissionStore:
    """In-memory + env-backed store for principal permission policies."""

    def __init__(self) -> None:
        self._policies: dict[str, PermissionPolicy] = {}
        self._load_from_env()

    def _load_from_env(self) -> None:
        raw = os.getenv("DEVFABRIC_PERMISSIONS", "").strip()
        if not raw:
            return
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return
        if isinstance(parsed, dict):
            for principal, cfg in parsed.items():
                if isinstance(cfg, dict):
                    self._policies[principal] = PermissionPolicy.from_dict(principal, cfg)

    def has_policies(self) -> bool:
        return bool(self._policies)

    def list_policies(self) -> list[PermissionPolicy]:
        return list(self._policies.values())

    def get_policy(self, principal: Optional[str]) -> Optional[PermissionPolicy]:
        if not self._policies:
            return None
        if principal and principal in self._policies:
            return self._policies[principal]
        return self._policies.get("default")

    def set_policy(self, policy: PermissionPolicy) -> PermissionPolicy:
        self._policies[policy.principal] = policy
        return policy

    def delete_policy(self, principal: str) -> bool:
        return self._policies.pop(principal, None) is not None

    def authorize(
        self,
        principal: Optional[str],
        *,
        operation: Optional[str] = None,
        path: Optional[str] = None,
    ) -> Optional[PermissionPolicy]:
        """Verify operation and path permissions; raise PermissionDeniedError on denial."""
        policy = self.get_policy(principal)
        if policy is None:
            return None

        if operation and not policy.allows_operation(operation):
            raise PermissionDeniedError(
                f"Principal '{policy.principal}' is not permitted to run '{operation}'."
            )

        if path and not policy.allows_path(path):
            raise PermissionDeniedError(
                f"Principal '{policy.principal}' is denied access to path '{path}'."
            )

        return policy

    def filter_debug_details(
        self,
        policy: Optional[PermissionPolicy],
        details: list[Any],
    ) -> tuple[list[Any], dict[str, Any]]:
        """Filter and redact debug findings according to the active policy."""
        if policy is None:
            return details, {}

        filtered: list[Any] = []
        redacted_count = 0
        for item in details:
            sev = item["severity"] if isinstance(item, dict) else item.severity
            if not policy.allows_severity(sev):
                redacted_count += 1
                continue

            if policy.redact_suggestions:
                if isinstance(item, dict):
                    cloned = dict(item)
                    cloned["suggestion"] = "[REDACTED]" if cloned.get("suggestion") else ""
                    filtered.append(cloned)
                else:
                    filtered.append(
                        item.model_copy(
                            update={"suggestion": "[REDACTED]" if item.suggestion else ""}
                        )
                    )
            else:
                filtered.append(item)

        meta = {
            "principal": policy.principal,
            "filtered_findings": redacted_count,
            "redact_suggestions": policy.redact_suggestions,
        }
        return filtered, meta

    def filter_project_results(
        self,
        policy: Optional[PermissionPolicy],
        summaries: list[Any],
        findings: list[Any],
    ) -> tuple[list[Any], list[Any], dict[str, Any]]:
        """Filter multi-file project summaries and findings by path & severity."""
        if policy is None:
            return summaries, findings, {}

        allowed_paths: set[str] = set()
        filtered_summaries: list[Any] = []
        denied_files = 0

        for summary in summaries:
            path = summary["path"] if isinstance(summary, dict) else summary.path
            if policy.allows_path(path):
                allowed_paths.add(path)
                filtered_summaries.append(summary)
            else:
                denied_files += 1

        filtered_findings: list[Any] = []
        filtered_finding_count = 0
        for finding in findings:
            f_path = finding["path"] if isinstance(finding, dict) else finding.path
            f_sev = finding["severity"] if isinstance(finding, dict) else finding.severity
            if f_path in allowed_paths and policy.allows_severity(f_sev):
                if policy.redact_suggestions:
                    if isinstance(finding, dict):
                        cloned = dict(finding)
                        cloned["suggestion"] = "[REDACTED]" if cloned.get("suggestion") else ""
                        filtered_findings.append(cloned)
                    else:
                        filtered_findings.append(
                            finding.model_copy(
                                update={"suggestion": "[REDACTED]" if finding.suggestion else ""}
                            )
                        )
                else:
                    filtered_findings.append(finding)
            else:
                filtered_finding_count += 1

        meta = {
            "principal": policy.principal,
            "denied_files": denied_files,
            "filtered_findings": filtered_finding_count,
        }
        return filtered_summaries, filtered_findings, meta
