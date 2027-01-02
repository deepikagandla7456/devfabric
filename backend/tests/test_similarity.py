"""Tests for the comparison of repositories."""

import json
import re
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend import similarity
from backend.similarity import SourceFile, compare_repositories, read_tokens
from backend.similarity_api import create_similarity_router

GUIDE = (Path(__file__).resolve().parents[2] / "docs" / "code-similarity.md").read_text("utf-8")

PYTHON = '''\
def moving_average(values, size):
    """Return the average of every window."""
    if size <= 0:
        raise ValueError("size must be positive")
    result = []
    total = 0
    for index, value in enumerate(values):
        total += value
        if index >= size:
            total -= values[index - size]
        if index >= size - 1:
            result.append(total / size)
    return result
'''
RENAMED = '''\
import math
from typing import (
    List,
)

# Own work
def smooth(numbers, width):
    "Smooth a list."
    if width <= 0:
        raise ValueError('bad width')
    output = []  # collected
    acc = 0

    for i, number in enumerate(
        numbers
    ):
        acc += number
        if i >= width:
            acc -= numbers[i - width]
        if i >= width - 1:
            output.append(acc / width)
    return output
'''
SCRIPT = """\
export function movingAverage(values, size) {
  if (size <= 0) throw new Error("size must be positive");
  const result = [];
  let total = 0;
  values.forEach((value, index) => {
    total += value;
    if (index >= size) total -= values[index - size];
    if (index >= size - 1) result.push(total / size);
  });
  return result;
}
"""
JAVA = """\
package shop;
import java.util.List;
/* Averages */
class Average {
    static double[] moving(double[] values, int size) {
        double[] result = new double[values.length];
        double total = 0;
        for (int index = 0; index < values.length; index++) {
            total += values[index];
            if (index >= size) { total -= values[index - size]; }
            result[index] = total / size;
        }
        return result;
    }
}
"""
CHECK = '''\
def check(order, stock):
    missing = {name: count - stock.get(name, 0) for name, count in order.items() if count > stock.get(name, 0)}
    assert isinstance(order, dict), "not an order"
    with open("log.txt", "a") as log:
        log.write(str(sorted(missing)))
    return not missing and len(order) > 0
'''
OTHER = '''\
class Queue:
    def __init__(self):
        self.items = []

    def push(self, item):
        self.items.append(item)

    def pop(self):
        try:
            return self.items.pop(0)
        except IndexError:
            return None

    def __len__(self):
        return len(self.items)

    def drain(self, limit=10):
        while self.items and limit > 0:
            yield self.pop()
            limit -= 1
'''


def compare(left, right, path="a.py", other_path="b.py", **options):
    return compare_repositories([SourceFile("left", path, left), SourceFile("right", other_path, right)], **options)


def only_match(report):
    assert len(report.matches) == report.total_matches == 1, report
    return report.matches[0]


def lines(place):
    return place.start_line, place.end_line


def test_identical_code_is_exact():
    report = compare(PYTHON, OTHER + "\n\n" + PYTHON)
    match = only_match(report)
    assert (match.kind, match.similarity) == ("exact", 1.0)
    assert (match.left.repository, match.left.path, *lines(match.left)) == ("left", "a.py", 1, 13)
    assert (match.right.repository, match.right.path, *lines(match.right)) == ("right", "b.py", 23, 35)
    (pair,) = report.repositories
    assert (pair.left, pair.right, pair.left_share, pair.matches) == ("left", "right", 1.0, 1)
    assert 0.3 < pair.right_share < 0.7


def test_renaming_comments_spacing_and_imports_do_not_hide_a_copy():
    match = only_match(compare(PYTHON, RENAMED))
    assert (match.kind, match.similarity) == ("renamed", 1.0)
    assert (lines(match.left), lines(match.right)) == ((1, 13), (7, 22))


def test_small_changes_make_an_edited_copy():
    changed = PYTHON.replace("    total = 0\n", "    total = 0\n    print(size)\n")
    match = only_match(compare(PYTHON, changed))
    assert match.kind == "edited"
    assert 0.9 < match.similarity < 1
    assert (lines(match.left), lines(match.right)) == ((1, 13), (1, 14))
    # One more token is enough to lose the 1.0.
    long = PYTHON * 20
    assert only_match(compare(long, long.replace("total = 0", "total = -0", 1))).similarity == 0.99


def test_a_big_change_splits_a_match():
    extra = "".join(f"    log({number}, size)\n" for number in range(5))
    report = compare(PYTHON * 2, PYTHON + extra + PYTHON)
    assert [(item.kind, lines(item.left), lines(item.right)) for item in report.matches] == [
        ("exact", (1, 13), (1, 13)),
        ("exact", (14, 26), (19, 31)),
    ]
    report = compare(PYTHON + extra + PYTHON, PYTHON * 2)
    assert [lines(item.left) for item in report.matches] == [(1, 13), (19, 31)]


