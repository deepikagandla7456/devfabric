"""Tests for semantic code understanding engine and API endpoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import analyze_semantics
from backend.analyzer.semantic_api import create_semantic_router


def test_python_business_logic_domain_rules_and_patterns() -> None:
    code = (
        "class InvoiceRepository:\n"
        "    def get_invoice(self, cursor, invoice_id: str):\n"
        "        return cursor.execute('SELECT * FROM invoices WHERE id = ?', (invoice_id,))\n"
        "\n"
        "    def create_invoice(self, cursor, invoice, user):\n"
        "        if user.role != 'admin':\n"
        "            raise PermissionError('admin role required')\n"
        "        if invoice.amount > 1000:\n"
        "            invoice.status = 'pending_review'\n"
        "        else:\n"
        "            invoice.status = 'approved'\n"
        "        cursor.commit()\n"
        "        send_email(user.email, 'Invoice updated')\n"
        "        return invoice\n"
    )

    report = analyze_semantics(code, "python", context="billing approval workflow")
    assert report.metadata["provider"] == "local-semantic-analyzer"

    domain_names = {d.domain for d in report.domains}
    assert "payments" in domain_names
    assert "persistence" in domain_names
    assert "authentication" in domain_names

    rule_types = {r.rule_type for r in report.business_rules}
    assert "authorization" in rule_types
    assert "threshold" in rule_types
    assert "state-transition" in rule_types
    assert "guard" in rule_types

    effect_kinds = {e.kind for e in report.side_effects}
    assert "database" in effect_kinds
    assert "messaging" in effect_kinds

    pattern_ids = {p.pattern_id for p in report.patterns}
    assert "arch.repository" in pattern_ids
    assert "domain.validation-gate" in pattern_ids
    assert "domain.state-machine" in pattern_ids
    assert "security.authorization-check" in pattern_ids
    assert "arch.event-dispatch" in pattern_ids

    assert "InvoiceRepository" in report.entities
    assert report.purity_ratio < 1.0


def test_pure_calculation_function_intent_and_purity() -> None:
    code = (
        "def calculate_discount(price: float, rate: float) -> float:\n"
        '    """Compute discounted price."""\n'
        "    total = price * (1 - rate)\n"
        "    return total\n"
    )
    report = analyze_semantics(code, "python")
    assert report.primary_intent == "calculate"
    assert report.purity_ratio == 1.0
    assert report.side_effects == ()
    assert any(r.rule_type == "calculation" for r in report.business_rules)


def test_typescript_semantic_analysis() -> None:
    code = (
        "export async function fetchOrders(userId: string) {\n"
        "  if (retries >= 3) {\n"
        "    return fetch('/api/orders');\n"
        "  }\n"
        "}\n"
    )
    report = analyze_semantics(code, "typescript")
    assert report.language == "typescript"
    assert any(s.name == "fetchOrders" and s.intent == "read" for s in report.symbols)
    assert any(e.kind == "network" for e in report.side_effects)
    assert any(p.pattern_id == "reliability.retry" for p in report.patterns)


def test_api_semantic_endpoint_and_validation() -> None:
    app = FastAPI()
    app.include_router(create_semantic_router(max_code_length=50_000))
    client = TestClient(app)

    ok = client.post(
        "/api/ai/semantic",
        json={
            "code": "def validate_email(email: str) -> bool:\n    return '@' in email\n",
            "language": "PYTHON",
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["language"] == "python"
    assert body["primary_intent"] == "validate"
    assert body["purity_ratio"] == 1.0

    empty = client.post("/api/ai/semantic", json={"code": "   ", "language": "python"})
    assert empty.status_code == 422

    bad_lang = client.post("/api/ai/semantic", json={"code": "x = 1", "language": "ruby"})
    assert bad_lang.status_code == 422
