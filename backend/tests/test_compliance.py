"""Tests for the compliance report, the policy and the endpoint."""

import json
import re
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.compliance import (
    FRAMEWORKS,
    RULE_IDS,
    Policy,
    SourceFile,
    check_compliance,
    create_compliance_rules,
    render_markdown,
)
from backend.compliance_api import create_compliance_router

GUIDE = (Path(__file__).resolve().parents[2] / "docs" / "compliance.md").read_text("utf-8")
SQL = 'cursor.execute(f"SELECT a FROM t WHERE id = {user_id}")\n'


def check(files, **policy):
    sources = [SourceFile(path, content) for path, content in files.items()]
    return check_compliance(sources, Policy(**policy))


def statuses(report):
    return {item.requirement.id: item.status for result in report.frameworks for item in result.requirements}


def test_finding_is_reported_for_every_requirement():
    report = check({"a.py": SQL})
    assert report.status == "failed"
    (finding,) = report.findings
    assert (finding.path, finding.finding.line) == ("a.py", 1)
    assert finding.requirements == ("OWASP Top 10:2025 A05:2025", "PCI DSS v4.0.1 6.2.4")
    result = statuses(report)
    assert (result["A05:2025"], result["6.2.4"]) == ("failed", "failed")
    assert (result["A04:2025"], result["A03:2025"], result["6.3.2"]) == ("no_findings", "not_checked", "not_checked")


def test_all_rules_of_the_standards_exist():
    for framework in FRAMEWORKS.values():
        for requirement in framework.requirements:
            assert set(requirement.rules) <= RULE_IDS
            assert requirement.rules or requirement.note, requirement.id
    mapped = {rule for item in FRAMEWORKS.values() for requirement in item.requirements for rule in requirement.rules}
    assert {rule for rule in RULE_IDS if rule.startswith("security.")} <= mapped


def test_rules_without_a_requirement_do_not_run():
    code = "print(1)\nDEBUG = True\n"
    assert [item.finding.rule_id for item in check({"a.py": code}).findings] == ["security.debug-mode"]
    assert check({"a.py": code}, frameworks=["pci-dss-4.0.1"]).findings == ()


def test_fail_on_and_severities():
    code = {"a.py": "DEBUG = True\n"}
    assert check(code).status == "passed"
    assert statuses(check(code))["A02:2025"] == "warning"
    assert check(code, fail_on="warning").status == "failed"
    stricter = check(code, severities={"security.debug-mode": "error"})
    assert (stricter.status, stricter.findings[0].finding.severity) == ("failed", "error")
    assert check({"a.py": SQL}, severities={"security.sql-injection": "warning"}).status == "passed"


def test_findings_of_one_rule_are_limited_for_every_file():
    assert len(check({"a.py": "DEBUG = True\n" * 150, "b.py": "DEBUG = True\n" * 2}).findings) == 102


def test_own_requirements():
    own = [{"id": "SHOP-1", "title": "No print", "rules": ["python.print-call"]}]
    report = check({"a.py": "print(1)\n" + SQL}, frameworks=[], requirements=own, fail_on="info", name="Shop")
    assert [result.framework.id for result in report.frameworks] == ["policy"]
    assert statuses(report) == {"SHOP-1": "failed"}
    assert [item.requirements for item in report.findings] == [("Shop SHOP-1",)]


def test_exceptions_accept_findings_and_keep_them_in_the_report():
    rule = {"rule": "security.sql-injection", "reason": "Only for tests"}
    files = {"tests/a.py": SQL, "src/a.py": SQL}
    report = check(files, exceptions=[{**rule, "path": "tests/*"}])
    assert report.status == "failed"
    assert [(item.path, item.accepted_reason) for item in report.findings] == [
        ("src/a.py", None),
        ("tests/a.py", "Only for tests"),
    ]
    result = report.frameworks[0].requirements[4]
    assert (result.findings, result.accepted) == (1, 1)

    report = check(files, exceptions=[rule])
    assert (report.status, statuses(report)["A05:2025"]) == ("passed", "no_findings")
    other = [{"rule": "security.weak-hash", "reason": "x"}]
    assert check(files, exceptions=other).status == "failed"