@pytest.mark.parametrize("extra_first", [True, False])
def test_code_is_not_counted_for_two_matches(extra_first):
    """``OTHER`` belongs to the longer match only, whether that one comes first or last."""
    extra = "done = {}\n" * 8
    first, last = (extra + PYTHON, CHECK) if extra_first else (PYTHON, CHECK + extra)
    right = first + OTHER + "print(1, 2)\n" + OTHER + last
    report = compare(first + OTHER + last, right)
    size = sum(len(read_tokens(code, "python")) for code in (first, OTHER, last))
    assert len(report.matches) == 2
    assert sum(item.tokens for item in report.matches) == size
    assert {item.kind for item in report.matches} == {"exact"}


def test_match_includes_repeated_code_before_it():
    code = "count = count + step\n" * 60 + PYTHON
    match = only_match(compare(code, "print(1)\n" + code))
    assert (lines(match.left), lines(match.right)) == ((1, 73), (2, 74))


def test_match_ends_with_the_last_line_of_a_string():
    code = PYTHON + 'TEXT = """one\ntwo"""\n'
    assert lines(only_match(compare(code, code)).left) == (1, 15)


def test_very_repetitive_code_does_not_take_long():
    assert compare("count = count + step\n" * 5000, "a = b + c\n" * 5000).matches == ()


@pytest.mark.parametrize(("code", "path", "other"), [(SCRIPT, "a.js", "b.ts"), (JAVA, "A.java", "B.java")])
def test_other_languages(code, path, other):
    renamed = re.sub(r"\b(values|size|total|index)\b", r"my_\1", code).replace("    ", "\t")
    match = only_match(compare(code, renamed, path, other))
    assert (match.kind, match.similarity) == ("renamed", 1.0)
    first = 1 if code is SCRIPT else 4
    assert lines(match.left) == lines(match.right) == (first, code.count("\n"))


def test_semicolons_and_quotes_do_not_matter_in_scripts():
    assert only_match(compare(SCRIPT, SCRIPT.replace(";", "").replace('"', "'"), "a.js", "b.js")).kind == "exact"


def test_different_code_has_no_match():
    report = compare(PYTHON, OTHER)
    assert report.matches == ()
    assert (report.repositories[0].left_share, report.repositories[0].right_share) == (0, 0)


def test_languages_are_not_mixed():
    assert compare(JAVA, JAVA, "a.java", "a.go").matches == ()


def test_short_matches_are_left_out():
    size = len(read_tokens(PYTHON, "python"))
    assert compare(PYTHON, PYTHON, min_tokens=size).total_matches == 1
    assert compare(PYTHON, PYTHON, min_tokens=size + 1).total_matches == 0


@pytest.mark.parametrize(
    "code",
    [
        "SETTINGS = {" + ", ".join(f'"key{n}": {n}' for n in range(40)) + "}\n",
        "ROWS = [" + "1, 2, " * 200 + "]\n",
        "\n".join(f"from package{n} import name{n}, other{n}" for n in range(40)),
        "\n".join(f"# The same comment {n}" for n in range(100)),
    ],
)
def test_data_imports_and_comments_are_no_match(code):
    assert compare(code, code).matches == ()


def test_names_must_be_replaced_in_the_same_way():
    template = "def f(a, b):\n" + "".join(f"    if {{}} > {{}} and not {{}}:\n        {{}} = [{{}}, {n}]\n" for n in range(12))
    first = template.format(*(f"n{number % 5}" for number in range(60)))
    other = template.format(*(f"n{number * 7 % 11}" for number in range(60)))
    assert compare(first, first).total_matches == 1
    assert compare(first, other).total_matches == 0


def test_repeated_code_is_counted_once():
    report = compare(PYTHON, PYTHON * 3)
    assert report.total_matches == 1
    (pair,) = report.repositories
    assert (pair.left_share, pair.right_share) == (1.0, 0.33)


def test_three_repositories_and_files_of_the_same_repository():
    sources = [
        SourceFile("one", "a.py", PYTHON),
        SourceFile("two", "a.py", OTHER),
        SourceFile("three", "a.py", RENAMED),
        SourceFile("one", "copy.py", PYTHON),
    ]
    report = compare_repositories(sources)
    assert [(item.left, item.right, item.matches) for item in report.repositories] == [
        ("one", "two", 0),
        ("one", "three", 2),
        ("two", "three", 0),
    ]
    assert {(item.left.path, item.right.repository) for item in report.matches} == {("a.py", "three"), ("copy.py", "three")}


def test_files_that_cannot_be_compared_are_listed():
    sources = [
        SourceFile("one", "a.py", "x = (1\n"),
        SourceFile("one", "notes.md", "x"),
        SourceFile("two", "py", "x"),
        SourceFile("two", "empty.py", ""),
    ]
    report = compare_repositories(sources)
    assert [(item.repository, item.path) for item in report.skipped] == [("one", "a.py"), ("one", "notes.md"), ("two", "py")]
    assert "can't be read" in report.skipped[0].reason
    assert report.repositories[0].left_share == 0


