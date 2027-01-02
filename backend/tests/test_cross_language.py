"""Tests for the cross-language analysis and its endpoint."""

import json
import re
import time
from dataclasses import asdict
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.cross_language import MAX_COMPARED, MAX_CONNECTIONS, SourceFile, analyze_cross_language
from backend.cross_language_api import create_cross_language_router

GUIDE = (Path(__file__).resolve().parents[2] / "docs" / "cross-language.md").read_text("utf-8")
API = 'from fastapi import FastAPI\napp = FastAPI()\n'


def analyze(files):
    return analyze_cross_language([SourceFile(path, content) for path, content in files.items()])


def connections(files):
    """Everything about a connection that most tests need: status, detail and target."""
    return [
        (item.status, item.detail, item.target and f"{item.target.path}:{item.target.line}")
        for item in analyze(files).connections
    ]


def one(files):
    (result,) = connections(files)
    return result


# Requests and routes


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ('fetch("/api/users")', ("matched", "GET /api/users", "a.py:3")),
        ('fetch("/api/users/?page=2#top")', ("matched", "GET /api/users/?page=2#top", "a.py:3")),
        ('fetch("/api/users" + query)', ("matched", "GET /api/users…", "a.py:3")),
        ("fetch(`/api/users/${user.id}`)", ("matched", "GET /api/users/…", "a.py:5")),
        ('fetch("/api/users/" + id)', ("matched", "GET /api/users/…", "a.py:5")),
        ('fetch("/api/users/me")', ("matched", "GET /api/users/me", "a.py:7")),
        ('window.fetch("http://localhost:8000/api/users")', ("matched", "GET http://localhost:8000/api/users", "a.py:3")),
        ('fetch("/api/users", { method: "post" })', ("wrong_method", "POST /api/users", "a.py:3")),
        ('fetch("/api/users", { "method": "DELETE" })', ("wrong_method", "DELETE /api/users", "a.py:3")),
        ('fetch("/api/users", { headers: {} })', ("matched", "GET /api/users", "a.py:3")),
        ('fetch("/api/users", { method: verb })', ("unknown", "? /api/users", "a.py:3")),
        ('fetch("/api/users", { ...options })', ("unknown", "? /api/users", "a.py:3")),
        ('fetch("/api/users", options)', ("unknown", "? /api/users", "a.py:3")),
        ('fetch("/api/user")', ("not_found", "GET /api/user", None)),
        ('fetch("/graphql")', ("unknown", "GET /graphql", None)),
        ("fetch(address)", ("unknown", "GET …", None)),
        ("fetch(`${base}/api/users`)", ("matched", "GET …/api/users", "a.py:3")),
        ("fetch(`${base}/users`)", ("unknown", "GET …/users", "a.py:3")),
        ("fetch(`${base}/nothing`)", ("unknown", "GET …/nothing", None)),
        ('axios.get<User[]>("/api/users")', ("matched", "GET /api/users", "a.py:3")),
        ('axios({ url: "/api/users", method: "put" })', ("wrong_method", "PUT /api/users", "a.py:3")),
        ('axios.head("/api/users")', ("matched", "HEAD /api/users", "a.py:3")),
        ('new EventSource("/files/a/b.txt")', ("matched", "GET /files/a/b.txt", "a.py:9")),
        ('new WebSocket("ws://127.0.0.1:8000/ws")', ("matched", "WEBSOCKET ws://127.0.0.1:8000/ws", "a.py:11")),
    ],
)
def test_requests_are_matched_with_routes(call, expected):
    api = API + (
        '@app.get("/api/users")\ndef a(): ...\n'
        '@app.get("/api/users/{user_id}")\ndef b(): ...\n'
        '@app.get("/api/users/me")\ndef c(): ...\n'
        '@app.get("/files/{name:path}")\ndef d(): ...\n'
        '@app.websocket("/ws")\ndef e(): ...\n'
    )
    assert one({"a.py": api, "b.ts": f"{call};\n"}) == expected


