"""Contract tests for the ``GET /`` service overview response."""

import pytest
from fastapi.testclient import TestClient

import app as app_module

client = TestClient(app_module.app)

# Written out literally so that renaming or removing a path fails the test.
EXPECTED_ENDPOINTS = {
    "health": "/api/health",
    "capabilities": "/api/ai/capabilities",
    "explain_stream": "/api/ai/explain/stream",
    "debug_stream": "/api/ai/debug/stream",
    "generate_tests_stream": "/api/ai/generate-tests/stream",
    "refactor": "/api/ai/refactor",
    "docstring": "/api/ai/docstring",
    "jobs_submit": "/api/jobs/analyze",
    "jobs_list": "/api/jobs",
    "jobs_status": "/api/jobs/{job_id}",
    "explain": "/api/ai/explain",
    "generate_tests": "/api/ai/generate-tests",
    "debug": "/api/ai/debug",
    "analyze_project": "/api/ai/analyze-project",
}


@pytest.fixture(params=["", "dummy-test-key"], ids=["without-llm-key", "with-llm-key"])
def overview(request, monkeypatch):
    """Return the ``GET /`` body with and without an LLM key configured."""
    monkeypatch.setenv("OPENAI_API_KEY", request.param)
    response = client.get("/")
    assert response.status_code == 200
    return response.json()


def test_overview_identifies_the_service(overview):
    assert overview["name"] == "DevFabric AI Platform"
    assert overview["version"] == app_module.APP_VERSION
    assert overview["status"] == "running"


def test_overview_points_to_working_docs(overview):
    assert overview["docs"] == "/docs"
    assert client.get(overview["docs"]).status_code == 200


def test_overview_advertises_expected_endpoints(overview):
    assert overview["endpoints"] == EXPECTED_ENDPOINTS


def test_advertised_endpoints_are_registered_routes():
    registered = set(app_module.app.openapi()["paths"])
    advertised = set(client.get("/").json()["endpoints"].values())
    assert advertised <= registered, f"Unregistered paths: {advertised - registered}"
