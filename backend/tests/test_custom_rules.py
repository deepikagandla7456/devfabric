"""Tests for custom analysis rules written in JSON."""

import json
import re
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.analyzer import BUILTIN_RULES, RuleRegistry
from backend.analyzer import custom_rules as module
from backend.analyzer.custom_rules import RuleFormatError, load_rules, main, parse_rules
from backend.analyzer.custom_rules_api import create_custom_rules_router

GUIDE = Path(__file__).resolve().parents[2] / "docs" / "custom-rules.md"


def rule(match, **changes):
    return {"id": "team.rule", "message": "Found {match}.", "languages": ["python"], "match": match, **changes}


def rule_file(*rules):
    return {"version": 1, "rules": list(rules)}


def lines(match, code, language="python", **changes):
    """Return the lines that one condition finds."""
    registry = RuleRegistry(parse_rules(rule_file(rule(match, languages=[language], **changes))))
    return [finding.line for finding in registry.run(code, language)]


def problems(data):
    with pytest.raises(RuleFormatError) as error:
        parse_rules(data)
    return {problem.path: problem.message for problem in error.value.problems}


# Calls


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("eval", [1]),
        ("cursor.execute", [2]),
        ("*.execute", [2, 3, 4]),
        ("self.*.execute", [3]),
        ("execute", []),
        ("cursor.exec", []),
    ],
)
def test_call_matches_the_whole_name(pattern, expected):
    code = "eval(x)\ncursor.execute(q)\nself.db.execute(q)\nconnect().cursor().execute(q)\n# eval(y)\ns = 'eval(z)'\n"
    assert lines({"call": pattern}, code) == expected


def test_overlapping_wildcards_need_enough_characters():
    assert lines({"call": "aba*ba"}, "aba()\nababa()\n") == [2]


@pytest.mark.parametrize(
    "code",
    [
        "import requests\nrequests.get(u)\n",
        "import requests as r\nr.get(u)\n",
        "from requests import get\nget(u)\n",
        "from requests import get as fetch\nfetch(u)\n",
    ],
)
def test_call_follows_renamed_imports(code):
    assert lines({"call": "requests.get"}, code) == [2]


def test_call_can_require_or_forbid_a_named_argument():
    code = "get(u)\nget(u, timeout=1)\nget(u, **options)\n"
    # Line 3 may pass a timeout, so it isn't reported.
    assert lines({"call": "get", "without_argument": "timeout"}, code) == [1]
    assert lines({"call": "get", "with_argument": "timeout"}, code) == [2]


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("save(a)", [1]),
        ("x = new save(a)", [1]),
        ("const y = ok ? save(a) : 0", [1]),
        ("// save(a)\n'save(a)'", []),
        ("function save(a) {}", []),
        ("function* save(a) {}", []),
        ("declare function save(a): void", []),
        ("class A {\n  save(a) { return a }\n}", []),
        ("class A {\n  async save(a): Promise<void> {}\n}", []),
        ("const o = { a, save(b) { return b } }", []),
        ("store.save(a)", []),
    ],
)
def test_javascript_calls_are_not_mixed_up_with_definitions(code, expected):
    assert lines({"call": "save"}, code, "typescript") == expected


def test_javascript_call_of_a_method():
    code = "console.log(a)\nwindow.console.log(b)\nthis.log(c)\nmake().log(d)\na?.log(e)\nif (log) {}\nmap.delete(k)"
    assert lines({"call": "*.log"}, code, "javascript") == [1, 2, 3, 4, 5]
    assert lines({"call": "console.log"}, code, "javascript") == [1]
    assert lines({"call": "map.delete"}, code, "javascript") == [7]
    assert lines({"call": "if"}, code, "javascript") == []


# Imports


def test_python_import_finds_the_module_and_its_parts():
    code = "import os.path\nfrom os import sep, path\nimport ossaudiodev\nfrom . import os\n"
    assert lines({"import": "os"}, code) == [1, 2]
    assert lines({"import": "os.path"}, code) == [1, 2]
    assert lines({"import": "oss*"}, code) == [3]
    assert lines({"import": ".*"}, code) == [4]


def test_javascript_imports():
    code = (
        "import fp from 'lodash/fp'\nimport \"lodash\"\nconst a = require('lodash')\n"
        "const b = await import('lodash')\nexport { c } from 'lodash'\n// import 'lodash'\nconst d = 'lodash'\n"
    )
    assert lines({"import": "lodash"}, code, "javascript") == [1, 2, 3, 4, 5]


# Text and functions