@pytest.mark.parametrize(
    "code",
    [
        'fetch("https://example.com/api/users")',
        'fetch("https://localhost.example.com/api/users")',
        'fetch("data:text/plain,a")',
        'cache.fetch("/api/users")',
        'function fetch(a = "/api/x") {}',
        '// fetch("/api/x")',
        "const text = 'fetch(\"/api/x\")'",
        'store.get("/api/x")',
    ],
)
def test_other_code_is_not_a_request(code):
    assert connections({"a.py": API + '@app.get("/api/users")\ndef a(): ...\n', "b.js": code}) == []


def test_wrong_method_names_the_allowed_ones():
    api = API + '@app.get("/a")\ndef a(): ...\n@app.post("/a")\ndef b(): ...\n'
    (found,) = analyze({"a.py": api, "b.js": 'fetch("/a", { method: "DELETE" })'}).connections
    assert found.message == "This path only accepts GET, POST."
    assert connections({"a.py": api, "b.js": 'fetch("/a", { method: "POST" })'})[0][2] == "a.py:5"


def test_unknown_value_goes_to_the_route_with_a_parameter():
    api = API + '@app.get("/users/me")\ndef a(): ...\n@app.get("/users/{user_id}")\ndef b(): ...\n'
    assert one({"a.py": api, "b.js": "fetch(`/users/${id}`)"})[2] == "a.py:5"
    assert one({"a.py": api, "b.js": 'fetch("/users/me")'})[2] == "a.py:3"


def test_routers_that_include_each_other_end():
    api = (
        "from fastapi import APIRouter\na = APIRouter()\nb = APIRouter()\n"
        'a.include_router(b, prefix="/b")\nb.include_router(a, prefix="/a")\n@a.get("/users")\ndef c(): ...\n'
    )
    assert one({"a.py": api, "b.js": 'fetch("/b/a/users")'}) == ("unknown", "GET /b/a/users", "a.py:6")


def test_prefixes_of_routers_are_followed_through_imports():
    files = {
        "shop/main.py": "from fastapi import FastAPI\nfrom shop.routers import api\nfrom .status import make\n"
        'app = FastAPI()\napp.include_router(api.router, prefix="/v1")\napp.include_router(make(), prefix="/s")\n',
        "shop/routers/__init__.py": "",
        "shop/routers/api.py": "from fastapi import APIRouter\nfrom .orders import router as orders\n"
        'router = APIRouter(prefix="/api")\nrouter.include_router(orders)\n',
        "shop/routers/orders.py": 'from fastapi import APIRouter\nrouter = APIRouter(prefix="/orders")\n'
        '@router.get("")\ndef a(): ...\n',
        "shop/status.py": 'from fastapi import APIRouter\ndef make():\n    router = APIRouter()\n'
        '    @router.get("/up")\n    def a(): ...\n    return router\n',
        "web/a.js": 'fetch("/v1/api/orders"); fetch("/s/up"); fetch("/v1/orders");',
    }
    assert sorted(connections(files)) == [
        ("matched", "GET /s/up", "shop/status.py:4"),
        ("matched", "GET /v1/api/orders", "shop/routers/orders.py:3"),
        ("not_found", "GET /v1/orders", None),
    ]


def test_router_that_is_never_included_is_only_a_likely_target():
    files = {
        "a.py": 'from fastapi import APIRouter\nrouter = APIRouter()\n@router.get("/users")\ndef a(): ...\n',
        "b.js": 'fetch("/api/users")',
    }
    (found,) = analyze(files).connections
    assert (found.status, found.target.line) == ("unknown", 3)
    assert found.message == "Only the end of the path fits, because the start of the route isn't known."


