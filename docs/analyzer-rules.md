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

## Custom Analysis Pipelines

You can chain rule selection and post-processing filters into reusable, ordered workflows using [`backend/analyzer/pipeline.py`](../backend/analyzer/pipeline.py) and the visual Pipeline Builder in the web UI. The default `find_bugs()` behavior is unchanged.

### Supported Step Types

Each pipeline is an ordered list of `PipelineStep` objects executed against an `AnalysisContext`:

| Step Type | Purpose | Key `config` Fields |
|---|---|---|
| `select_rules` | Run rules from `RuleRegistry` and collect findings. At least one enabled `select_rules` step is required. | `rule_ids` (optional list), `exclude_rule_ids` (optional list), `language` (optional scope), `mode` (`"append"` or `"replace"`) |
| `filter_severity` | Keep findings meeting a severity threshold or set. | `min_severity` (`"info"`, `"warning"`, `"error"`), `severities` (optional list) |
| `filter_rules` | Include or exclude findings by rule ID. | `include_rule_ids` (list), `exclude_rule_ids` (list) |
| `filter_line_range` | Restrict findings to a 1-indexed line span. | `start_line` (int >= 1), `end_line` (int >= 1), `include_file_level` (bool, default `false`) |
| `deduplicate` | Remove duplicate findings with identical rule ID, line, severity, and message. | *(none)* |

### Python Usage

```python
from backend.analyzer import (
    AnalysisContext,
    AnalysisPipeline,
    PipelineStep,
    run_pipeline,
)

pipeline = AnalysisPipeline(
    name="Python High Severity",
    steps=(
        PipelineStep(type="select_rules", config={"language": "python"}),
        PipelineStep(type="filter_severity", config={"min_severity": "warning"}),
        PipelineStep(type="filter_line_range", config={"start_line": 1, "end_line": 50}),
    ),
)

ctx = AnalysisContext.from_code("eval('1')\nprint('hi')\n", language="python")
result = run_pipeline(pipeline, ctx)
print(result.findings)       # Final Finding tuple
print(result.step_results)   # Per-step input/output counts and findings trace
```

### FastAPI Endpoints

Mounted by `create_pipeline_router()` in [`backend/analyzer/pipeline_api.py`](../backend/analyzer/pipeline_api.py):

- `GET /api/ai/pipelines/rules`: List registered rules (optional `?language=` filter).
- `GET /api/ai/pipelines`: List all saved pipelines.
- `POST /api/ai/pipelines`: Validate and save (create or update) a pipeline.
- `GET /api/ai/pipelines/{pipeline_id}`: Fetch a saved pipeline by ID.
- `DELETE /api/ai/pipelines/{pipeline_id}`: Delete a saved pipeline.
- `POST /api/ai/pipelines/{pipeline_id}/run`: Run a saved pipeline on submitted code, returning final findings and per-step traces.
- `POST /api/ai/pipelines/run`: Run an ad-hoc pipeline definition without saving it first.
