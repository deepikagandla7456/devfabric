"""Tests for analysis rule A/B testing framework and API endpoints."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import (
    ExperimentStore,
    RuleVariantSpec,
    SampleInput,
    assign_variant,
    summarize_experiment,
)
from backend.analyzer.ab_testing_api import create_ab_testing_router


def _make_client() -> tuple[TestClient, ExperimentStore]:
    store = ExperimentStore(max_experiments=20)
    app = FastAPI()
    app.include_router(create_ab_testing_router(max_code_length=50_000, store=store))
    return TestClient(app), store


def test_deterministic_variant_assignment() -> None:
    first = assign_variant("exp-1", "user-42", traffic_split=0.5)
    second = assign_variant("exp-1", "user-42", traffic_split=0.5)
    assert first == second

    assert assign_variant("exp-1", "anyone", traffic_split=0.0) == "A"
    assert assign_variant("exp-1", "anyone", traffic_split=1.0) == "B"


def test_compare_variants_with_custom_rules_and_outcomes() -> None:
    store = ExperimentStore()
    exp = store.create(
        name="No-print vs default",
        variant_a=RuleVariantSpec(
            name="baseline",
            exclude_rule_ids=("python.dangerous-eval-exec",),
        ),
        variant_b=RuleVariantSpec(
            name="strict-plus-custom",
            custom_rules={
                "version": 1,
                "rules": [
                    {
                        "id": "team.no-todo",
                        "message": "Avoid leftover TODO comments.",
                        "languages": ["python"],
                        "severity": "warning",
                        "match": {"text": "TODO"},
                    }
                ],
            },
        ),
    )

    samples = [
        SampleInput(sample_id="s1", code="def f(x):\n    # TODO: clean\n    return eval(x)\n"),
    ]
    comp = store.compare_samples(exp.experiment_id, samples)
    assert comp.sample_count == 1
    assert comp.findings_b > comp.findings_a
    unique_b_rules = {f.rule_id for f in comp.unique_to_b}
    assert "python.dangerous-eval-exec" in unique_b_rules
    assert "team.no-todo" in unique_b_rules

    # Record clear outcome advantage for variant B.
    store.record_outcome(exp.experiment_id, variant="A", outcome="accepted", count=4)
    store.record_outcome(exp.experiment_id, variant="A", outcome="dismissed", count=16)
    store.record_outcome(exp.experiment_id, variant="B", outcome="fixed", count=18)
    store.record_outcome(exp.experiment_id, variant="B", outcome="dismissed", count=2)

    summary = summarize_experiment(exp)
    assert summary.winner == "B"
    assert summary.confidence >= 0.95
    assert summary.lift_pct > 0


def test_api_ab_testing_lifecycle_and_validation() -> None:
    client, _ = _make_client()

    create_res = client.post(
        "/api/ab-tests",
        json={
            "name": "Strict security rules",
            "variant_a": {"name": "control", "exclude_rule_ids": ["python.dangerous-eval-exec"]},
            "variant_b": {"name": "treatment"},
            "traffic_split": 0.5,
        },
    )
    assert create_res.status_code == 201
    eid = create_res.json()["experiment_id"]

    listed = client.get("/api/ab-tests")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    assign_res = client.post(
        f"/api/ab-tests/{eid}/assign",
        json={"subject_key": "pr-101", "code": "x = eval('1')\n", "language": "python"},
    )
    assert assign_res.status_code == 200
    assert assign_res.json()["variant"] in ("A", "B")

    comp_res = client.post(
        f"/api/ab-tests/{eid}/compare",
        json={"samples": [{"sample_id": "s1", "code": "x = eval('1')\n", "language": "python"}]},
    )
    assert comp_res.status_code == 200
    assert comp_res.json()["findings_b"] > comp_res.json()["findings_a"]

    out_res = client.post(
        f"/api/ab-tests/{eid}/outcome",
        json={"variant": "B", "outcome": "fixed", "count": 10},
    )
    assert out_res.status_code == 200
    assert out_res.json()["variant_b"]["fixed"] == 10

    fetched = client.get(f"/api/ab-tests/{eid}")
    assert fetched.status_code == 200

    deleted = client.delete(f"/api/ab-tests/{eid}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    missing = client.get(f"/api/ab-tests/{eid}")
    assert missing.status_code == 404
