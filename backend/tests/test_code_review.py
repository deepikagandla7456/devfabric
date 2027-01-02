"""Tests for the automated PR code review assistant."""

from backend.code_review import parse_unified_diff, review_pull_request


def test_parse_unified_diff_tracks_added_line_numbers():
    diff = (
        "diff --git a/app/service.py b/app/service.py\n"
        "--- a/app/service.py\n"
        "+++ b/app/service.py\n"
        "@@ -10,2 +10,4 @@ def handler():\n"
        "     x = 1\n"
        "+    y = eval(user_input)\n"
        "+    return y\n"
    )
    parsed = parse_unified_diff(diff)
    assert len(parsed) == 1
    assert parsed[0].path == "app/service.py"
    assert parsed[0].added_lines == [
        (11, "    y = eval(user_input)"),
        (12, "    return y"),
    ]


def test_review_requests_changes_on_security_and_correctness_issues():
    diff = (
        "diff --git a/src/auth.py b/src/auth.py\n"
        "--- a/src/auth.py\n"
        "+++ b/src/auth.py\n"
        "@@ -1,2 +1,7 @@\n"
        "+API_KEY = 'sk-1234567890abcdef1234'\n"
        "+def verify(items=[]):\n"
        "+    try:\n"
        "+        return eval(items[0])\n"
        "+    except:\n"
        "+        pass\n"
    )
    review = review_pull_request(title="Add auth helper", diff=diff)
    assert review["verdict"] == "request_changes"
    assert review["stats"]["errors"] >= 2
    assert review["stats"]["warnings"] >= 2
    categories = {c["category"] for c in review["comments"]}
    assert "security" in categories
    assert "correctness" in categories
    assert "testing" in categories


def test_review_approves_clean_pr_with_tests():
    files = [
        ("src/math_utils.py", "def add(a: int, b: int) -> int:\n    return a + b\n"),
        ("tests/test_math_utils.py", "def test_add():\n    assert add(1, 2) == 3\n"),
    ]
    review = review_pull_request(title="Add typed math helper", files=files)
    assert review["verdict"] == "approve"
    assert review["comments"] == []
    assert all(item["passed"] for item in review["checklist"])


def test_review_warns_when_tests_missing_and_flags_js_issues():
    diff = (
        "diff --git a/src/ui.js b/src/ui.js\n"
        "--- a/src/ui.js\n"
        "+++ b/src/ui.js\n"
        "@@ -1,1 +1,3 @@\n"
        "+if (x == 1) {\n"
        "+  console.log('debug');\n"
        "+}\n"
    )
    review = review_pull_request(title="Update UI check", diff=diff)
    assert review["verdict"] == "comment"
    messages = " ".join(c["message"] for c in review["comments"])
    assert "Loose equality" in messages
    assert "console.log()" in messages
    assert "without accompanying test changes" in messages