def test_number_of_matches_is_limited(monkeypatch):
    monkeypatch.setattr(similarity, "MAX_MATCHES", 1)
    sources = [SourceFile("one", "a.py", PYTHON), SourceFile("two", "a.py", PYTHON), SourceFile("two", "b.py", PYTHON + OTHER)]
    report = compare_repositories([*sources, SourceFile("one", "b.py", OTHER)])
    assert (len(report.matches), report.total_matches) == (1, 3)


def test_python_tokens():
    code = 'import a\nfrom b import (\n  c)\nx = f"{y}{f\'{z}\'}" + "a"  # text\nif x: y = """1\n2"""\n'
    tokens = [(token.shape, token.text, token.line, token.end_line) for token in read_tokens(code, "python")]
    assert tokens == [
        ("<name>", "x", 4, 4),
        ("=", "=", 4, 4),
        ("<string>", "f\"{y}{f'{z}'}\"", 4, 4),
        ("+", "+", 4, 4),
        ("<string>", '"a"', 4, 4),
        ("if", "if", 5, 5),
        ("<name>", "x", 5, 5),
        (":", ":", 5, 5),
        ("<name>", "y", 5, 5),
        ("=", "=", 5, 5),
        ("<string>", '"""1\n2"""', 5, 6),
    ]


def test_script_and_other_tokens():
    code = "import a, { b } from 'c';\nconst d = import('e'); // f\n"
    assert [token.text for token in read_tokens(code, "javascript")] == ["const", "d", "=", "import", "(", "e", ")"]
    code = "#include <a>\nusing b;\nint c = 'd'; /* e\n*/ f += \"g\\\"h\" + 1.5;\n"
    assert [(token.text, token.line) for token in read_tokens(code, "cpp")] == [
        ("int", 3), ("c", 3), ("=", 3), ("'d'", 3), (";", 3),
        ("f", 4), ("+=", 4), ('"g\\"h"', 4), ("+", 4), ("1.5", 4), (";", 4),
    ]


# The endpoint


def normalize(path):
    if ".." in path:
        raise ValueError("Bad path.")
    return path.replace("\\", "/")


def post(body, **options):
    limits = {"max_files": 4, "max_file_length": 2000, "max_total_length": 3000}
    app = FastAPI()
    app.include_router(create_similarity_router(normalize_path=normalize, **{**limits, **options}))
    return TestClient(app).post("/api/ai/similarity", json=body)


def repository(name, *files, **details):
    return {"name": name, "files": [{"path": path, "content": content} for path, content in files], **details}


def test_endpoint_repeats_where_the_code_is_from():
    body = {
        "repositories": [
            repository("shop", ("src\\a.py", PYTHON), ("b.txt", "x")),
            repository(" stats ", ("a.py", RENAMED), url="https://example.com/stats", license="MIT"),
        ]
    }
    response = post(body)
    assert response.status_code == 200
    result = response.json()
    (match,) = result["matches"]
    assert match["left"] == {
        "repository": "shop", "url": None, "license": None, "path": "src/a.py", "start_line": 1, "end_line": 13,
    }
    assert (match["right"]["repository"], match["right"]["url"], match["right"]["license"]) == (
        "stats", "https://example.com/stats", "MIT",
    )
    assert result["total_matches"] == 1
    assert [item["path"] for item in result["skipped_files"]] == ["b.txt"]
    assert post({**body, "min_tokens": 1000}).json()["matches"] == []


@pytest.mark.parametrize(
    "repositories",
    [
        [repository("a", ("a.py", "x"))],
        [repository("a", ("a.py", "x")), repository("a ", ("a.py", "x"))],
        [repository("a", ("a.py", "x")), repository(" ", ("a.py", "x"))],
        [repository("a", ("a.py", "x")), repository("b")],
        [repository("a", ("a/b.py", "x"), ("a\\b.py", "x")), repository("b", ("a.py", "x"))],
        [repository("a", ("../a.py", "x")), repository("b", ("a.py", "x"))],
        [repository("a", ("a.py", "x" * 2001)), repository("b", ("a.py", "x"))],
        [repository("a", ("a.py", "x" * 1600)), repository("b", ("a.py", "x" * 1600))],
        [repository("a", *((f"{n}.py", "x") for n in range(4))), repository("b", ("a.py", "x"))],
    ],
)
def test_endpoint_rejects_bad_requests(repositories):
    assert post({"repositories": repositories}).status_code == 422


@pytest.mark.parametrize("min_tokens", [29, 1001])
def test_endpoint_limits_the_length_of_a_match(min_tokens):
    repositories = [repository("a", ("a.py", "x")), repository("b", ("a.py", "x"))]
    assert post({"repositories": repositories}).status_code == 200
    assert post({"repositories": repositories, "min_tokens": min_tokens}).status_code == 422


def test_endpoint_runs_the_checks_of_the_app():
    def refuse():
        raise HTTPException(status_code=401)

    body = {"repositories": [repository("a", ("a.py", "x")), repository("b", ("a.py", "x"))]}
    assert post(body, dependencies=[Depends(refuse)]).status_code == 401


def test_example_in_the_guide_works():
    request, result = (json.loads(block) for block in re.findall(r"```json\n(.*?)```", GUIDE, re.S))
    assert post(request).json() == result