def test_text_options():
    code = "TODO one\ntodo two\nTODOS\n"
    assert lines({"text": "TODO"}, code) == [1, 3]
    assert lines({"text": "TODO", "whole_word": True}, "x = 1  # TODO\nTODOS = 1\nMY_TODO = 1\nTODOS, TODO = 1, 2\n") == [1, 4]
    assert lines({"text": "ToDo", "ignore_case": True}, code) == [1, 2, 3]
    # Signs in the text have no special meaning.
    assert lines({"text": "a.b(", "whole_word": True}, "a.b(c)\naxb(c)\nda.b(c)\n") == [1]


@pytest.mark.parametrize("language", ["python", "java", "cpp", "go"])
def test_text_works_in_every_language_with_wildcards(language):
    assert lines({"text": "key*="}, "key = 1\n= key\nkey: 1\n", language) == [1]


FUNCTIONS = '''\
def short(a, b):
    """Add."""
    return a + b

class A:
    def method(self, a, *, b):
        x = a
        return x + b

async def get_all(a, b, c): ...
'''


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ({"max_lines": 2}, [1, 6]),
        ({"max_lines": 3}, []),
        ({"max_arguments": 2}, [10]),
        ({"missing_docstring": True}, [6, 10]),
        ({"name": "get_*"}, [10]),
        ({"name": "*", "max_lines": 2, "max_arguments": 2}, [1, 6, 10]),
        ({"name": "short", "max_arguments": 2}, []),
    ],
)
def test_functions(condition, expected):
    assert lines({"function": condition}, FUNCTIONS) == expected


# Combinations


def test_all_reports_the_first_condition_with_lines():
    match = {"all": [{"not": {"import": "tenacity"}}, {"call": "get"}, {"text": "other"}]}
    assert lines(match, "other\nget()\n") == [2]
    assert lines(match, "get()\n") == []
    assert lines(match, "import tenacity\nother\nget()\n") == []


def test_any_reports_every_line_once():
    match = {"any": [{"text": "b"}, {"text": "b"}, {"text": "a"}, {"text": "missing"}]}
    assert lines(match, "a\nb\n") == [1, 2]
    assert lines(match, "c\n") == []


def test_rule_without_a_line_is_about_the_file():
    registry = RuleRegistry(parse_rules(rule_file(rule({"not": {"text": "Copyright"}}))))
    (finding,) = registry.run("x = 1\n")
    assert (finding.line, finding.message) == (None, "Found this file.")
    assert registry.run("# Copyright\n") == []


def test_rules_that_need_parsed_code_are_skipped_after_a_syntax_error():
    assert lines({"not": {"import": "logging"}}, "def broken(:\n") == []
    assert lines({"any": [{"text": "broken"}, {"call": "x"}]}, "def broken(:\n") == []
    assert lines({"text": "broken"}, "def broken(:\n") == [1]


# The result


def test_finding_has_the_values_of_the_rule():
    data = rule({"call": "*.loads"}, severity="error", suggestion="Use json.", message="No {match}() here.")
    (parsed,) = parse_rules(rule_file(data))
    assert (parsed.name, parsed.description) == ("team.rule", "No {match}() here.")
    (finding,) = RuleRegistry([parsed]).run("pickle.loads(x)\n")
    assert (finding.rule_id, finding.severity, finding.line) == ("team.rule", "error", 1)
    assert (finding.message, finding.suggestion) == ("No pickle.loads() here.", "Use json.")


def test_rule_runs_only_for_its_languages():
    registry = RuleRegistry(parse_rules(rule_file(rule({"text": "x"}, languages=["go"]))))
    assert registry.run("x", "python") == []
    assert len(registry.run("x", "go")) == 1


def test_findings_of_one_rule_are_limited():
    assert len(lines({"text": "x"}, "x\n" * 500)) == module.MAX_FINDINGS_PER_RULE


def test_rules_keep_apart_what_they_read_from_different_files():
    registry = RuleRegistry(parse_rules(rule_file(rule({"call": "a"}), rule({"call": "b"}, id="team.b"))))
    assert [f.rule_id for f in registry.run("a()")] == ["team.rule"]
    assert [f.rule_id for f in registry.run("b()")] == ["team.b"]


# Mistakes


