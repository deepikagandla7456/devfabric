# Analyzer Rule Registry Guide

DevFabric's local static analyzer (`POST /api/ai/debug` and `find_bugs()`) is powered by a typed rule registry in [`backend/analyzer/`](../backend/analyzer/). You can add, test, and selectively compose rules without modifying FastAPI endpoint routing in [`app.py`](../app.py).

## Architecture

- [`backend/analyzer/registry.py`](../backend/analyzer/registry.py): Defines `AnalyzerRule`, `AnalysisContext`, `Finding`, and `RuleRegistry`.
- [`backend/analyzer/rules.py`](../backend/analyzer/rules.py): Defines `BUILTIN_RULES`, `create_default_registry()`, and `default_registry`.
- [`app.py`](../app.py): `find_bugs()` delegates to `default_registry` (or a caller-supplied `RuleRegistry`) and maps `Finding` objects to `DebugIssue` responses.

## Rule Anatomy

Every rule is an immutable `AnalyzerRule`:

- `rule_id`: Stable, unique identifier (e.g. `"python.bare-except"` or `"generic.loose-equality"`).
- `name`: Short human-readable name.
- `description`: Brief explanation of what the rule detects.
- `languages`: `frozenset` of lowercase language names (e.g. `frozenset({"python"})`), or `frozenset({"*"})` for all languages.
- `excluded_languages`: Optional `frozenset` of languages to skip when using `"*"`.
- `severity`: `"info"`, `"warning"`, or `"error"`.
- `default_suggestion`: Default fix guidance attached to findings unless overridden.
- `check`: Function with signature `(ctx: AnalysisContext, rule: AnalyzerRule) -> Sequence[Finding]`.

`AnalysisContext` pre-splits `ctx.lines` and parses `ctx.tree` (or records `ctx.syntax_error`) once for Python inputs so individual rules do not re-parse the source.

## Adding a Built-in Rule

1. Write a check function in [`backend/analyzer/rules.py`](../backend/analyzer/rules.py) using `rule.finding(...)` to construct findings:

   ```python
   def _check_python_todo(ctx: AnalysisContext, rule: AnalyzerRule) -> list[Finding]:
       return [
           rule.finding(message="Found TODO comment.", line=idx)
           for idx, line in enumerate(ctx.lines, start=1)
           if "TODO" in line
       ]
   ```

2. Add an `AnalyzerRule(...)` entry to `BUILTIN_RULES` in [`backend/analyzer/rules.py`](../backend/analyzer/rules.py).
3. Add unit tests in [`backend/tests/test_analyzer_registry.py`](../backend/tests/test_analyzer_registry.py).

No changes to FastAPI routes are needed.

To write a check without Python, see [Custom analysis rules](custom-rules.md).

## Selective Composition

Use `RuleRegistry.compose(...)` or pass `rule_ids` / `exclude_rule_ids` to `run()` or `find_bugs()` to run a subset of rules:

```python
from backend.analyzer import default_registry

security_only = default_registry.compose(rule_ids=["python.dangerous-eval-exec", "generic.eval-call"])
findings = security_only.run("eval('1')", language="python")
```

To test a custom rule in isolation without mutating `default_registry`, start from `create_default_registry()` or an empty `RuleRegistry()`.
