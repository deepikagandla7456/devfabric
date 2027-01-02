"""Tests for the DevFabric code snippet library and reuse detection."""

from snippet_library import SnippetLibrary, detect_reusable_patterns


def test_list_and_filter_starter_snippets():
    library = SnippetLibrary()
    all_items = library.list()
    assert len(all_items) >= 3

    py_items = library.list(language="python")
    assert len(py_items) >= 2
    assert all(item.language == "python" for item in py_items)

    retry_items = library.list(tag="retry")
    assert any(item.name == "retry_operation" for item in retry_items)


def test_create_get_and_delete_snippet():
    library = SnippetLibrary()
    created = library.add(
        name="clamp_value",
        language="python",
        code="def clamp_value(x, lo, hi):\n    return max(lo, min(x, hi))\n",
        description="Clamp a numeric value to [lo, hi].",
        tags=["math", "utility"],
    )
    assert created.name == "clamp_value"

    fetched = library.get(created.id)
    assert fetched is not None
    assert fetched.id == created.id

    assert library.delete(created.id) is True
    assert library.get(created.id) is None
    assert library.delete(created.id) is False


def test_detect_duplicate_python_functions_suggests_extraction():
    library = SnippetLibrary()
    code = (
        "def normalize_user(user):\n"
        "    name = user.get('name', '').strip()\n"
        "    email = user.get('email', '').lower()\n"
        "    return {'name': name, 'email': email}\n\n"
        "def normalize_admin(admin):\n"
        "    full_name = admin.get('name', '').strip()\n"
        "    contact = admin.get('email', '').lower()\n"
        "    return {'name': full_name, 'email': contact}\n"
    )
    findings, metadata = detect_reusable_patterns(
        [("service.py", "python", code)],
        library,
    )
    dup_findings = [f for f in findings if f["kind"] == "duplicate_pattern"]
    assert len(dup_findings) == 1
    assert dup_findings[0]["suggested_module"] == "utils/shared_helpers.py"
    assert len(dup_findings[0]["locations"]) == 2
    assert metadata["analyzed_blocks"] == 2


def test_detect_reuse_across_multiple_files():
    library = SnippetLibrary()
    findings, _ = detect_reusable_patterns(
        [
            (
                "src/a.js",
                "javascript",
                (
                    "function formatUser(u) {\n"
                    "  const name = u.name.trim();\n"
                    "  return name.toUpperCase();\n"
                    "}\n"
                ),
            ),
            (
                "src/b.js",
                "javascript",
                (
                    "function formatItem(u) {\n"
                    "  const name = u.name.trim();\n"
                    "  return name.toUpperCase();\n"
                    "}\n"
                ),
            ),
        ],
        library,
    )
    dup_findings = [f for f in findings if f["kind"] == "duplicate_pattern"]
    assert len(dup_findings) == 1
    paths = {loc["path"] for loc in dup_findings[0]["locations"]}
    assert paths == {"src/a.js", "src/b.js"}


def test_detect_reuse_matches_existing_library_snippet():
    library = SnippetLibrary()
    code = (
        "import json\n"
        "def safe_json_loads(raw, default=None):\n"
        "    try:\n"
        "        return json.loads(raw)\n"
        "    except (TypeError, ValueError):\n"
        "        return default\n"
    )
    findings, _ = detect_reusable_patterns(
        [("parser.py", "python", code)],
        library,
    )
    matches = [f for f in findings if f["kind"] == "library_match"]
    assert len(matches) == 1
    assert matches[0]["matched_snippet_id"] == "py-safe-json-loads"


def test_detect_extract_candidate_for_standalone_utility():
    library = SnippetLibrary(seed_defaults=False)
    code = (
        "def compute_discount(price, rate):\n"
        "    if price < 0:\n"
        "        return 0\n"
        "    return round(price * (1 - rate), 2)\n"
    )
    findings, _ = detect_reusable_patterns(
        [("pricing.py", "python", code)],
        library,
    )
    candidates = [f for f in findings if f["kind"] == "extract_candidate"]
    assert len(candidates) == 1
    assert candidates[0]["suggested_name"] == "compute_discount"
    assert candidates[0]["suggested_module"] == "utils/shared_helpers.py"