@pytest.mark.parametrize(
    ("data", "path", "message"),
    [
        ([], "", "JSON object"),
        ({"version": 2, "rules": [rule({"text": "x"})]}, "version", "Must be 1"),
        ({"version": True, "rules": [rule({"text": "x"})]}, "version", "Must be 1"),
        ({"version": 1, "rules": []}, "rules", "at least one"),
        ({"version": 1}, "rules", "at least one"),
        (rule_file("x"), "rules[0]", "object"),
        (rule_file(rule({"text": "x"}, id="Team Rule")), "rules[0].id", "lowercase"),
        (rule_file(rule({"text": "x"}, id="python.bare-except")), "rules[0].id", "already used"),
        (rule_file(rule({"text": "x"}), rule({"text": "x"})), "rules[1].id", "already used"),
        (rule_file(rule({"text": "x"}, message="")), "rules[0].message", "isn't empty"),
        (rule_file(rule({"text": "x"}, severity="critical")), "rules[0].severity", "'warning'"),
        (rule_file(rule({"text": "x"}, severity=["error"])), "rules[0].severity", "'warning'"),
        (rule_file(rule({"text": "x"}, languages=["cobol"])), "rules[0].languages[0]", "one of"),
        (rule_file(rule({"text": "x"}, languages=[{}])), "rules[0].languages[0]", "one of"),
        (rule_file(rule({"text": "x"}, languages="python")), "rules[0].languages", "list"),
        (rule_file(rule({"text": "x"}, severty="info")), "rules[0].severty", "'severity'"),
        (rule_file({k: v for k, v in rule({}).items() if k != "match"}), "rules[0].match", "missing"),
        (rule_file(rule("eval")), "rules[0].match", "object"),
        (rule_file(rule({})), "rules[0].match", "one of"),
        (rule_file(rule({"cal": "eval"})), "rules[0].match.cal", "'call'"),
        (rule_file(rule({"call": "a", "text": "b"})), "rules[0].match", "'all' or 'any'"),
        (rule_file(rule({"call": "a", "ignore_case": True})), "rules[0].match.ignore_case", "Unknown key"),
        (rule_file(rule({"text": 5})), "rules[0].match.text", "text"),
        (rule_file(rule({"text": "**"})), "rules[0].match.text", "more than"),
        (rule_file(rule({"text": "a\nb"})), "rules[0].match.text", "single line"),
        (rule_file(rule({"text": "x" * 301})), "rules[0].match.text", "300"),
        (rule_file(rule({"text": "a*", "whole_word": True})), "rules[0].match.whole_word", "'*'"),
        (rule_file(rule({"text": "a", "whole_word": "yes"})), "rules[0].match.whole_word", "true or false"),
        (rule_file(rule({"any": []})), "rules[0].match.any", "at least one"),
        (rule_file(rule({"all": [{"text": "a"}, {"not": {"call": ""}}]})), "rules[0].match.all[1].not.call", "empty"),
        (rule_file(rule({"call": "a"}, languages=["go"])), "rules[0].match.call", "not for go"),
        (
            rule_file(rule({"call": "a", "with_argument": "b"}, languages=["python", "javascript"])),
            "rules[0].match.with_argument",
            "only in rules for python",
        ),
        (rule_file(rule({"function": {"max_lines": 1}}, languages=["javascript"])), "rules[0].match.function", "python"),
        (rule_file(rule({"function": {}})), "rules[0].match.function", "at least one"),
        (rule_file(rule({"function": {"max_lines": -1}})), "rules[0].match.function.max_lines", "whole number"),
        (rule_file(rule({"function": {"max_lines": True}})), "rules[0].match.function.max_lines", "whole number"),
        (
            rule_file(rule({"function": {"missing_docstring": False}})),
            "rules[0].match.function.missing_docstring",
            "Leave it out",
        ),
    ],
)
def test_mistakes_say_where_they_are(data, path, message):
    found = problems(data)
    assert path in found, found
    assert message in found[path]


def test_every_mistake_is_reported_at_once():
    found = problems(rule_file(rule({"cal": "x"}, severity="bad"), rule({"text": ""}, id="team.b")))
    assert {"rules[0].severity", "rules[0].match.cal", "rules[1].match.text"} <= set(found)


def test_limits():
    def nested(depth):
        return {"text": "x"} if depth == 1 else {"not": nested(depth - 1)}

    def many(count):
        return rule_file(*(rule({"text": "x"}, id=f"team.r{n}") for n in range(count)))

    parse_rules(rule_file(rule(nested(module.MAX_DEPTH))))
    assert "levels deep" in " ".join(problems(rule_file(rule(nested(module.MAX_DEPTH + 1)))).values())
    parse_rules(many(module.MAX_RULES))
    assert "at most 50 rules" in problems(many(module.MAX_RULES + 1))["rules"]
    parse_rules(rule_file(rule({"any": [{"text": "x"}] * (module.MAX_CONDITIONS - 1)})))
    found = problems(rule_file(rule({"any": [{"text": "x"}] * 100_000})))
    assert len(found) == 1 and "200 conditions" in next(iter(found.values()))


# Files and the command line


def write(path, content):
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return path


