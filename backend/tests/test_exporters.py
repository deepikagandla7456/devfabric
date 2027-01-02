"""Deterministic unit and API tests for multi-format report exports."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.exporters import export_analysis_result
from backend.exporters_api import create_export_router


def _build_client() -> TestClient:
    test_app = FastAPI()
    test_app.include_router(create_export_router())
    return TestClient(test_app)


def test_export_json_markdown_html_and_pdf():
    kwargs = dict(
        title="Sample Report",
        operation="explain",
        language="python",
        analysis="Summary with <script>alert(1)</script> & (parens)",
        suggestions=["Add type hints"],
        issues=["[WARNING] (Line 1) bare except"],
        tests=["def test_ok():\n    assert True"],
        metadata={"provider": "local-analyzer"},
    )

    raw_json, json_type, json_name = export_analysis_result("json", **kwargs)
    assert json_type.startswith("application/json")
    assert json_name == "sample-report.json"
    parsed = json.loads(raw_json.decode("utf-8"))
    assert parsed["title"] == "Sample Report"
    assert parsed["suggestions"] == ["Add type hints"]

    raw_md, md_type, md_name = export_analysis_result("markdown", **kwargs)
    assert md_type.startswith("text/markdown")
    assert md_name == "sample-report.md"
    md_text = raw_md.decode("utf-8")
    assert "# Sample Report" in md_text
    assert "```python" in md_text

    raw_html, html_type, html_name = export_analysis_result("html", **kwargs)
    assert html_type.startswith("text/html")
    assert html_name == "sample-report.html"
    html_text = raw_html.decode("utf-8")
    assert "<script>" not in html_text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text

    raw_pdf, pdf_type, pdf_name = export_analysis_result("pdf", **kwargs)
    assert pdf_type == "application/pdf"
    assert pdf_name == "sample-report.pdf"
    assert raw_pdf.startswith(b"%PDF-1.4\n")
    assert raw_pdf.endswith(b"%%EOF\n")
    assert b"xref\n" in raw_pdf
    assert b"\\(parens\\)" in raw_pdf


def test_export_rejects_unknown_format():
    with pytest.raises(ValueError, match="Unsupported export format"):
        export_analysis_result("docx")  # type: ignore[arg-type]


def test_export_pdf_paginates_long_reports():
    long_analysis = "\n".join(f"Line {idx}: analysis detail" for idx in range(120))
    raw_pdf, _, _ = export_analysis_result("pdf", title="Long Report", analysis=long_analysis)
    assert raw_pdf.startswith(b"%PDF-1.4\n")
    assert raw_pdf.count(b"/Type /Page ") >= 2


def test_export_endpoint_returns_attachment_and_validates_format():
    client = _build_client()

    bad = client.post("/api/ai/export", json={"format": "xml"})
    assert bad.status_code == 422

    res = client.post(
        "/api/ai/export",
        json={"format": "pdf", "title": "My Report!", "analysis": "Clean code."},
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert 'filename="my-report.pdf"' in res.headers["content-disposition"]
    assert res.content.startswith(b"%PDF-1.4\n")
