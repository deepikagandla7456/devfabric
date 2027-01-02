"""Tests for the external packages and the graph in the project analysis."""

import json
import sys
import time

import pytest
from fastapi.testclient import TestClient

from app import app
from backend import dependency_analysis
from backend.dependency_analysis import analyze_dependencies

client = TestClient(app)
needs_tomllib = pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib is new in Python 3.11")


def _report(files: dict[str, str]):
    return analyze_dependencies(files, {})


def _statuses(files: dict[str, str]) -> dict[str, str]:
    return {package.name: package.status.value for package in _report(files).packages}


def _package_json(**fields) -> str:
    return json.dumps(fields)


def test_endpoint_reports_packages_usage_and_graph():
    files = {
        "requirements.txt": "PyYAML>=6.0\nrequests==2.32.3\n",
        "main.py": "import os\nimport numpy as np\nfrom yaml import safe_load, dump as write\nfrom .util import x\n",
        "util.py": "x = 1\n",
    }
    response = client.post(
        "/api/ai/analyze-project",
        json={"files": [{"path": path, "content": content} for path, content in files.items()]},
    )
    assert response.status_code == 200
    report = response.json()["dependencies"]

    assert report["packages"] == [
        {
            "name": "numpy",
            "ecosystem": "python",
            "status": "undeclared",
            "declarations": [],
            "usages": [{"path": "main.py", "line": 2, "module": "numpy", "names": [], "declared": False}],
        },
        {
            "name": "pyyaml",
            "ecosystem": "python",
            "status": "used",
            "declarations": [{"manifest": "requirements.txt", "group": "requirements", "version": ">=6.0"}],
            "usages": [
                {"path": "main.py", "line": 3, "module": "yaml", "names": ["safe_load", "dump"], "declared": True}
            ],
        },
        {
            "name": "requests",
            "ecosystem": "python",
            "status": "unused",
            "declarations": [{"manifest": "requirements.txt", "group": "requirements", "version": "==2.32.3"}],
            "usages": [],
        },
    ]
    assert report["manifests"] == [{"path": "requirements.txt", "ecosystem": "python", "error": None}]
    assert report["unread_files"] == []
    assert [node["id"] for node in report["graph"]["nodes"]] == [
        "file:main.py", "file:util.py", "python:numpy", "python:pyyaml", "python:requests",
    ]
    assert report["graph"]["edges"] == [
        {"source": "file:main.py", "target": "file:util.py"},
        {"source": "file:main.py", "target": "python:numpy"},
        {"source": "file:main.py", "target": "python:pyyaml"},
    ]


def test_requirements_syntax():
    content = (
        "# comment\n-r base.txt\n--index-url https://example.com/simple\n-e .\n./local/package\n"
        "Flask[async]>=3.0 ; python_version > '3.8'  # web\n"
        "ruamel.yaml ~= 0.18\n"
        "attrs==24.1 \\\n    --hash=sha256:abc\n"
        "pip @ https://example.com/pip.zip\n"
        "git+https://example.com/tool.git#egg=my_tool\nhttps://example.com/other.zip\n"
    )
    report = _report({"requirements/dev.txt": content})
    assert {package.name: package.declarations[0].version for package in report.packages} == {
        "attrs": "==24.1",
        "flask": ">=3.0 ; python_version > '3.8'",
        "my-tool": "",
        "pip": "@ https://example.com/pip.zip",
        "ruamel-yaml": "~= 0.18",
    }


@needs_tomllib
def test_pyproject_tables():
    content = """
[project]
name = "demo"
dependencies = ["httpx>=0.27"]
[project.optional-dependencies]
docs = ["mkdocs"]
[dependency-groups]
test = ["pytest", {include-group = "docs"}]
[tool.poetry.dependencies]
python = "^3.11"
rich = {version = "^13", extras = ["jupyter"]}
[tool.poetry.group.lint.dependencies]
ruff = "*"
"""
    report = _report({"pyproject.toml": content})
    assert {package.name: (package.declarations[0].group, package.declarations[0].version) for package in report.packages} == {
        "httpx": ("dependencies", ">=0.27"),
        "mkdocs": ("docs", ""),
        "pytest": ("test", ""),
        "rich": ("dependencies", "^13"),
        "ruff": ("lint", "*"),
    }


