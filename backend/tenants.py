"""Multi-tenant organization registry and isolated analysis result storage."""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

TENANT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
DEFAULT_TENANT_ID = "default"


class InvalidTenantError(ValueError):
    """Raised when a tenant/organization identifier is missing or malformed."""


def is_tenant_required() -> bool:
    """Return True when strict tenant header enforcement is enabled."""
    return os.getenv("DEVFABRIC_REQUIRE_TENANT", "").strip().lower() in {"1", "true", "yes"}


def validate_tenant_id(raw_tenant_id: Optional[str]) -> str:
    """Validate and normalize a tenant/organization identifier."""
    if raw_tenant_id is None or not raw_tenant_id.strip():
        if is_tenant_required():
            raise InvalidTenantError(
                "Organization context required. Provide 'X-Tenant-ID' or 'X-Organization-ID' header."
            )
        return DEFAULT_TENANT_ID

    cleaned = raw_tenant_id.strip()
    if not TENANT_ID_PATTERN.match(cleaned):
        raise InvalidTenantError(
            "Invalid tenant ID. Use 1-64 alphanumeric characters, hyphens, or underscores."
        )
    return cleaned


@dataclass
class TenantOrganization:
    """Registered organization/tenant metadata."""

    tenant_id: str
    name: str
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "name": self.name,
            "created_at": self.created_at,
        }


@dataclass
class TenantAnalysisRecord:
    """Analysis result stored strictly within a single tenant's partition."""

    id: str
    tenant_id: str
    operation: str
    language: str
    result: dict[str, Any]
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "operation": self.operation,
            "language": self.language,
            "result": self.result,
            "created_at": self.created_at,
        }


class TenantStore:
    """Isolated per-organization storage for analysis results."""

    def __init__(self) -> None:
        self._orgs: dict[str, TenantOrganization] = {
            DEFAULT_TENANT_ID: TenantOrganization(
                tenant_id=DEFAULT_TENANT_ID,
                name="Default Workspace",
            )
        }
        # Partitioned strictly by tenant_id -> {result_id -> TenantAnalysisRecord}
        self._partitions: dict[str, dict[str, TenantAnalysisRecord]] = {}

    def register_organization(self, tenant_id: str, name: Optional[str] = None) -> TenantOrganization:
        validated_id = validate_tenant_id(tenant_id)
        org = TenantOrganization(
            tenant_id=validated_id,
            name=(name or validated_id).strip(),
        )
        self._orgs[validated_id] = org
        self._partitions.setdefault(validated_id, {})
        return org

    def list_organizations(self) -> list[TenantOrganization]:
        return list(self._orgs.values())

    def get_organization(self, tenant_id: str) -> Optional[TenantOrganization]:
        return self._orgs.get(tenant_id)

    def delete_organization(self, tenant_id: str) -> bool:
        if tenant_id == DEFAULT_TENANT_ID:
            self._partitions.pop(DEFAULT_TENANT_ID, None)
            return True
        existed = self._orgs.pop(tenant_id, None) is not None
        self._partitions.pop(tenant_id, None)
        return existed

    def save_result(
        self,
        *,
        tenant_id: str,
        operation: str,
        language: str,
        result: dict[str, Any],
    ) -> TenantAnalysisRecord:
        validated_id = validate_tenant_id(tenant_id)
        if validated_id not in self._orgs:
            self.register_organization(validated_id)

        partition = self._partitions.setdefault(validated_id, {})
        record_id = f"res-{uuid.uuid4().hex[:12]}"
        record = TenantAnalysisRecord(
            id=record_id,
            tenant_id=validated_id,
            operation=operation,
            language=language,
            result=result,
        )
        partition[record_id] = record
        return record

    def list_results(
        self,
        tenant_id: str,
        *,
        operation: Optional[str] = None,
    ) -> list[TenantAnalysisRecord]:
        partition = self._partitions.get(tenant_id, {})
        records = list(partition.values())
        if operation:
            op = operation.strip().lower()
            records = [r for r in records if r.operation.lower() == op]
        return records

    def get_result(self, tenant_id: str, result_id: str) -> Optional[TenantAnalysisRecord]:
        """Return a result only if it belongs to *tenant_id*."""
        partition = self._partitions.get(tenant_id)
        if partition is None:
            return None
        return partition.get(result_id)

    def delete_result(self, tenant_id: str, result_id: str) -> bool:
        """Delete a result only if it belongs to *tenant_id*."""
        partition = self._partitions.get(tenant_id)
        if partition is None:
            return False
        return partition.pop(result_id, None) is not None
