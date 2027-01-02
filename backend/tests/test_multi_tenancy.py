"""Tests for multi-tenant organization registry and complete data isolation."""

import pytest

from backend.tenants import InvalidTenantError, TenantStore, validate_tenant_id


def test_complete_data_isolation_between_organizations():
    store = TenantStore()
    store.register_organization("org-alpha", "Alpha Corp")
    store.register_organization("org-beta", "Beta Inc")

    alpha_rec = store.save_result(
        tenant_id="org-alpha",
        operation="debug",
        language="python",
        result={"count": 2, "issues": ["eval() used"]},
    )
    beta_rec = store.save_result(
        tenant_id="org-beta",
        operation="explain",
        language="typescript",
        result={"analysis": "Beta summary"},
    )

    # Each org sees only its own results
    alpha_list = store.list_results("org-alpha")
    beta_list = store.list_results("org-beta")
    assert [r.id for r in alpha_list] == [alpha_rec.id]
    assert [r.id for r in beta_list] == [beta_rec.id]

    # Cross-tenant reads and deletes are completely blocked
    assert store.get_result("org-beta", alpha_rec.id) is None
    assert store.get_result("org-alpha", beta_rec.id) is None
    assert store.delete_result("org-beta", alpha_rec.id) is False
    assert store.get_result("org-alpha", alpha_rec.id) is not None

    # Deleting org-alpha purges its data without affecting org-beta
    assert store.delete_organization("org-alpha") is True
    assert store.list_results("org-alpha") == []
    assert store.get_result("org-beta", beta_rec.id) is not None


def test_tenant_id_validation_and_strict_mode(monkeypatch):
    assert validate_tenant_id(None) == "default"
    assert validate_tenant_id("acme_team-1") == "acme_team-1"

    with pytest.raises(InvalidTenantError):
        validate_tenant_id("../escape")

    with pytest.raises(InvalidTenantError):
        validate_tenant_id("bad tenant!")

    monkeypatch.setenv("DEVFABRIC_REQUIRE_TENANT", "true")
    with pytest.raises(InvalidTenantError, match="Organization context required"):
        validate_tenant_id(None)
    assert validate_tenant_id("org-1") == "org-1"