@needs_tomllib
@pytest.mark.parametrize(
    "content", ["[tool.pytest.ini_options]\ntestpaths = ['tests']\n", "[project]\nname = 'x'\ndynamic = ['dependencies']\n"]
)
def test_pyproject_without_dependencies_is_no_manifest(content: str):
    report = _report({"pyproject.toml": content, "a.py": "import requests\n"})
    assert report.manifests == []
    assert report.packages[0].status.value == "unchecked"


def test_python_names_that_differ_from_the_package():
    files = {
        "requirements.txt": "opencv-python-headless\ngoogle-cloud-storage\ntree_sitter\nscikit-learn\n",
        "a.py": "import cv2\nfrom google.cloud import storage\nimport google.cloud.storage\nimport tree_sitter\nimport PIL.Image\nfrom sklearn.svm import SVC\n",
    }
    assert _statuses(files) == {
        "google": "undeclared",  # `from google.cloud import storage` names only google.cloud
        "google-cloud-storage": "used",
        "opencv-python-headless": "used",
        "pillow": "undeclared",
        "scikit-learn": "used",
        "tree-sitter": "used",
    }


def test_python_package_with_the_longest_name_wins():
    files = {"requirements.txt": "azure\nazure-storage\n", "a.py": "import azure.storage.blob\n"}
    assert _statuses(files) == {"azure": "unused", "azure-storage": "used"}


def test_usages_are_in_the_order_of_the_file():
    report = _report({"a.py": "def f():\n    import yaml\nfrom yaml import load\n"})
    assert [usage.line for usage in report.packages[0].usages] == [2, 3]
    report = _report({"a.js": "import 'a';\nimport 'a/b';\n"})
    assert [usage.line for usage in report.packages[0].usages] == [1, 2]


def test_python_module_next_to_the_file_comes_first():
    files = {"a/helper.py": "x = 1\n", "b/helper.py": "x = 1\n", "b/main.py": "import helper\n"}
    assert [(e.source, e.target) for e in _report(files).graph.edges] == [("file:b/main.py", "file:b/helper.py")]


def test_python_project_modules_are_not_packages():
    files = {
        "requirements.txt": "redis\n",
        "src/shop/cart.py": "import shop.cart\n",
        "src/shop/redis.py": "import redis\n",
        "tests/helper.py": "from .absent import y\n",
        "tools/json.py": "x = 1\n",
        "tests/test_cart.py": "import helper\nimport shop.cart\nfrom shop import cart, missing\nimport distutils, json\n",
    }
    report = _report(files)
    assert [(package.name, package.status.value) for package in report.packages] == [("redis", "used")]
    assert [(edge.source, edge.target) for edge in report.graph.edges] == [
        ("file:src/shop/redis.py", "python:redis"),
        ("file:tests/test_cart.py", "file:src/shop/cart.py"),
        ("file:tests/test_cart.py", "file:tests/helper.py"),
    ]


def test_python_modules_in_other_folders_of_a_repository():
    files = {"requirements.txt": "flask\n", "apps/api/app/db.py": "x = 1\n", "scripts/seed.py": "from app.db import x\n"}
    report = _report(files)
    assert [package.name for package in report.packages] == ["flask"]
    assert ("file:scripts/seed.py", "file:apps/api/app/db.py") in [(e.source, e.target) for e in report.graph.edges]


def test_very_long_module_name_is_quick():
    module = ".".join(["a"] * 20_000)
    start = time.perf_counter()
    assert _statuses({"main.py": f"import {module}\n"}) == {"a": "unchecked"}
    assert time.perf_counter() - start < 5


def test_javascript_import_forms():
    code = """import React, { useState as s, type FC } from 'react';
import * as d3 from "d3";
import 'side-effect/style.css';
export { a } from '@scope/one/deep';
export * from 'all';
const b = require('common');
const lazy = () => import('dynamic');
// import x from 'comment';
const text = "import y from 'text'";
other.require('method'); require(name); import(`template`);
const el = <p>Don't stop</p>;
import late from 'late';
"""
    report = _report({"package.json": _package_json(), "src/app.jsx": code})
    assert {package.name: [(u.line, u.module, u.names) for u in package.usages] for package in report.packages} == {
        "react": [(1, "react", ["default", "useState", "FC"])],
        "d3": [(2, "d3", ["*"])],
        "side-effect": [(3, "side-effect/style.css", [])],
        "@scope/one": [(4, "@scope/one/deep", ["a"])],
        "all": [(5, "all", ["*"])],
        "common": [(6, "common", [])],
        "dynamic": [(7, "dynamic", [])],
        "late": [(12, "late", ["default"])],
    }
    assert {package.status.value for package in report.packages} == {"undeclared"}