@pytest.mark.parametrize(
    ("pattern", "path", "accepted"),
    [("a[1].py", "a[1].py", True), ("a[1].py", "a1.py", False), ("a?.py", "a1.py", False), ("A.py", "a.py", False)],
)
def test_only_the_star_is_special_in_a_path(pattern, path, accepted):
    exception = {"rule": "security.sql-injection", "path": pattern, "reason": "x"}
    assert (check({path: SQL}, exceptions=[exception]).status == "passed") is accepted


@pytest.mark.parametrize(
    ("path", "content", "coverage", "reason"),
    [
        ("a.py", "x = 1", "full", ""),
        ("a.tsx", "const a: number = 1", "full", ""),
        ("a.py", "x = 1\ndef broken(:", "partial", "Line 2"),
        ("a.js", "const a = 'x", "partial", "line 1 has no end"),
        ("a.js", "/* x", "partial", "line 1 has no end"),
        ("a.js", "f((1)", "partial", "brackets"),
        ("a.jsx", "const a = <p>Don't</p>\n", "partial", "has no end"),
        ("a.java", "class A {}", "partial", "Java"),
        ("a.h", "int a;", "partial", "C++"),
        ("a.rb", "x = 1", "none", "supported"),
        ("py", "x = 1", "none", "supported"),
        ("a.py/b", "x = 1", "none", "supported"),
        ("a.py", "x = " + "-" * 20000 + "1", "none", "parsed"),
    ],
)
def test_report_says_what_was_not_checked(path, content, coverage, reason):
    report = check({path: content})
    assert report.files[0].coverage == coverage, report.files[0].reason
    assert reason in report.files[0].reason
    assert report.status == ("passed" if coverage == "full" else "incomplete")
    assert statuses(report)["A05:2025"] == ("no_findings" if coverage == "full" else "not_checked")


def test_card_numbers_are_found_in_files_that_cannot_be_parsed():
    report = check({"a.py": "def broken(:\n'4539578763621486'\n", "b.rb": "x", "c.py": "x = 1\n"})
    assert report.status == "failed"
    result = {item.requirement.id: item for item in report.frameworks[1].requirements}
    assert (result["3.5.1"].status, result["3.5.1"].unchecked_files) == ("failed", ("b.rb",))
    assert (result["8.6.2"].status, result["8.6.2"].unchecked_files) == ("no_findings", ("a.py", "b.rb"))


@pytest.mark.parametrize(
    ("policy", "message"),
    [
        ({"fail_on": "critical"}, "'info', 'warning' or 'error'"),
        ({"fail": "error"}, "Extra inputs"),
        ({"frameworks": ["iso-27001"]}, "owasp-top-10-2025"),
        ({"frameworks": []}, "at least one framework"),
        ({"frameworks": ["pci-dss-4.0.1", "pci-dss-4.0.1"]}, "only once"),
        ({"severities": {"security.x": "error"}}, "no rule 'security.x'"),
        ({"requirements": [{"id": "A", "title": "B", "rules": ["x"]}]}, "no rule 'x'"),
        ({"requirements": [{"id": "A", "title": "B", "rules": []}]}, "at least 1"),
        ({"requirements": [{"id": "A", "title": "B", "rules": ["python.print-call"]}] * 2}, "different"),
        ({"exceptions": [{"rule": "security.weak-hash"}]}, "Field required"),
        ({"exceptions": [{"rule": "security.weak-hash", "reason": " "}]}, "at least 1 character"),
        ({"exceptions": [{"rule": "x", "reason": "y"}]}, "no rule 'x'"),
    ],
)
def test_mistakes_in_a_policy_are_explained(policy, message):
    with pytest.raises(ValidationError, match=re.escape(message)):
        Policy(**policy)


