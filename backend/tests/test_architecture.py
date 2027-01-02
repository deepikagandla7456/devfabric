"""Tests for the architecture map and its endpoint."""

import json
import re
import time
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.architecture import Cycle, SourceFile, map_architecture
from backend.architecture_api import create_architecture_router

GUIDE = (Path(__file__).resolve().parents[2] / "docs" / "architecture-map.md").read_text("utf-8")


def build(files):
    return map_architecture([SourceFile(path, content) for path, content in files.items()])


def targets(files, source):
    return [item.target for item in build(files).dependencies if item.source == source]


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("import shop.db", ["shop/db.py"]),
        ("import shop.db as d, shop.api.users", ["shop/api/users.py", "shop/db.py"]),
        ("from shop import db, orders", ["shop/__init__.py", "shop/db.py"]),
        ("from shop.db import Session", ["shop/db.py"]),
        ("from shop import VERSION", ["shop/__init__.py"]),
        ("import shop.db.Session", ["shop/db.py"]),
        ("from .api import users", ["shop/api/users.py"]),
        ("from . import db", ["shop/db.py"]),
        ("from . import VERSION", ["shop/__init__.py"]),
        ("from .db import *", ["shop/db.py"]),
        ("def f():\n    try:\n        from shop import db\n    except ImportError:\n        pass", ["shop/db.py"]),
        ("import json", []),
        ("import db", ["shop/db.py"]),
        ("'import shop.db'", []),
        ("import shop.main", []),
    ],
)
def test_python_imports(code, expected):
    files = {"shop/__init__.py": "", "shop/db.py": "", "shop/api/users.py": "", "shop/json.py": "", "shop/main.py": code}
    assert targets(files, "shop/main.py") == expected


def test_python_modules_below_other_folders():
    files = {"api/src/shop/db.py": "", "api/src/shop/a.py": "from shop.db import x", "tests/test_a.py": "import shop.db"}
    assert targets(files, "api/src/shop/a.py") == ["api/src/shop/db.py"]
    assert targets(files, "tests/test_a.py") == ["api/src/shop/db.py"]
    # Two files fit, so none of them is taken.
    assert targets({**files, "web/shop/db.py": ""}, "tests/test_a.py") == []
    assert targets({"a/b/c.py": "from ..d import x\nfrom .e import y", "a/d.py": "", "a/b/e.py": ""}, "a/b/c.py") == [
        "a/b/e.py",
        "a/d.py",
    ]


def test_python_prefers_the_top_folder():
    files = {"utils.py": "", "tools/utils.py": "", "tools/a.py": "import utils"}
    assert targets(files, "tools/a.py") == ["utils.py"]


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ('import { a } from "./lib/a";', ["web/lib/a.ts"]),
        ('import "./lib/a.js";', ["web/lib/a.ts"]),
        ('export * from "./lib";', ["web/lib/index.js"]),
        ('const a = require("../web/lib/a")', ["web/lib/a.ts"]),
        ('const a = await import("./lib/a")', ["web/lib/a.ts"]),
        ('import a from "@/lib/a";', ["web/lib/a.ts"]),
        ('import a from "~/web/lib/a.ts";', ["web/lib/a.ts"]),
        ('import a from "react";', []),
        ('// import a from "./lib/a"', []),
        ("const text = 'from \"./lib/a\"'", []),
        ('loader.require("./lib/a")', []),
        ("import(`./lib/${name}`)", []),
    ],
)
def test_script_imports(code, expected):
    files = {"web/main.tsx": code, "web/lib/a.ts": "", "web/lib/index.js": ""}
    assert targets(files, "web/main.tsx") == expected


def test_imports_for_types_do_not_make_cycles_or_layers():
    report = build(
        {
            "a.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import b\nelse:\n    import c\n",
            "b.py": "import a",
            "c.py": "",
            "d.ts": 'import type { E } from "./e";\nexport type { F } from "./f";\nimport type from "./g";',
            "e.ts": 'import type { D } from "./d";\nimport { d } from "./d";',
            "f.ts": "",
            "g.ts": "",
        }
    )
    types = {(item.source, item.target) for item in report.dependencies if item.type_only}
    assert types == {("a.py", "b.py"), ("d.ts", "e.ts"), ("d.ts", "f.ts")}
    assert report.cycles == ()
    assert report.layers == (("c.py", "f.ts", "g.ts"), ("a.py", "d.ts"), ("b.py", "e.ts"))


@pytest.mark.parametrize("code", ['import { a } from "./b";import type { B } from "./b";', 'import type { B } from "./b";import "./b";'])
def test_import_that_also_runs_is_not_only_for_types(code):
    (dependency,) = build({"a.ts": code, "b.ts": ""}).dependencies
    assert not dependency.type_only


