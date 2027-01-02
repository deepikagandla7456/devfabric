"""Validate the shipped starter custom-rules configuration example."""

from __future__ import annotations

import json
from pathlib import Path

from backend.analyzer.custom_rules import parse_rules
from backend.analyzer.registry import RuleRegistry

EXAMPLE_CONFIG = Path(__file__).resolve().parents[2] / "devfabric-rules.example.json"


def test_example_rules_config_parses_cleanly():
    payload = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    rules = parse_rules(payload)
    assert len(rules) >= 4
    rule_ids = {rule.rule_id for rule in rules}
    assert "team.no-pickle" in rule_ids
    assert "team.request-timeout" in rule_ids
    assert "team.no-debugger" in rule_ids


def test_example_rules_config_flags_expected_python_and_js_patterns():
    payload = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    registry = RuleRegistry(parse_rules(payload))

    py_findings = registry.run(
        "import pickle\nimport requests\n# TODO: add retry\nrequests.get('https://example.com')\n",
        "python",
    )
    py_ids = {finding.rule_id for finding in py_findings}
    assert "team.no-pickle" in py_ids
    assert "team.request-timeout" in py_ids
    assert "team.todo-comment" in py_ids

    js_findings = registry.run("function run() {\n  debugger;\n}\n", "javascript")
    js_ids = {finding.rule_id for finding in js_findings}
    assert "team.no-debugger" in js_ids
    assert "team.no-pickle" not in js_ids