def test_flask_routes():
    api = (
        "from flask import Flask, Blueprint\napp = Flask(__name__)\n"
        'shop = Blueprint("shop", __name__, url_prefix="/old")\n'
        '@shop.route("/items/<int:item>", methods=["PUT"])\ndef a(item): ...\n'
        '@app.route("/")\ndef b(): ...\n'
        'app.register_blueprint(shop, url_prefix="/shop")\n'
        'app.add_url_rule("/c", view_func=b, methods=["POST"])\n'
    )
    code = 'axios.put(`/shop/items/${id}`); fetch("/"); axios.post("/c"); axios.put("/old/items/1"); axios.post("/");'
    assert sorted(connections({"a.py": api, "b.js": code})) == [
        ("matched", "GET /", "a.py:6"),
        ("matched", "POST /c", "a.py:9"),
        ("matched", "PUT /shop/items/…", "a.py:4"),
        ("unknown", "PUT /old/items/1", None),
        ("wrong_method", "POST /", "a.py:6"),
    ]


@pytest.mark.parametrize(
    ("client", "load"),
    [
        ("export default api", 'import client from "./client"'),
        ("export { api }", 'import { api as client } from "./client.js"'),
        ("module.exports = api", 'const client = require("./client")'),
    ],
)
def test_client_from_another_file_adds_its_address(client, load):
    files = {
        "a.py": API + '@app.get("/api/users")\ndef a(): ...\n',
        "web/client.js": f'const api = axios.create({{ baseURL: "/api" }});\n{client};\n',
        "web/b.js": f'{load};\nclient.get("/users"); other.get("/users");\n',
    }
    assert one(files) == ("matched", "GET /api/users", "a.py:3")


def test_python_calls_express_and_next_routes():
    files = {
        "a.py": 'import requests, httpx\nBASE = "http://localhost:3000"\n'
        'requests.get(f"{BASE}/api/users/{1}")\nrequests.request("PATCH", BASE + "/api/users")\n'
        'with httpx.Client(base_url=BASE) as client:\n    client.post("/api/login")\n    client.get("/hooks/a/b")\n',
        "server/app.ts": 'import express from "express";\nimport users from "./users";\n'
        'const app = express();\napp.use("/api/users", users);\n',
        "server/users.ts": 'const router = Router();\nrouter.get("/:id", show);\nrouter.route("/").post(add);\n'
        "export default router;\n",
        "pages/api/login.ts": "export default function handler() {}\n",
        "src/app/api/hooks/[...rest]/route.ts": "export function GET() {}\n",
    }
    assert sorted(connections(files)) == [
        ("matched", "GET http://localhost:3000/api/users/…", "server/users.ts:2"),
        ("matched", "PATCH http://localhost:3000/api/users", "server/users.ts:3"),
        ("matched", "POST http://localhost:3000/api/login", "pages/api/login.ts:1"),
        ("unknown", "GET http://localhost:3000/hooks/a/b", None),
    ]
    files["a.py"] = files["a.py"].replace('"/hooks/a/b"', '"/api/hooks/a/b"')
    assert ("matched", "GET http://localhost:3000/api/hooks/a/b", "src/app/api/hooks/[...rest]/route.ts:1") in (
        connections(files)
    )


def test_route_in_the_same_language_is_not_a_connection_or_a_problem():
    files = {
        "a.py": API + '@app.get("/api/a")\ndef a(): ...\n',
        "server.js": 'const app = express(); app.get("/api/b", show);',
        "b.js": 'fetch("/api/b");',
    }
    assert connections(files) == []