def test_typescript_syntax():
    code = "import fs = require('graceful-fs');\nconst x = <string>value;\nimport type { A } from 'types-only';\n"
    assert _statuses({"a.ts": code}) == {"graceful-fs": "unchecked", "types-only": "unchecked"}


def test_javascript_imports_that_are_not_packages():
    code = "\n".join(
        f"import '{name}';"
        for name in ("./a", "..", "/abs", "fs", "fs/promises", "node:test", "@/a", "~/a", "~a", "#a", "https://x.y/z.js",
                     "virtual:x", "demo", "components/Button")
    )
    files = {"package.json": _package_json(name="demo"), "src/a.js": code, "src/components/Button.js": "export {};\n"}
    assert _statuses(files) == {}


def test_npm_package_with_the_name_of_a_node_module():
    files = {"package.json": "\ufeff" + _package_json(dependencies={"events": "^3"}), "a.js": "import 'events'; import 'path';\n"}
    assert _statuses(files) == {"events": "used"}


def test_package_json_counts_for_its_folder():
    files = {
        "package.json": _package_json(devDependencies={"shared": "1"}),
        "web/package.json": _package_json(dependencies={"react": "^18"}),
        "web/app.js": "import 'react'; import 'shared';\n",
        "api/app.js": "import 'react';\n",
    }
    report = _report(files)
    react, shared = report.packages
    assert (shared.status.value, react.status.value) == ("used", "undeclared")
    assert [(usage.path, usage.declared) for usage in react.usages] == [("web/app.js", True), ("api/app.js", False)]


def test_npm_tools_and_types():
    files = {
        "package.json": _package_json(
            scripts={"build": "react-scripts build", "x": "node ./eslint/run.js my-jest && tsc -b"},
            devDependencies={
                name: "1"
                for name in ("react-scripts", "eslint", "jest", "typescript", "@types/react", "@types/babel__core", "@types/node", "@types/d3")
            },
        ),
        "a.js": "import 'react'; import '@babel/core'; import 'node:fs';\n",
    }
    statuses = _statuses(files)
    assert {name for name, status in statuses.items() if status == "used"} == {
        "react-scripts", "typescript", "@types/react", "@types/babel__core", "@types/node",
    }
    assert {name for name, status in statuses.items() if status == "unused"} == {"eslint", "jest", "@types/d3"}


@pytest.mark.parametrize("content", ["{", "[]", '"text"', "[" * 11_000])
def test_damaged_package_json_is_reported(content: str):
    report = _report({"package.json": content, "a.js": "import 'react';\n"})
    assert report.manifests[0].error == "The file isn't valid JSON."
    assert report.packages[0].status.value == "unchecked"


def test_package_json_with_wrong_types():
    content = '{"name": 1, "scripts": [], "dependencies": ["react"], "devDependencies": {"jest": {"a": 1}}}'
    report = _report({"package.json": content, "a.js": "let a;\n"})
    assert [(package.name, package.status.value) for package in report.packages] == [("jest", "unused")]


@needs_tomllib
def test_damaged_pyproject_is_reported():
    report = _report({"pyproject.toml": "[project\n", "a.py": "import requests\n"})
    assert report.manifests[0].error == "The file isn't valid TOML."
    assert report.packages[0].status.value == "unchecked"


def test_pyproject_on_python_3_10(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(dependency_analysis, "tomllib", None)
    report = _report({"pyproject.toml": "[project]\ndependencies = []\n", "a.py": "import requests\n"})
    assert "needs Python 3.11" in report.manifests[0].error
    assert report.packages[0].status.value == "unchecked"


def test_nothing_is_called_unused_when_imports_are_missing():
    requirements = {"requirements.txt": "requests\n"}
    assert _statuses(requirements) == {"requests": "unchecked"}
    assert _statuses({**requirements, "a.js": "let a;\n"}) == {"requests": "unchecked"}
    assert _statuses({**requirements, "a.py": "x = 1\n"}) == {"requests": "unused"}

    report = _report({**requirements, "a.py": "x = 1\n", "b.py": "def (:\n"})
    assert report.unread_files == ["b.py"]
    assert report.packages[0].status.value == "unchecked"