def test_load_rules_explains_broken_files(tmp_path):
    with pytest.raises(RuleFormatError, match="line 2, column 1"):
        load_rules(write(tmp_path / "broken.json", '{"version": 1,\n'))
    (tmp_path / "latin.json").write_bytes(b'{"version": "\xe9"}')
    with pytest.raises(RuleFormatError, match="UTF-8"):
        load_rules(tmp_path / "latin.json")


def test_command_checks_files(tmp_path, capsys):
    rules = write(
        tmp_path / "rules.json",
        rule_file(rule({"call": "eval"}, severity="error", suggestion="Do not."), rule({"text": "x"}, id="team.x")),
    )
    bad, fine = write(tmp_path / "bad.py", "eval(y)\nx = 1\n"), write(tmp_path / "fine.py", "x = 1\n")
    notes = write(tmp_path / "notes.md", "x")

    assert main([str(rules)]) == 0
    assert "2 valid rules" in capsys.readouterr().out

    assert main([str(rules), str(bad), str(notes)]) == 1
    output = capsys.readouterr()
    assert output.out.splitlines() == [
        f"{bad}:1: error [team.rule] Found eval. Do not.",
        f"{bad}:2: warning [team.x] Found x.",
    ]
    assert "skipped" in output.err

    assert main([str(rules), str(fine)]) == 0
    assert main([str(rules), str(tmp_path / "missing.py"), str(bad)]) == 2


def test_command_reports_bad_rules(tmp_path, capsys):
    rules = write(tmp_path / "rules.json", rule_file(rule({"cal": "x"})))
    assert main([str(rules)]) == 2
    assert "rules[0].match.cal" in capsys.readouterr().err
    assert main([str(tmp_path / "missing.json")]) == 2


# The endpoint


def client(**options):
    app = FastAPI()
    app.include_router(create_custom_rules_router(**{"max_code_length": 1000, **options}))
    return TestClient(app)


def post(body, **options):
    return client(**options).post("/api/ai/custom-rules", json=body)


def test_endpoint_returns_findings():
    body = {"code": "eval(x)\n", "language": " Python ", "rules": rule_file(rule({"call": "eval"}))}
    response = post(body)
    assert response.status_code == 200
    expected = {
        "rule_id": "team.rule",
        "severity": "warning",
        "message": "Found eval.",
        "line": 1,
        "suggestion": "",
    }
    assert response.json() == {"findings": [expected], "count": 1, "rules_checked": 1}

    both = post({**body, "include_builtin": True}).json()
    assert [item["rule_id"] for item in both["findings"]] == ["python.dangerous-eval-exec", "team.rule"]
    python_rules = [item for item in BUILTIN_RULES if item.applies_to("python")]
    assert both["rules_checked"] == len(python_rules) + 1


def test_endpoint_returns_every_mistake_with_its_place():
    response = post({"code": "x", "rules": rule_file(rule({"cal": "x"}, severity="bad"))})
    assert response.status_code == 422
    paths = [item["path"] for item in response.json()["detail"]]
    assert {"rules[0].severity", "rules[0].match.cal"} <= set(paths)


@pytest.mark.parametrize("changes", [{"code": "  "}, {"code": "x" * 1001}, {"language": "cobol"}, {"rules": []}])
def test_endpoint_rejects_bad_requests(changes):
    body = {"code": "x", "rules": rule_file(rule({"text": "x"})), **changes}
    assert post(body).status_code == 422
    assert post({**body, "code": "x" * 1000, "language": "go", "rules": rule_file(rule({"text": "x"}))}).status_code == 200


def test_endpoint_runs_the_checks_of_the_app():
    def refuse():
        raise HTTPException(status_code=401)

    body = {"code": "x", "rules": rule_file(rule({"text": "x"}))}
    assert post(body, dependencies=[Depends(refuse)]).status_code == 401


# The guide


def test_rules_in_the_guide_work():
    blocks = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", GUIDE.read_text("utf-8"), re.S)]
    rules, response = blocks
    registry = RuleRegistry(parse_rules(rules))
    found = registry.run("# Copyright\nimport requests\nrequests.get(u)\nrequests.get(u, timeout=10)\n")
    assert [(item.rule_id, item.line) for item in found] == [("team.request-timeout", 3)]
    assert [item.rule_id for item in registry.run("let a\n", "javascript")] == ["team.copyright"]

    command = re.search(r"custom-rules -H .* -d '(.*)'", GUIDE.read_text("utf-8")).group(1)
    assert post(json.loads(command)).json() == response


def test_conditions_in_the_guide_work():
    table = re.search(r"## Conditions\n(.*?)\n###", GUIDE.read_text("utf-8"), re.S).group(1)
    conditions = [json.loads(item) for item in re.findall(r"^\| `(\{.*?\})`", table, re.M)]
    assert len(conditions) == 7
    for condition in conditions:
        parse_rules(rule_file(rule(condition)))