# Programs


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ('subprocess.run(["node", "web/build.js", "--fast"])', ("matched", "node web/build.js --fast", "web/build.js:None")),
        ('subprocess.run("node web/build.js", shell=True)', ("matched", "node web/build.js", "web/build.js:None")),
        ('subprocess.Popen(args=["node", "build.js"], cwd="web")', ("matched", "node build.js", "web/build.js:None")),
        ('subprocess.run(["node", "build.js"], cwd=folder)', ("unknown", "node build.js", "web/build.js:None")),
        ('os.system("node web/gone.js")', ("not_found", "node web/gone.js", None)),
        ('os.system(f"node {name}.js")', ("unknown", "node ….js", None)),
        (
            'subprocess.run(["node", Path(__file__).parent.parent / "web" / "build.js"])',
            ("matched", "node ./../web/build.js", "web/build.js:None"),
        ),
        (
            'subprocess.run([NODE, os.path.join(os.path.dirname(__file__), "..", "web/build.js")])',
            ("matched", "… ./../web/build.js", "web/build.js:None"),
        ),
    ],
)
def test_python_starts_javascript(code, expected):
    assert one({"tools/a.py": f"import os, subprocess\n{code}\n", "web/build.js": ""}) == expected


@pytest.mark.parametrize(
    "code",
    [
        'subprocess.run(["python", "b.py"])',
        'subprocess.run(["node", "--version"])',
        'subprocess.run(["node", "node_modules/x/start.js"])',
        'runner.run(["node", "web/build.js"])',
    ],
)
def test_other_commands_are_left_out(code):
    assert connections({"a.py": f"import subprocess\n{code}\n", "web/build.js": ""}) == []


@pytest.mark.parametrize(
    "code",
    [
        'spawn("python", ["jobs/clean.py", "--all"])',
        'spawn("python", ["-m", "jobs.clean"])',
        'cp.execSync("python3 jobs/clean.py > out.txt")',
        'execFile("python", [path.join(__dirname, "../jobs/clean.py")], done)',
        'spawn("python", ["clean.py"], { cwd: "jobs" })',
    ],
)
def test_javascript_starts_python(code):
    (found,) = analyze({"web/a.js": code, "jobs/clean.py": ""}).connections
    assert (found.kind, found.status, found.target.path) == ("process", "matched", "jobs/clean.py")


def test_folders_far_above_the_file_and_changed_names():
    files = {
        "a/b/c/d.py": "import subprocess\nfrom pathlib import Path\n"
        'ROOT = Path(__file__).resolve().parent.parent.parent.parent\nsubprocess.run(["node", ROOT / "web/build.js"])\n',
        "web/build.js": "",
    }
    assert one(files) == ("matched", "node ./../../../web/build.js", "web/build.js:None")
    # The name has two values, so neither of them is taken.
    code = 'import subprocess\nNAME = "web/build.js"\nif fast:\n    NAME = "web/fast.js"\nsubprocess.run(["node", NAME, "x.js"])\n'
    assert one({"a.py": code, "web/build.js": ""}) == ("not_found", "node … x.js", None)


# Imports, files and settings


def test_imports_between_javascript_and_typescript():
    files = {
        "a.js": 'import { x } from "./lib/x";\nimport "./lib/y.js";\nimport z from "./z";\nimport React from "react";\n',
        "lib/x.ts": "",
        "lib/y.ts": 'const a = require("../a");\n',
        "z.js": "",
    }
    found = analyze(files).connections
    assert [(item.detail, item.target.path, bool(item.message)) for item in found] == [
        ("./lib/x", "lib/x.ts", False),
        ("./lib/y.js", "lib/y.ts", True),
        ("../a", "a.js", False),
    ]


def test_shared_files_and_settings():
    files = {
        "api/a.py": 'import os\nfrom pathlib import Path\nos.environ["TOKEN"]\nos.getenv("PATH")\nos.getenv("ONLY_HERE")\n'
        'Path(__file__).parents\nopen("shared/limits.json")\nopen("gone.json")\n',
        "web/b.ts": 'process.env.TOKEN; process.env["PATH"];\nimport limits from "../shared/limits.json";\n'
        'readFileSync("gone.json");\n',
        "web/c.js": 'import.meta.env.TOKEN;\npath.join(__dirname, "..", "shared", "limits.json");\n',
        "shared/limits.json": "{}",
    }
    report = analyze(files)
    assert [(item.kind, item.name, [(use.path, use.line) for use in item.uses]) for item in report.shared] == [
        ("environment", "TOKEN", [("api/a.py", 3), ("web/b.ts", 1), ("web/c.js", 1)]),
        ("file", "shared/limits.json", [("api/a.py", 7), ("web/b.ts", 2), ("web/c.js", 2)]),
    ]
    assert report.skipped == ()
    assert analyze({"a.py": "import os\nos.environ['A']", "b.py": "import os\nos.environ['A']"}).shared == ()


