"""Tests for the extensible analyzer rule registry and built-in rules."""

import pytest
from fastapi.testclient import TestClient

from app import app, find_bugs
from backend.analyzer import (
    AnalysisContext,
    AnalyzerRule,
    Finding,
    RuleRegistry,
    create_default_registry,
    default_registry,
)

client = TestClient(app)


def test_default_registry_has_stable_unique_rule_ids():
    rules = default_registry.list_rules(include_disabled=True)
    rule_ids = [rule.rule_id for rule in rules]
    assert len(rule_ids) == 10
    assert len(set(rule_ids)) == len(rule_ids)
    assert "python.bare-except" in default_registry
    assert "generic.loose-equality" in default_registry


def test_registry_rejects_duplicate_and_invalid_rules():
    registry = RuleRegistry()
    rule = AnalyzerRule(
        rule_id="custom.example",
        name="Example",
        description="Example rule",
        languages=frozenset({"python"}),
        severity="info",
        check=lambda ctx, r: [],
    )
    registry.register(rule)

    with pytest.raises(ValueError, match="already registered"):
        registry.register(rule)

    with pytest.raises(ValueError, match="rule_id"):
        AnalyzerRule(
            rule_id=" ",
            name="Invalid",
            description="Empty ID",
            languages=frozenset({"python"}),
            severity="info",
            check=lambda ctx, r: [],
        )

    with pytest.raises(ValueError, match="Unsupported severity"):
        AnalyzerRule(
            rule_id="custom.bad-severity",
            name="Bad Severity",
            description="Invalid severity",
            languages=frozenset({"python"}),
            severity="critical",  # type: ignore[arg-type]
            check=lambda ctx, r: [],
        )


def test_language_applicability_filters_rules():
    py_rules = {r.rule_id for r in default_registry.list_rules(language="python")}
    js_rules = {r.rule_id for r in default_registry.list_rules(language="javascript")}
    ts_rules = {r.rule_id for r in default_registry.list_rules(language="typescript")}

    assert "python.bare-except" in py_rules
    assert "generic.loose-equality" not in py_rules

    assert "generic.loose-equality" in js_rules
    assert "generic.loose-equality" in ts_rules
    assert "python.bare-except" not in js_rules


def test_selective_composition_by_include_and_exclude():
    code = (
        "def bad(items=[]):\n"
        "    print(items)\n"
        "    if items == None:\n"
        "        return eval('1')\n"
    )

    only_eval = default_registry.run(code, language="python", rule_ids=["python.dangerous-eval-exec"])
    assert [f.rule_id for f in only_eval] == ["python.dangerous-eval-exec"]

    without_print = default_registry.run(
        code,
        language="python",
        exclude_rule_ids=["python.print-call", "python.none-comparison"],
    )
    ids = {f.rule_id for f in without_print}
    assert "python.mutable-default-arg" in ids
    assert "python.dangerous-eval-exec" in ids
    assert "python.print-call" not in ids
    assert "python.none-comparison" not in ids

    with pytest.raises(KeyError, match="Unknown rule_id"):
        default_registry.compose(rule_ids=["nonexistent.rule"])


def test_adding_custom_rule_without_touching_routes():
    def check_todo_comments(ctx: AnalysisContext, rule: AnalyzerRule) -> list[Finding]:
        return [
            rule.finding(message="Found TODO comment.", line=idx)
            for idx, line in enumerate(ctx.lines, start=1)
            if "TODO" in line
        ]

    custom_registry = create_default_registry()
    custom_registry.register(
        AnalyzerRule(
            rule_id="custom.todo-comment",
            name="TODO Comment",
            description="Flags TODO comments left in code.",
            languages=frozenset({"*"}),
            severity="info",
            default_suggestion="Resolve the TODO or track it in an issue.",
            check=check_todo_comments,
        )
    )

    details, _ = find_bugs(
        "# TODO: refactor\nx = 1\n",
        query="debug",
        context="",
        language="python",
        registry=custom_registry,
    )
    assert len(details) == 1
    assert details[0].rule_id == "custom.todo-comment"
    assert details[0].line == 1
    assert details[0].suggestion == "Resolve the TODO or track it in an issue."


def test_debug_endpoint_preserves_findings_and_exposes_rule_id():
    code = (
        "def f(x=[]):\n"
        "    if x == None:\n"
        "        print(x)\n"
        "    try:\n"
        "        return eval('1')\n"
        "    except:\n"
        "        pass\n"
    )
    response = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    rule_ids = {item["rule_id"] for item in data["details"]}
    assert rule_ids == {
        "python.bare-except",
        "python.silent-except",
        "python.mutable-default-arg",
        "python.dangerous-eval-exec",
        "python.print-call",
        "python.none-comparison",
    }


@pytest.mark.parametrize("language", ["java", "cpp", "go"])
def test_script_rules_skip_languages_where_double_equals_is_normal(language):
    details, _ = find_bugs("if (a == b) { eval(a); }\n", query="debug", context="", language=language)
    assert details == []


@pytest.mark.parametrize("language", ["javascript", "typescript"])
def test_script_findings_are_reported_once_and_ignore_literals(language):
    code = (
        "// a == b, eval(a), console.log(a)\n"
        "const text = 'a == b eval(a) console.log(a)';\n"
        "if (a != b) {\n"
        "  eval(a);\n"
        "  console.log(a);\n"
        "}\n"
    )
    details, _ = find_bugs(code, query="debug", context="", language=language)
    assert [(item.rule_id, item.rule, item.line) for item in details] == [
        ("generic.loose-equality", "loose-equality", 3),
        ("generic.eval-call", "eval-exec", 4),
        ("generic.console-log", "console-log", 5),
    ]

    details, _ = find_bugs(
        code,
        query="debug",
        context="",
        language=language,
        disabled_rules=["loose-equality", "eval-exec", "console-log"],
    )
    assert details == []