def test_markdown_report():
    exceptions = [{"rule": "security.debug-mode", "reason": "Local | only"}]
    text = render_markdown(check({"a|b.py": SQL + "DEBUG = True\n", "c.go": "x"}, exceptions=exceptions, name="# A\n# B"))
    assert text.startswith("# Compliance report: \\# A \\# B\n\n**Result: Failed**\n")
    assert "| A05:2025 Injection | Failed | 1 | Files not checked: 1. |" in text
    assert "| A03:2025 Software Supply Chain Failures | Not checked | 0 |" in text
    assert "- **a\\|b.py:1** (error): The SQL for `execute()` is built from values." in text
    assert text.index("## Findings") < text.index("## Accepted findings") < text.index("Accepted: Local \\| only")
    assert text.endswith("- c.go: Few rules support Go so far.\n")


# The endpoint


def normalize(path):
    if ".." in path:
        raise ValueError("Bad path.")
    return path.replace("\\", "/")


def post(body, **options):
    limits = {"max_files": 3, "max_file_length": 1000, "max_total_length": 1500}
    app = FastAPI()
    app.include_router(create_compliance_router(normalize_path=normalize, **{**limits, **options}))
    return TestClient(app).post("/api/ai/compliance", json=body)


def test_endpoint():
    response = post({"files": [{"path": "src\\a.py", "content": SQL}]})
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["fail_on"], body["markdown"]) == ("failed", "error", None)
    assert body["files"] == [{"path": "src/a.py", "language": "python", "coverage": "full", "reason": ""}]
    assert [item["id"] for item in body["frameworks"]] == ["owasp-top-10-2025", "pci-dss-4.0.1"]
    assert "doesn't prove compliance" in body["scope"]
    requirement = body["frameworks"][0]["requirements"][4]
    assert (requirement["id"], requirement["status"], requirement["findings"]) == ("A05:2025", "failed", 1)

    body = post({"files": [{"path": "a.py", "content": "x = 1"}], "include_markdown": True}).json()
    assert body["status"] == "passed"
    assert body["markdown"].startswith("# Compliance report: Default policy")


@pytest.mark.parametrize(
    "files",
    [
        [],
        [("a.py", "x"), ("b.py", "x"), ("c.py", "x"), ("d.py", "x")],
        [("a.py", "x" * 1001)],
        [("a.py", "x" * 800), ("b.py", "x" * 800)],
        [("a/b.py", "x"), ("a\\b.py", "x")],
        [("../a.py", "x")],
    ],
)
def test_endpoint_rejects_bad_files(files):
    assert post({"files": [{"path": path, "content": content} for path, content in files]}).status_code == 422


def test_endpoint_explains_mistakes_in_the_policy():
    response = post({"files": [{"path": "a.py", "content": "x"}], "policy": {"fail_on": "bad"}})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "policy", "fail_on"]


def test_endpoint_runs_the_checks_of_the_app():
    def refuse():
        raise HTTPException(status_code=401)

    body = {"files": [{"path": "a.py", "content": "x"}]}
    assert post(body, dependencies=[Depends(refuse)]).status_code == 401


# The guide


def test_examples_in_the_guide_work():
    finding, policy = (json.loads(block) for block in re.findall(r"```json\n(.*?)```", GUIDE, re.S))
    request = json.loads(re.search(r"compliance -H .* -d '(.*)'", GUIDE).group(1))
    body = post(request).json()
    assert body["status"] == "failed"
    assert body["findings"] == [finding]
    assert set(policy) == set(Policy.model_fields)
    Policy(**policy)


def test_table_in_the_guide_matches_the_rules():
    rows = re.findall(r"^\| `([\w.-]+)` \| (\w+) \| (yes|no) \| (yes|no) \| (.*?) ?\| (.*?) ?\|$", GUIDE, re.M)
    rules = {rule.rule_id: rule for rule in create_compliance_rules()}
    mapped = {rule for item in FRAMEWORKS.values() for requirement in item.requirements for rule in requirement.rules}
    assert {row[0] for row in rows} == mapped
    for name, severity, python, script, *requirements in rows:
        rule = rules[name]
        assert severity == rule.severity, name
        assert (python == "yes", script == "yes") == (rule.applies_to("python"), rule.applies_to("typescript")), name
        for framework, listed in zip(FRAMEWORKS.values(), requirements):
            expected = [item.id.removesuffix(":2025") for item in framework.requirements if name in item.rules]
            assert sorted(filter(None, listed.split(", "))) == sorted(expected), name
