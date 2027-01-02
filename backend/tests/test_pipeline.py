"""Tests for the custom analysis pipeline model, execution engine, and FastAPI endpoints."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import (
    AnalysisContext,
    AnalysisPipeline,
    AnalyzerRule,
    Finding,
    PipelineCapacityError,
    PipelineNotFoundError,
    PipelineStep,
    PipelineStore,
    PipelineValidationError,
    RuleRegistry,
    default_registry,
    run_pipeline,
    validate_pipeline,
)
from backend.analyzer.pipeline_api import create_pipeline_router

SAMPLE_PYTHON = """def greet(items=[]):
    val = eval("1 + 1")
    if val == None:
        print("missing")
    try:
        return val
    except:
        pass
"""

SAMPLE_JS = """function check(x) {
    if (x == 1) {
        console.log(eval("x"));
    }
}
"""


def _make_client(max_code_length: int = 50000, store: PipelineStore | None = None) -> TestClient:
    api = FastAPI()
    api.include_router(
        create_pipeline_router(
            max_code_length=max_code_length,
            store=store if store is not None else PipelineStore(),
        )
    )
    return TestClient(api)


# --- Validation tests ---


def test_validate_pipeline_accepts_valid_chain():
    pipeline = AnalysisPipeline(
        name="Security + High Severity",
        steps=(
            PipelineStep(type="select_rules", config={"rule_ids": ["python.dangerous-eval-exec", "python.print-call"]}),
            PipelineStep(type="filter_severity", config={"min_severity": "warning"}),
            PipelineStep(type="filter_line_range", config={"start_line": 1, "end_line": 10}),
        ),
    )
    validate_pipeline(pipeline)


def test_validate_pipeline_rejects_empty_name_and_empty_steps():
    pipeline = AnalysisPipeline(name="   ", steps=())
    with pytest.raises(PipelineValidationError) as exc_info:
        validate_pipeline(pipeline)
    messages = " ".join(exc_info.value.errors)
    assert "name" in messages.lower()
    assert "at least one step" in messages.lower()


def test_validate_pipeline_requires_enabled_select_rules():
    pipeline = AnalysisPipeline(
        name="Filters Only",
        steps=(
            PipelineStep(type="select_rules", enabled=False, config={}),
            PipelineStep(type="filter_severity", config={"min_severity": "error"}),
        ),
    )
    with pytest.raises(PipelineValidationError) as exc_info:
        validate_pipeline(pipeline)
    assert any("select_rules" in e for e in exc_info.value.errors)


def test_validate_pipeline_rejects_unknown_rule_ids_and_invalid_step_type():
    pipeline = AnalysisPipeline(
        name="Bad Rules",
        steps=(
            PipelineStep(type="select_rules", config={"rule_ids": ["python.does-not-exist"]}),
            PipelineStep(type="unknown_step", config={}),  # type: ignore[arg-type]
        ),
    )
    with pytest.raises(PipelineValidationError) as exc_info:
        validate_pipeline(pipeline)
    messages = " ".join(exc_info.value.errors)
    assert "python.does-not-exist" in messages
    assert "unsupported step type" in messages


def test_validate_pipeline_rejects_invalid_severity_and_line_range():
    pipeline = AnalysisPipeline(
        name="Bad Filters",
        steps=(
            PipelineStep(type="select_rules", config={}),
            PipelineStep(type="filter_severity", config={"min_severity": "critical"}),
            PipelineStep(type="filter_line_range", config={"start_line": 10, "end_line": 3}),
            PipelineStep(type="filter_rules", config={}),
        ),
    )
    with pytest.raises(PipelineValidationError) as exc_info:
        validate_pipeline(pipeline)
    messages = " ".join(exc_info.value.errors)
    assert "min_severity" in messages
    assert "cannot exceed end_line" in messages
    assert "filter_rules" in messages


def test_validate_pipeline_rejects_duplicate_step_ids():
    pipeline = AnalysisPipeline(
        name="Dup IDs",
        steps=(
            PipelineStep(id="s1", type="select_rules", config={}),
            PipelineStep(id="s1", type="deduplicate", config={}),
        ),
    )
    with pytest.raises(PipelineValidationError) as exc_info:
        validate_pipeline(pipeline)
    assert any("duplicate step id" in e for e in exc_info.value.errors)


# --- Execution, ordering, and filter tests ---


def test_run_pipeline_select_rules_and_min_severity_filter():
    ctx = AnalysisContext.from_code(SAMPLE_PYTHON, language="python")
    pipeline = AnalysisPipeline(
        name="Errors Only",
        steps=(
            PipelineStep(type="select_rules", config={}),
            PipelineStep(type="filter_severity", config={"min_severity": "error"}),
        ),
    )
    result = run_pipeline(pipeline, ctx)
    assert result.language == "python"
    assert result.rules_checked > 0
    assert len(result.step_results) == 2
    assert result.step_results[0].output_count > len(result.findings)
    assert all(f.severity == "error" for f in result.findings)
    assert any(f.rule_id == "python.dangerous-eval-exec" for f in result.findings)


def test_run_pipeline_filter_rules_include_and_exclude():
    ctx = AnalysisContext.from_code(SAMPLE_PYTHON, language="python")
    pipeline = AnalysisPipeline(
        name="Rule Filter",
        steps=(
            PipelineStep(type="select_rules", config={}),
            PipelineStep(
                type="filter_rules",
                config={
                    "include_rule_ids": ["python.dangerous-eval-exec", "python.print-call", "python.bare-except"],
                    "exclude_rule_ids": ["python.print-call"],
                },
            ),
        ),
    )
    result = run_pipeline(pipeline, ctx)
    ids = {f.rule_id for f in result.findings}
    assert ids == {"python.dangerous-eval-exec", "python.bare-except"}


def test_run_pipeline_filter_line_range_and_file_level_toggle():
    def _file_level_rule(ctx: AnalysisContext, rule: AnalyzerRule) -> list[Finding]:
        return [rule.finding("File-level notice", line=None)]

    custom_reg = RuleRegistry(
        [
            *default_registry.list_rules(include_disabled=True),
            AnalyzerRule(
                rule_id="custom.file-note",
                name="File Note",
                description="Produces a file-level finding.",
                languages=frozenset({"python"}),
                severity="info",
                check=_file_level_rule,
            ),
        ]
    )
    ctx = AnalysisContext.from_code(SAMPLE_PYTHON, language="python")

    p_exclude_file = AnalysisPipeline(
        name="Lines 1-3 exclude file",
        steps=(
            PipelineStep(type="select_rules", config={}),
            PipelineStep(type="filter_line_range", config={"start_line": 1, "end_line": 3, "include_file_level": False}),
        ),
    )
    res1 = run_pipeline(p_exclude_file, ctx, registry=custom_reg)
    assert all(f.line is not None and 1 <= f.line <= 3 for f in res1.findings)
    assert not any(f.rule_id == "custom.file-note" for f in res1.findings)

    p_include_file = AnalysisPipeline(
        name="Lines 1-3 include file",
        steps=(
            PipelineStep(type="select_rules", config={}),
            PipelineStep(type="filter_line_range", config={"start_line": 1, "end_line": 3, "include_file_level": True}),
        ),
    )
    res2 = run_pipeline(p_include_file, ctx, registry=custom_reg)
    assert any(f.rule_id == "custom.file-note" and f.line is None for f in res2.findings)


def test_run_pipeline_step_ordering_append_replace_deduplicate_and_disabled():
    ctx = AnalysisContext.from_code(SAMPLE_PYTHON, language="python")
    pipeline = AnalysisPipeline(
        name="Chained Steps",
        steps=(
            PipelineStep(
                id="s1",
                type="select_rules",
                config={"rule_ids": ["python.dangerous-eval-exec"]},
            ),
            PipelineStep(
                id="s2",
                type="select_rules",
                config={"rule_ids": ["python.dangerous-eval-exec", "python.print-call"], "mode": "append"},
            ),
            PipelineStep(
                id="s3",
                type="filter_severity",
                enabled=False,
                config={"min_severity": "error"},
            ),
            PipelineStep(id="s4", type="deduplicate", config={}),
        ),
    )
    result = run_pipeline(pipeline, ctx)
    # s1: 1 finding, s2: +2 = 3 findings (duplicate eval), s3 disabled: still 3, s4 dedup: 2 findings
    assert [s.output_count for s in result.step_results] == [1, 3, 3, 2]
    assert result.step_results[2].enabled is False
    assert {f.rule_id for f in result.findings} == {"python.dangerous-eval-exec", "python.print-call"}

    # Mode replace resets earlier findings
    replace_pipeline = AnalysisPipeline(
        name="Replace Step",
        steps=(
            PipelineStep(type="select_rules", config={"rule_ids": ["python.dangerous-eval-exec"]}),
            PipelineStep(type="select_rules", config={"rule_ids": ["python.print-call"], "mode": "replace"}),
        ),
    )
    res_replace = run_pipeline(replace_pipeline, ctx)
    assert {f.rule_id for f in res_replace.findings} == {"python.print-call"}


def test_run_pipeline_language_scoped_select_step():
    js_ctx = AnalysisContext.from_code(SAMPLE_JS, language="javascript")
    pipeline = AnalysisPipeline(
        name="JS Pipeline",
        steps=(
            PipelineStep(type="select_rules", config={"language": "python", "rule_ids": ["python.print-call"]}),
            PipelineStep(type="select_rules", config={"language": "javascript"}),
        ),
    )
    result = run_pipeline(pipeline, js_ctx)
    assert result.step_results[0].output_count == 0
    assert result.step_results[1].output_count >= 2
    assert any(f.rule_id == "generic.loose-equality" for f in result.findings)


def test_pipeline_store_crud_and_capacity():
    store = PipelineStore(max_pipelines=1)
    p1 = AnalysisPipeline(
        id="p1",
        name="First",
        steps=(PipelineStep(type="select_rules", config={}),),
    )
    saved = store.save(p1)
    assert saved.id == "p1"
    assert len(store.list()) == 1
    assert store.get("p1").name == "First"

    # Updating existing pipeline does not hit capacity limit
    p1_updated = AnalysisPipeline(
        id="p1",
        name="First Updated",
        steps=(PipelineStep(type="select_rules", config={}),),
    )
    assert store.save(p1_updated).name == "First Updated"

    # Adding a second pipeline hits capacity limit
    p2 = AnalysisPipeline(id="p2", name="Second", steps=(PipelineStep(type="select_rules", config={}),))
    with pytest.raises(PipelineCapacityError):
        store.save(p2)

    assert store.delete("p1") is True
    assert store.delete("p1") is False
    with pytest.raises(PipelineNotFoundError):
        store.get("p1")


# --- FastAPI endpoint tests ---


def test_api_list_available_rules():
    client = _make_client()
    resp = client.get("/api/ai/pipelines/rules")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == len(body["rules"])
    assert any(r["rule_id"] == "python.dangerous-eval-exec" for r in body["rules"])

    py_resp = client.get("/api/ai/pipelines/rules", params={"language": "javascript"})
    assert py_resp.status_code == 200
    js_ids = {r["rule_id"] for r in py_resp.json()["rules"]}
    assert "generic.loose-equality" in js_ids
    assert "python.bare-except" not in js_ids


def test_api_save_list_get_run_and_delete_pipeline():
    client = _make_client()

    create_resp = client.post(
        "/api/ai/pipelines",
        json={
            "name": "Python High Severity",
            "description": "Checks eval and bare excepts",
            "steps": [
                {"type": "select_rules", "config": {}},
                {"type": "filter_severity", "config": {"min_severity": "warning"}},
            ],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    pipe_id = created["id"]
    assert created["name"] == "Python High Severity"

    list_resp = client.get("/api/ai/pipelines")
    assert list_resp.status_code == 200
    assert list_resp.json()["count"] == 1

    get_resp = client.get(f"/api/ai/pipelines/{pipe_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == pipe_id

    run_resp = client.post(
        f"/api/ai/pipelines/{pipe_id}/run",
        json={"code": SAMPLE_PYTHON, "language": "python"},
    )
    assert run_resp.status_code == 200
    run_body = run_resp.json()
    assert run_body["pipeline_id"] == pipe_id
    assert run_body["count"] == len(run_body["findings"])
    assert len(run_body["steps"]) == 2
    assert all(f["severity"] in {"warning", "error"} for f in run_body["findings"])

    del_resp = client.delete(f"/api/ai/pipelines/{pipe_id}")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True, "pipeline_id": pipe_id}

    assert client.get(f"/api/ai/pipelines/{pipe_id}").status_code == 404
    assert client.delete(f"/api/ai/pipelines/{pipe_id}").status_code == 404


def test_api_run_adhoc_pipeline_and_error_cases():
    client = _make_client(max_code_length=100)

    adhoc_resp = client.post(
        "/api/ai/pipelines/run",
        json={
            "name": "Quick Check",
            "code": "eval('1')\nprint('hi')\n",
            "language": "python",
            "steps": [
                {"type": "select_rules", "config": {}},
                {"type": "filter_line_range", "config": {"start_line": 1, "end_line": 1}},
            ],
        },
    )
    assert adhoc_resp.status_code == 200
    data = adhoc_resp.json()
    assert data["pipeline_id"] is None
    assert data["count"] == 1
    assert data["findings"][0]["rule_id"] == "python.dangerous-eval-exec"

    # Empty code -> 422
    empty_resp = client.post(
        "/api/ai/pipelines/run",
        json={"code": "   ", "language": "python", "steps": [{"type": "select_rules", "config": {}}]},
    )
    assert empty_resp.status_code == 422

    # Oversized code -> 422
    big_resp = client.post(
        "/api/ai/pipelines/run",
        json={"code": "x = 1\n" * 50, "language": "python", "steps": [{"type": "select_rules", "config": {}}]},
    )
    assert big_resp.status_code == 422

    # Invalid pipeline -> 422
    invalid_resp = client.post(
        "/api/ai/pipelines",
        json={"name": "Broken", "steps": [{"type": "filter_severity", "config": {"min_severity": "error"}}]},
    )
    assert invalid_resp.status_code == 422