def test_layers_use_the_longest_way_and_cycles_share_one():
    report = build(
        {
            "main.py": "import a\nimport low\n",
            "a.py": "import b\n",
            "b.py": "import c\nimport low\n",
            "c.py": "import a\nimport b\n",
            "low.py": "import base\n",
            "base.py": "import requests, os\n",
        }
    )
    assert report.layers == (("base.py",), ("low.py",), ("a.py", "b.py", "c.py"), ("main.py",))
    assert report.cycles == (Cycle(("a.py", "b.py", "c.py"), ("a.py", "b.py", "c.py", "a.py")),)
    by_path = {item.path: item for item in report.modules}
    assert (by_path["b.py"].uses, by_path["b.py"].used_by, by_path["b.py"].layer) == (2, 2, 2)
    assert by_path["base.py"].packages == ("requests",)


def test_cycle_path_is_a_shortest_one_with_real_imports():
    files = {f"m{index}.js": f'import "./m{(index + 1) % 5}";' for index in range(5)}
    files["m2.js"] += 'import "./m0";'
    (cycle,) = build(files).cycles
    assert len(cycle.modules) == 5
    assert cycle.path == ("m0.js", "m1.js", "m2.js", "m0.js")


def test_details_of_modules_and_imports():
    report = build(
        {
            "web/a.ts": 'import b from "./b";\nimport c from "./b";\nimport "./a.css";\nimport "./gone";\n'
            'import x from "@scope/kit/x";\nimport fs from "node:fs";\nimport y from "react-dom/client";\n',
            "web/b.ts": "",
            "c.py": "from .gone import x\nfrom . import y\n",
        }
    )
    (dependency,) = report.dependencies
    assert dependency.line == 1
    module = next(item for item in report.modules if item.path == "web/a.ts")
    assert (module.folder, module.language, module.lines) == ("web", "typescript", 7)
    assert module.packages == ("@scope/kit", "react-dom")
    assert [(item.source, item.line, item.name) for item in report.unresolved] == [
        ("c.py", 1, ".gone.x"),
        ("c.py", 2, ".y"),
        ("web/a.ts", 4, "./gone"),
    ]


def test_files_that_cannot_be_read_stay_in_the_map():
    report = build({"a.py": "import b", "b.py": "def (", "c.py": "x = '\0'", "d.css": ""})
    assert [item.path for item in report.modules] == ["a.py", "b.py", "c.py"]
    assert [(item.source, item.target) for item in report.dependencies] == [("a.py", "b.py")]
    assert [item.path for item in report.skipped] == ["d.css", "b.py", "c.py"]
    assert report.skipped[1].reason == "Its imports are missing. Syntax error in line 1."
    assert build({"d.css": ""}).layers == ()


@pytest.mark.parametrize(
    "files",
    [
        {"a.js": 'import "./x";' * 5000},
        {"a/b/c.py": "from " + "." * 50000 + " import x\n"},
        {"a.py": "import " + ".".join(["a"] * 3000) + "\n"},
        {f"m{index}.py": f"import m{(index + 1) % 1500}\n" for index in range(1500)},
    ],
)
def test_hostile_input_stays_fast(files):
    start = time.perf_counter()
    build(files)
    assert time.perf_counter() - start < 10


# Endpoint


def deny():
    raise HTTPException(status_code=401)


def client(dependencies=()):
    def normalize(path):
        if path.startswith("/"):
            raise ValueError("Paths must be relative.")
        return path

    app = FastAPI()
    app.include_router(
        create_architecture_router(
            normalize_path=normalize, max_files=3, max_file_length=1000, max_total_length=1500, dependencies=dependencies
        )
    )
    return TestClient(app)


def test_example_of_the_guide():
    request, response = (json.loads(block) for block in re.findall(r"```json\n(.*?)```", GUIDE, re.DOTALL))
    answer = client().post("/api/ai/architecture", json=request)
    assert answer.status_code == 200
    assert answer.json() == response


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ([("/a.py", "")], "Paths must be relative."),
        ([("a.py", ""), ("a.py", "")], "File paths must be unique."),
        ([(f"{index}.py", "") for index in range(4)], "at most 3 files"),
        ([("a.py", "#" * 1001)], "a.py exceeds the maximum of 1000"),
        ([("a.py", "#" * 800), ("b.py", "#" * 800)], "1500 characters in total"),
    ],
)
def test_limits(files, message):
    body = {"files": [{"path": path, "content": content} for path, content in files]}
    answer = client().post("/api/ai/architecture", json=body)
    assert answer.status_code == 422
    assert message in answer.json()["detail"]


def test_empty_request_and_missing_key():
    assert client().post("/api/ai/architecture", json={"files": []}).status_code == 422
    body = {"files": [{"path": "a.py", "content": ""}]}
    assert client([Depends(deny)]).post("/api/ai/architecture", json=body).status_code == 401