# Robustness


def test_files_that_cannot_be_read_are_listed():
    report = analyze({"a.py": "def (", "b.py": "x = '\0'", "c.css": "a {}", "d.js": "fetch('/a', {", "e.json": "{"})
    assert [(item.path, item.reason) for item in report.skipped] == [
        ("a.py", "Syntax error in line 1."),
        ("b.py", report.skipped[1].reason),
        ("c.css", "The language isn't supported."),
    ]
    assert report.languages == {"javascript": 1}


def test_names_that_need_themselves_are_unknown():
    assert one({"a.js": "const a = b + a; const b = a; fetch(a);"}) == ("unknown", "GET …", None)
    files = {"a.py": "from .b import r\n@r.get('/x')\ndef a(): ...\n", "b.py": "from .a import r\n", "c.js": "fetch('/x')"}
    assert one(files)[0] == "unknown"


def test_long_lists_are_cut_but_counted():
    lines = "".join(f'import "./x{index}";\n' for index in range(MAX_CONNECTIONS + 5))
    files = {"a.js": lines, **{f"x{index}.ts": "" for index in range(MAX_CONNECTIONS + 5)}}
    report = analyze(files)
    assert (len(report.connections), report.total_connections) == (MAX_CONNECTIONS, MAX_CONNECTIONS + 5)
    assert report.complete
    assert not analyze({"a.js": "fetch('/a');" * (MAX_COMPARED + 1)}).complete


@pytest.mark.parametrize(
    "files",
    [
        {"a.js": "".join(f"const a{i}=a{i - 1}+a{i - 1}+a{i - 1};" for i in range(1, 2000)) + "fetch(a1999)"},
        {"a.py": 'a0 = "x"\n' + "".join(f"a{i}=a{i - 1}+a{i - 1}\n" for i in range(1, 2000)) + "open(a1999)"},
        {"a.py": API + '@app.get("/' + "{a}-" * 9000 + '")\ndef a(): ...\n', "b.js": 'fetch("/' + "-" * 40000 + 'x")'},
    ],
)
def test_hostile_input_stays_fast(files):
    start = time.perf_counter()
    analyze(files)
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
        create_cross_language_router(
            normalize_path=normalize, max_files=3, max_file_length=1000, max_total_length=1500, dependencies=dependencies
        )
    )
    return TestClient(app)


def test_example_of_the_guide():
    request, response = (json.loads(block) for block in re.findall(r"```json\n(.*?)```", GUIDE, re.DOTALL))
    answer = client().post("/api/ai/cross-language", json=request)
    assert answer.status_code == 200
    assert answer.json() == response
    sources = [SourceFile(**file) for file in request["files"]]
    assert json.loads(json.dumps(asdict(analyze_cross_language(sources)))) == response
    assert f"at most {MAX_CONNECTIONS} connections" in GUIDE
    assert f"At most {MAX_COMPARED} requests and {MAX_COMPARED} routes" in GUIDE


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
    answer = client().post("/api/ai/cross-language", json=body)
    assert answer.status_code == 422
    assert message in answer.json()["detail"]


def test_empty_request_and_missing_key():
    assert client().post("/api/ai/cross-language", json={"files": []}).status_code == 422
    body = {"files": [{"path": "a.py", "content": ""}]}
    assert client([Depends(deny)]).post("/api/ai/cross-language", json=body).status_code == 401
