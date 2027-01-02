"""Find the places where the languages of a project meet.

The files are parsed, not run. Python files are read with ``ast`` and
JavaScript and TypeScript files with the tokenizer of :mod:`backend.js_parser`.
Five kinds of connections are found:

* HTTP calls and the routes that answer them
* programs and scripts that other code starts
* imports between JavaScript and TypeScript
* data files that several languages use
* environment variables that several languages use

Values that are only known when the program runs are never guessed. The report
marks such a connection as ``unknown``.
"""

from __future__ import annotations

import ast
import posixpath
import re
import shlex
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterator, Literal, Optional, Sequence, Union

from backend.js_parser import Token, tokenize

ConnectionKind = Literal["http", "process", "import"]
Status = Literal["matched", "wrong_method", "not_found", "unknown"]

LANGUAGES_BY_EXTENSION = {
    "py": "python", "pyi": "python",
    "js": "javascript", "jsx": "javascript", "mjs": "javascript", "cjs": "javascript",
    "ts": "typescript", "tsx": "typescript", "mts": "typescript", "cts": "typescript",
}
# Scripts that are recognised when they are started, even though they aren't parsed.
_STARTED_LANGUAGES = {
    **LANGUAGES_BY_EXTENSION, "sh": "shell", "rb": "ruby", "php": "php", "go": "go", "rs": "rust", "java": "java",
}
_DATA_FILE = re.compile(r"[^\s\x00-\x1f]+\.(?:json|ya?ml|toml|csv|tsv|xml|ini|sql|db|sqlite3?)", re.IGNORECASE)
# The operating system or a runtime sets these, so they don't connect two programs.
_COMMON_VARIABLES = frozenset(
    {"PATH", "HOME", "USER", "USERNAME", "USERPROFILE", "TEMP", "TMP", "TMPDIR", "PWD", "SHELL", "LANG", "TZ", "CI"}
)

MAX_CONNECTIONS = 500
# More calls or routes than this are not compared. Real requests stay far below it.
MAX_COMPARED = 500
_MAX_DEPTH = 15
# Addresses, paths and commands are much shorter. Longer texts aren't joined any further.
_MAX_TEXT = 2000

# A part of a text that is only known when the program runs.
_ANY = "\0"
# The folder of the file that the text is in.
_HERE = "\1"

_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")


@dataclass(frozen=True)
class SourceFile:
    path: str
    content: str


@dataclass(frozen=True)
class Place:
    path: str
    line: Optional[int]
    language: str


@dataclass(frozen=True)
class Connection:
    kind: ConnectionKind
    status: Status
    detail: str
    source: Place
    target: Optional[Place] = None
    message: Optional[str] = None


@dataclass(frozen=True)
class SharedName:
    """A data file or an environment variable that several languages use."""

    kind: Literal["file", "environment"]
    name: str
    uses: tuple[Place, ...]


@dataclass(frozen=True)
class SkippedFile:
    path: str
    reason: str


@dataclass(frozen=True)
class CrossLanguageReport:
    languages: dict[str, int]
    connections: tuple[Connection, ...]
    total_connections: int
    shared: tuple[SharedName, ...]
    skipped: tuple[SkippedFile, ...]
    # False if the request had too many calls or routes to compare all of them.
    complete: bool = True


@dataclass(frozen=True)
class _Call:
    url: str
    # None if the method is only known when the program runs.
    method: Optional[str]
    line: int


@dataclass(frozen=True)
class _Route:
    path: str
    # None if the route answers every method, or the methods aren't readable.
    methods: Optional[frozenset[str]]
    place: Place
    # False if the router is never added to an app in the submitted files.
    complete: bool = True


@dataclass(frozen=True)
class _RawRoute:
    router: str
    path: str
    methods: Optional[frozenset[str]]
    line: int


@dataclass(frozen=True)
class _Mount:
    """``parent`` answers the routes of ``child`` under ``prefix``."""

    parent: str
    child: tuple[str, ...]
    prefix: str
    replaces_prefix: bool = False


@dataclass(frozen=True)
class _Start:
    words: tuple[str, ...]
    folder: str
    line: int


@dataclass
class _Facts:
    """What one file calls, offers and uses."""

    path: str
    language: str
    calls: list[_Call] = field(default_factory=list)
    routes: list[_RawRoute] = field(default_factory=list)
    # Name of an app or router -> prefix of its own. Apps are in ``apps`` too.
    routers: dict[str, str] = field(default_factory=dict)
    apps: set[str] = field(default_factory=set)
    # Function that creates a router -> name of the router in it.
    factories: dict[str, str] = field(default_factory=dict)
    mounts: list[_Mount] = field(default_factory=list)
    starts: list[_Start] = field(default_factory=list)
    imports: list[tuple[str, int]] = field(default_factory=list)
    # Local name -> (module, name in the module or None for the module itself).
    names: dict[str, tuple[str, Optional[str]]] = field(default_factory=dict)
    data_files: list[tuple[str, int]] = field(default_factory=list)
    variables: list[tuple[str, int]] = field(default_factory=list)
    # HTTP clients with the address that they put in front.
    clients: dict[str, str] = field(default_factory=dict)
    # Calls of names that may be a client from another file: name, url, method, line.
    client_calls: list[tuple[str, _Call]] = field(default_factory=list)
    default_export: Optional[str] = None


def _limit(text: str) -> str:
    return text if len(text) <= _MAX_TEXT else _ANY


def _join(parts: Sequence[str]) -> str:
    """Join path parts. An absolute or unknown part replaces what is before it."""
    result = ""
    for part in parts:
        if not result or part.startswith(("/", _HERE)):
            result = part
        elif part:
            result = f"{result.rstrip('/')}/{part}"
    return _limit(result)


def _parent(text: str) -> str:
    """The folder of a path. The folder above ``_HERE`` is ``_HERE/..``."""
    if text == _HERE or (text.startswith(_HERE) and text.endswith("/..")):
        return f"{text}/.."
    return posixpath.dirname(text) or _ANY


def _join_url(base: str, path: str) -> str:
    if not base or re.match(r"[a-z]+://|//", path, re.IGNORECASE):
        return path
    return f"{base.rstrip('/')}/{path.lstrip('/')}" if path else base


# Python


class _PythonReader(ast.NodeVisitor):
    _HTTP_MODULES = frozenset({"requests", "httpx"})
    _CLIENTS = frozenset({"Session", "Client", "AsyncClient"})
    _STARTERS = frozenset(
        {"run", "Popen", "call", "check_call", "check_output", "create_subprocess_exec", "create_subprocess_shell"}
    )

    def __init__(self, facts: _Facts, tree: ast.Module) -> None:
        self.facts = facts
        self.functions: list[str] = []
        self.constants = self._find_constants(tree)
        self.texts: dict[str, str] = {}

    @staticmethod
    def _find_constants(tree: ast.Module) -> dict[str, ast.expr]:
        """Names of the module that get a value exactly once."""
        values: dict[str, ast.expr] = {}
        count: dict[str, int] = defaultdict(int)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                count[node.id] += 1
        for statement in tree.body:
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
                target, value = statement.targets[0], statement.value
            elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
                target, value = statement.target, statement.value
            else:
                continue
            if isinstance(target, ast.Name) and count[target.id] == 1:
                values[target.id] = value
        return values

    def text(self, node: Optional[ast.AST], depth: int = 0) -> str:
        """The value of an expression, with ``_ANY`` for every unknown part."""
        if node is None or depth > _MAX_DEPTH:
            return _ANY
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else _ANY
        if isinstance(node, ast.JoinedStr):
            return _limit(
                "".join(
                    self.text(part.value if isinstance(part, ast.FormattedValue) else part, depth + 1)
                    for part in node.values
                )
            )
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return _limit(self.text(node.left, depth + 1) + self.text(node.right, depth + 1))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return _join([self.text(node.left, depth + 1), self.text(node.right, depth + 1)])
        if isinstance(node, ast.Name):
            if node.id == "__file__":
                return f"{_HERE}/{posixpath.basename(self.facts.path)}"
            if node.id not in self.texts:
                self.texts[node.id] = _ANY  # For a name that needs itself
                self.texts[node.id] = self.text(self.constants.get(node.id), depth + 1)
            return self.texts[node.id]
        if isinstance(node, ast.Attribute):
            if node.attr == "parent":
                return _parent(self.text(node.value, depth + 1))
            return _ANY
        if isinstance(node, ast.Call):
            return self._call_text(node, depth + 1)
        return _ANY

    def _call_text(self, node: ast.Call, depth: int) -> str:
        name = _dotted(node.func)
        if name in ("os.path.join", "path.join", "join", "Path", "pathlib.Path", "PurePath") and node.args:
            return _join([self.text(item, depth) for item in node.args])
        if name in ("os.path.dirname", "dirname") and node.args:
            return _parent(self.text(node.args[0], depth))
        if name in ("str", "os.fspath", "os.path.abspath", "os.path.realpath", "abspath") and node.args:
            return self.text(node.args[0], depth)
        if isinstance(node.func, ast.Attribute):
            if node.func.attr in ("resolve", "absolute", "as_posix"):
                return self.text(node.func.value, depth)
            if node.func.attr == "joinpath":
                return _join([self.text(item, depth) for item in (node.func.value, *node.args)])
            if node.func.attr == "format":
                return re.sub(r"\{[^{}]*\}", _ANY, self.text(node.func.value, depth))
        return _ANY

    def words(self, node: ast.AST, depth: int = 0) -> tuple[str, ...]:
        if isinstance(node, ast.Name) and node.id in self.constants and depth < _MAX_DEPTH:
            return self.words(self.constants[node.id], depth + 1)
        if isinstance(node, (ast.List, ast.Tuple)):
            return tuple(self.text(item) for item in node.elts)
        return _split_command(self.text(node))

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.facts.names[alias.asname or alias.name] = (alias.name, None)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = "." * node.level + (node.module or "")
        for alias in node.names:
            self.facts.names[alias.asname or alias.name] = (module, alias.name)

    def visit_FunctionDef(self, node: Union[ast.FunctionDef, ast.AsyncFunctionDef]) -> None:
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute):
                self._route(decorator, decorator.func)
        self.functions.append(node.name)
        self.generic_visit(node)
        self.functions.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Name):
                self._object(target.id, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name) and node.value is not None:
            self._object(node.target.id, node.value)
        self.generic_visit(node)

    def visit_With(self, node: Union[ast.With, ast.AsyncWith]) -> None:
        for item in node.items:
            if isinstance(item.optional_vars, ast.Name):
                self._object(item.optional_vars.id, item.context_expr)
        self.generic_visit(node)

    visit_AsyncWith = visit_With

    def _object(self, name: str, value: ast.expr) -> None:
        """Remember apps, routers and HTTP clients by their name."""
        if not isinstance(value, ast.Call):
            return
        constructor = _dotted(value.func)
        kind = constructor.rpartition(".")[2]
        options = {item.arg: item.value for item in value.keywords}
        if kind in ("FastAPI", "Flask", "Starlette"):
            self.facts.apps.add(name)
            self.facts.routers[name] = ""
        elif kind in ("APIRouter", "Blueprint"):
            prefix = options.get("prefix") or options.get("url_prefix")
            self.facts.routers[name] = self.text(prefix) if prefix else ""
            if self.functions:
                self.facts.factories[self.functions[-1]] = name
        elif kind in self._CLIENTS and constructor.partition(".")[0] in self._HTTP_MODULES:
            base = options.get("base_url")
            self.facts.clients[name] = self.text(base) if base else ""

    def _methods(self, node: Optional[ast.expr]) -> Optional[frozenset[str]]:
        if not isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return None
        methods = frozenset(self.text(item).upper() for item in node.elts)
        return None if any(_ANY in item for item in methods) else methods

    def _route(self, call: ast.Call, function: ast.Attribute) -> None:
        router = _dotted(function.value)
        options = {item.arg: item.value for item in call.keywords}
        path = call.args[0] if call.args else options.get("path") or options.get("rule")
        if not router or path is None:
            return
        text = self.text(path)
        if text and not text.startswith(("/", _ANY)):
            return
        if function.attr in _METHODS:
            methods: Optional[frozenset[str]] = frozenset({function.attr.upper()})
        elif function.attr == "websocket":
            methods = frozenset({"WEBSOCKET"})
        elif function.attr in ("route", "add_url_rule", "api_route", "add_api_route", "add_route"):
            methods = self._methods(options["methods"]) if "methods" in options else frozenset({"GET"})
        else:
            return
        self.facts.routes.append(_RawRoute(router, text, methods, call.lineno))

    def visit_Call(self, node: ast.Call) -> None:
        self.generic_visit(node)
        name = _dotted(node.func)
        options = {item.arg: item.value for item in node.keywords}
        if isinstance(node.func, ast.Attribute):
            owner, method = _dotted(node.func.value), node.func.attr
            if method in ("include_router", "register_blueprint", "mount"):
                self._mount(owner, method, node, options)
            elif method in ("add_url_rule", "add_api_route"):
                self._route(node, node.func)
            elif owner in self._HTTP_MODULES or owner in self.facts.clients:
                self._request(owner, method, node, options)
        if name in ("os.getenv", "os.environ.get", "getenv", "environ.get") and node.args:
            self._variable(self.text(node.args[0]), node.lineno)
        module, _, function = name.rpartition(".")
        imported = self.facts.names.get(name, ("", None))[0]
        if (function in self._STARTERS and module in ("subprocess", "asyncio")) or (
            imported == "subprocess" and self.facts.names[name][1] in self._STARTERS
        ):
            command = node.args[0] if node.args else options.get("args")
            if command is not None:
                words = (
                    tuple(self.text(item) for item in node.args)
                    if function == "create_subprocess_exec"
                    else self.words(command)
                )
                folder = self.text(options["cwd"]) if "cwd" in options else ""
                self.facts.starts.append(_Start(words, folder, node.lineno))
        elif name in ("os.system", "os.popen") and node.args:
            self.facts.starts.append(_Start(self.words(node.args[0]), "", node.lineno))

    def visit_Subscript(self, node: ast.Subscript) -> None:
        self.generic_visit(node)
        if _dotted(node.value) in ("os.environ", "environ"):
            self._variable(self.text(node.slice), node.lineno)

    def _variable(self, name: str, line: int) -> None:
        if _ANY not in name:
            self.facts.variables.append((name, line))

    def _mount(self, parent: str, method: str, node: ast.Call, options: dict[Optional[str], ast.expr]) -> None:
        if method == "mount":
            if len(node.args) < 2:
                return
            prefix, child = self.text(node.args[0]), node.args[1]
        else:
            if not node.args:
                return
            option = options.get("prefix" if method == "include_router" else "url_prefix")
            prefix, child = self.text(option) if option is not None else "", node.args[0]
        name = f"{_dotted(child.func)}()" if isinstance(child, ast.Call) else _dotted(child)
        if parent and name:
            replaces = method == "register_blueprint" and "url_prefix" in options
            self.facts.mounts.append(_Mount(parent, tuple(name.split(".")), prefix, replaces))

    def _request(self, owner: str, method: str, node: ast.Call, options: dict[Optional[str], ast.expr]) -> None:
        arguments = list(node.args)
        known: Optional[str] = method.upper()
        if method in ("request", "stream"):
            verb = self.text(arguments.pop(0) if arguments else options.get("method"))
            known = None if _ANY in verb else verb.upper()
        elif method not in _METHODS:
            return
        url = arguments[0] if arguments else options.get("url")
        if url is not None:
            address = _join_url(self.facts.clients.get(owner, ""), self.text(url))
            self.facts.calls.append(_Call(address, known, node.lineno))

    def generic_visit(self, node: ast.AST) -> None:
        if isinstance(node, ast.expr):
            text = ""
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 300:
                text = node.value
            elif isinstance(node, (ast.BinOp, ast.Call)):
                text = self.text(node)
            if text and _DATA_FILE.fullmatch(text.replace(_ANY, "").replace(_HERE, ".")):
                self.facts.data_files.append((text, node.lineno))
        super().generic_visit(node)


def _dotted(node: ast.AST) -> str:
    """``a.b.c`` for names and attributes, otherwise an empty text."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([node.id, *reversed(parts)])


def _split_command(command: str) -> tuple[str, ...]:
    try:
        return tuple(shlex.split(command))
    except ValueError:  # An open quotation mark
        return tuple(command.split())


# JavaScript and TypeScript


class _ScriptReader:
    _OPEN = {"(": ")", "[": "]", "{": "}"}
    _STARTERS = frozenset({"spawn", "spawnSync", "exec", "execSync", "execFile", "execFileSync", "execa", "fork"})

    def __init__(self, facts: _Facts, code: str) -> None:
        self.facts = facts
        self.tokens = [token for token in tokenize(code) if token.kind != "comment"]
        self.ends = self._find_ends()
        self.constants = self._find_constants()
        self.texts: dict[str, str] = {}

    def _find_ends(self) -> dict[int, int]:
        ends: dict[int, int] = {}
        open_brackets: list[int] = []
        for index, token in enumerate(self.tokens):
            if token.kind != "punctuator":
                continue
            if token.value in self._OPEN:
                open_brackets.append(index)
            elif open_brackets and self._OPEN[self.tokens[open_brackets[-1]].value] == token.value:
                ends[open_brackets.pop()] = index
        return ends

    def _value(self, index: int) -> str:
        """The sign, keyword or name at ``index``. Strings never count."""
        if not 0 <= index < len(self.tokens) or self.tokens[index].kind in ("string", "template", "regex"):
            return ""
        return self.tokens[index].value

    def _find_constants(self) -> dict[str, tuple[int, int]]:
        """``const`` names that are declared once, with the tokens of their value."""
        found: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for index, token in enumerate(self.tokens):
            if token.value in ("const", "let", "var") and token.kind == "keyword":
                start = index + 2
                if self._value(start) == ":":  # A type
                    while start < len(self.tokens) and self._value(start) not in ("=", ";") and start < index + 30:
                        start += 1
                if self._value(start) == "=":
                    place = (start + 1, self._expression_end(start + 1)) if token.value == "const" else (0, 0)
                    found[self._value(index + 1)].append(place)
        return {name: places[0] for name, places in found.items() if name and len(places) == 1}

    def _expression_end(self, start: int) -> int:
        """Where the expression ends: at a comma, a semicolon, a bracket or a new statement."""
        index = start
        while index < len(self.tokens):
            token = self.tokens[index]
            value = self._value(index)
            if value in (",", ";", ")", "]", "}"):
                return index
            if index > start and token.line > self.tokens[index - 1].line and token.kind in ("keyword", "identifier"):
                if self._value(index - 1) not in ("+", "(", ".", "=", "=>", "?", ":", "||", "&&", "??"):
                    return index
            index = self.ends.get(index, index) + 1
        return index

    def arguments(self, opener: int) -> list[tuple[int, int]]:
        """The parts between two brackets that commas separate."""
        end = self.ends.get(opener)
        if end is None:
            return []
        parts: list[tuple[int, int]] = []
        start = index = opener + 1
        while index < end:
            if self._value(index) == ",":
                parts.append((start, index))
                start = index + 1
            index = self.ends.get(index, index) + 1
        if start < end:
            parts.append((start, end))
        return parts

    def text(self, start: int, end: int, depth: int = 0) -> str:
        """The value of an expression, with ``_ANY`` for every unknown part."""
        if start >= end or depth > _MAX_DEPTH:
            return _ANY
        result: list[str] = []
        index = start
        while index < end:
            stop = index
            while stop < end and self._value(stop) != "+":
                stop = self.ends.get(stop, stop) + 1
            result.append(self._term(index, min(stop, end), depth + 1))
            index = stop + 1
        return _limit("".join(result))

    def _term(self, start: int, end: int, depth: int) -> str:
        if start >= end:
            return _ANY
        first = self.tokens[start]
        if self._value(end - 2) == "as" and end - start > 2:  # "/x" as const
            end -= 2
        if end - start == 1:
            if first.kind == "string":
                return re.sub(r"\\(.)", r"\1", first.value[1:-1])
            if first.kind == "template":
                return self._template(first.value, depth)
            return self._name(first.value, depth)
        if self._value(start) == "(" and self.ends.get(start) == end - 1:
            return self.text(start + 1, end - 1, depth)
        opener = start
        while opener < end and self._value(opener) != "(":
            opener += 1
        if self.ends.get(opener) != end - 1:
            return _ANY
        name = "".join(self._value(index) for index in range(start, opener))
        if name in ("path.join", "path.resolve", "join", "resolve"):
            return _join([self.text(*part, depth) for part in self.arguments(opener)])
        if name in ("newURL", "String", "require.resolve", "fileURLToPath"):
            parts = self.arguments(opener)
            return self.text(*parts[0], depth) if parts else _ANY
        if name == "process.cwd":
            return ""
        return _ANY

    def _name(self, name: str, depth: int) -> str:
        if name == "__dirname":
            return _HERE
        if name not in self.texts:
            self.texts[name] = _ANY  # For a name that needs itself
            self.texts[name] = self.text(*self.constants.get(name, (0, 0)), depth)
        return self.texts[name]

    def _template(self, raw: str, depth: int) -> str:
        result: list[str] = []
        index, end = 1, len(raw) - 1
        while index < end:
            if raw[index] == "\\":
                result.append(raw[index + 1 : index + 2])
                index += 2
            elif raw.startswith("${", index):
                level, stop = 1, index + 2
                while stop < end and level:
                    level += {"{": 1, "}": -1}.get(raw[stop], 0)
                    stop += 1
                name = raw[index + 2 : stop - 1].strip()
                result.append(self._name(name, depth) if re.fullmatch(r"[\w$]+", name) else _ANY)
                index = stop
            else:
                result.append(raw[index])
                index += 1
        return _limit("".join(result))

    def option(self, start: int, end: int, name: str) -> Optional[str]:
        """An option of an object literal: its text, ``""`` if it is missing, None if it is unknown."""
        if self._value(start) != "{" or self.ends.get(start) != end - 1:
            return None
        unknown = False
        for first, last in self.arguments(start):
            token = self.tokens[first]
            key = token.value[1:-1] if token.kind == "string" else token.value
            if key == "...":
                unknown = True
            elif key == name:
                return self.text(first + 2, last) if self._value(first + 1) == ":" else None
        return None if unknown else ""

    def read(self) -> None:
        for index, token in enumerate(self.tokens):
            if token.kind == "string":
                self._string(index, token)
            elif token.kind in ("identifier", "keyword"):
                self._environment(index, token)
                opener = self._call_opener(index)
                if opener is not None:
                    self._call(index, token, opener)
        self._imports()
        self._object_names()

    def _string(self, index: int, token: Token) -> None:
        text = token.value[1:-1]
        if len(text) < 300 and _DATA_FILE.fullmatch(text):
            self.facts.data_files.append((text, token.line))

    def _environment(self, index: int, token: Token) -> None:
        if token.value != "env" or self._value(index - 1) != ".":
            return
        owner = self._value(index - 2)
        if owner != "process" and not (owner == "meta" and self._value(index - 4) == "import"):
            return
        name = ""
        if self._value(index + 1) in (".", "?."):
            name = self._value(index + 2)
        elif self._value(index + 1) == "[":
            name = self.text(index + 2, self.ends.get(index + 1, index + 2))
        if re.fullmatch(r"[A-Za-z_]\w*", name):
            self.facts.variables.append((name, token.line))

    def _call_opener(self, index: int) -> Optional[int]:
        """The bracket of the call ``name(`` or ``name<Type>(``."""
        opener = index + 1
        if self._value(opener) == "<":
            level = 0
            for opener in range(opener, min(opener + 60, len(self.tokens))):
                value = self._value(opener)
                level += {"<": 1, ">": -1, ">>": -2, ">>>": -3}.get(value, 0)
                if level <= 0:
                    break
            opener += 1
        return opener if self._value(opener) == "(" and self._value(index - 1) != "function" else None

    def _owner(self, index: int) -> Optional[str]:
        """The name before ``.method``, or an empty text if there is no dot. None if it isn't a name."""
        if self._value(index - 1) not in (".", "?."):
            return ""
        owner = self._value(index - 2)
        if not re.fullmatch(r"[\w$]+", owner) or self._value(index - 3) in (".", "?."):
            return None
        return owner

    def _call(self, index: int, token: Token, opener: int) -> None:
        name, owner = token.value, self._owner(index)
        parts = self.arguments(opener)
        if name in ("join", "resolve") and owner in ("path", ""):
            text = self.text(index - (2 if owner else 0), self.ends.get(opener, opener) + 1)
            if _DATA_FILE.fullmatch(text.replace(_ANY, "").replace(_HERE, ".")):
                self.facts.data_files.append((text, token.line))
            return
        if owner is None or not parts:
            return
        if name == "fetch" and owner in ("", "window", "globalThis", "self"):
            method: Optional[str] = "GET"
            if len(parts) > 1:
                method = self._method(self.option(*parts[1], "method"))
            self.facts.calls.append(_Call(self.text(*parts[0]), method, token.line))
        elif name in ("EventSource", "WebSocket") and self._value(index - 1) == "new":
            method = "GET" if name == "EventSource" else "WEBSOCKET"
            self.facts.calls.append(_Call(self.text(*parts[0]), method, token.line))
        elif name == "axios" and not owner:
            self._configured("axios", parts[0], token.line)
        elif owner and name == "request":
            self._configured(owner, parts[0], token.line)
        elif owner and name in _METHODS:
            call = _Call(self.text(*parts[0]), name.upper(), token.line)
            # Apps, routers and clients have the same methods. `_object_names` tells them apart.
            self.facts.client_calls.append((owner, call))
        elif owner and name in ("all", "use"):
            self._use(owner, name, parts, token.line)
        elif owner and name == "route":
            self.facts.routes.append(_RawRoute(owner, self.text(*parts[0]), None, token.line))
        elif name in self._STARTERS and owner in ("", "child_process", "cp", "childProcess"):
            self._start(name, parts, token.line)

    def _method(self, value: Optional[str]) -> Optional[str]:
        if value == "":
            return "GET"
        return None if value is None or _ANY in value else value.upper()

    def _configured(self, owner: str, part: tuple[int, int], line: int) -> None:
        """``axios({ url, method })``, or ``axios(url)`` with options that aren't read."""
        if self._value(part[0]) != "{":
            self.facts.client_calls.append((owner, _Call(self.text(*part), None, line)))
            return
        url = self.option(*part, "url")
        if url:
            call = _Call(url, self._method(self.option(*part, "method")), line)
            self.facts.client_calls.append((owner, call))

    def _use(self, owner: str, name: str, parts: list[tuple[int, int]], line: int) -> None:
        first = self.text(*parts[0])
        if name == "all":
            self.facts.routes.append(_RawRoute(owner, first, None, line))
            return
        is_path = self.tokens[parts[0][0]].kind in ("string", "template")
        for start, end in parts[1:] if is_path else parts:
            if end - start == 1 and self.tokens[start].kind == "identifier":
                child = (self.tokens[start].value,)
                self.facts.mounts.append(_Mount(owner, child, first if is_path else ""))
            elif self._value(start) == "require" and end - start == 4:
                module = self.text(start + 2, end - 1)
                child = (f"require {module}",)
                self.facts.names[child[0]] = (module, "default")
                self.facts.mounts.append(_Mount(owner, child, first if is_path else ""))

    def _start(self, name: str, parts: list[tuple[int, int]], line: int) -> None:
        words = (self.text(*parts[0]),)
        options = parts[1:]
        if name in ("exec", "execSync"):
            words = _split_command(words[0])
        elif len(parts) > 1 and self._value(parts[1][0]) == "[":
            words += tuple(self.text(*item) for item in self.arguments(parts[1][0]))
            options = parts[2:]
        folder: Optional[str] = ""
        if options and self._value(options[0][0]) == "{":
            folder = self.option(*options[0], "cwd")
        self.facts.starts.append(_Start(words, _ANY if folder is None else folder, line))

    def _imports(self) -> None:
        for index, token in enumerate(self.tokens):
            if token.kind != "string":
                continue
            before = self._value(index - 1)
            module = token.value[1:-1]
            if before in ("from", "import"):
                self.facts.imports.append((module, token.line))
                if before == "from":
                    self._imported_names(index - 2, module)
            elif before == "(" and self._value(index - 2) in ("import", "require"):
                self.facts.imports.append((module, token.line))
                if self._value(index - 3) == "=" and self._value(index - 2) == "require":
                    name = self._value(index - 4)
                    if re.fullmatch(r"[\w$]+", name):
                        self.facts.names[name] = (module, "default")
                    elif name == "}":
                        self._imported_names(index - 4, module)

    def _imported_names(self, index: int, module: str) -> None:
        """Read ``name, { other as alias } from`` backwards."""
        in_braces = False
        for index in range(index, max(index - 200, -1), -1):
            value = self._value(index)
            if value == "}":
                in_braces = True
            elif value == "{":
                in_braces = False
            elif value in ("import", "const", "let", "var", "export", ";", ""):
                break
            elif re.fullmatch(r"[\w$]+", value) and value not in ("as", "type"):
                if self._value(index - 1) in ("as", ":"):
                    original = self._value(index - 2)
                    self.facts.names[value] = (module, original if in_braces else None)
                elif self._value(index + 1) not in ("as", ":"):
                    self.facts.names[value] = (module, value if in_braces else "default")

    def _object_names(self) -> None:
        for name, (start, end) in self.constants.items():
            if not end:
                continue
            opener = start
            while opener < end and self._value(opener) != "(":
                opener += 1
            if opener >= end:
                continue
            creator = "".join(self._value(index) for index in range(start, opener))
            if creator in ("express", "fastify", "Fastify"):
                self.facts.apps.add(name)
                self.facts.routers[name] = ""
            elif creator in ("express.Router", "Router"):
                self.facts.routers[name] = ""
            elif creator in ("axios.create", "ky.create", "ky.extend"):
                parts = self.arguments(opener)
                base = self.option(*parts[0], "baseURL") if parts else ""
                self.facts.clients[name] = _ANY if base is None else base
        self._default_export()
        calls, self.facts.client_calls = self.facts.client_calls, []
        for owner, call in calls:
            if owner in self.facts.routers:
                if call.method:
                    route = _RawRoute(owner, call.url, frozenset({call.method}), call.line)
                    self.facts.routes.append(route)
            else:
                self.facts.client_calls.append((owner, call))
        routers = self.facts.routers
        self.facts.routes = [item for item in self.facts.routes if item.router in routers]
        self.facts.mounts = [item for item in self.facts.mounts if item.parent in routers]

    def _default_export(self) -> None:
        for index in range(len(self.tokens) - 2):
            words = [self._value(index + offset) for offset in range(5)]
            if words[:2] == ["export", "default"]:
                self.facts.default_export = words[2]
            elif words[:4] == ["module", ".", "exports", "="]:
                self.facts.default_export = words[4]


# Putting the files together


class _Project:
    def __init__(self, files: Sequence[_Facts], paths: Sequence[str]) -> None:
        self.files = {item.path: item for item in files}
        self.paths = frozenset(paths)
        self.by_end: dict[str, list[str]] = defaultdict(list)
        for path in sorted(paths):
            parts = path.split("/")
            for index in range(len(parts)):
                self.by_end["/".join(parts[index:])].append(path)

    # Names

    def _python_module(self, caller: str, module: str) -> Optional[str]:
        level = len(module) - len(module.lstrip("."))
        path = module.lstrip(".").replace(".", "/")
        if level:
            folder = posixpath.dirname(caller)
            for _ in range(level - 1):
                folder = posixpath.dirname(folder)
            base = posixpath.join(folder, path) if path else folder
            return next((item for item in (f"{base}.py", f"{base}/__init__.py") if item in self.paths), None)
        for name in (f"{path}.py", f"{path}/__init__.py"):
            found = self.by_end.get(name, [])
            if name in found:
                return name
            if len(found) == 1:
                return found[0]
        return None

    def script_module(self, caller: str, module: str) -> Optional[str]:
        """The file of ``./module``, tried in the same way as by bundlers."""
        if not module.startswith("."):
            return None
        base = posixpath.normpath(posixpath.join(posixpath.dirname(caller), module))
        if base in self.paths:
            return base
        stem, extension = posixpath.splitext(base)
        sources = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
        candidates = [stem + item for item in sources.get(extension, ())]
        endings = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
        candidates += [base + item for item in endings]
        candidates += [f"{base}/index{item}" for item in endings]
        return next((item for item in candidates if item in self.paths), None)

    def find_name(self, path: str, name: Sequence[str], depth: int = 0) -> Optional[tuple[str, str]]:
        """Follow imports from a name to the file and the name that define it."""
        facts = self.files.get(path)
        if facts is None or not name or depth > 5:
            return None
        if len(name) == 1:
            own = name[0]
            if own.endswith("()"):
                if own[:-2] in facts.factories:
                    return path, facts.factories[own[:-2]]
            elif own in facts.routers or own in facts.clients:
                return path, own
            if own == "default" and facts.default_export:
                return self.find_name(path, [facts.default_export], depth + 1)
        for length in range(len(name), 0, -1):
            key, suffix = ".".join(name[:length]), ""
            if key.endswith("()"):
                key, suffix = key[:-2], "()"
            if key not in facts.names:
                continue
            module, original = facts.names[key]
            rest = list(name[length:])
            if facts.language != "python":
                target = self.script_module(path, module)
                return self.find_name(target, [original, *rest], depth + 1) if target and original else None
            if original is not None:
                target = self._python_module(path, module)
                found = self.find_name(target, [original + suffix, *rest], depth + 1) if target else None
                if found or not rest:
                    return found
                separator = "" if module.endswith(".") else "."
                module = f"{module}{separator}{original}"
            target = self._python_module(path, module)
            return self.find_name(target, rest, depth + 1) if target else None
        return None

    # HTTP

    def routes(self) -> list[_Route]:
        parents: dict[tuple[str, str], list[tuple[tuple[str, str], _Mount]]] = defaultdict(list)
        for facts in self.files.values():
            for mount in facts.mounts:
                child = self.find_name(facts.path, mount.child)
                if child:
                    parent = self.find_name(facts.path, mount.parent.split(".")) or (facts.path, mount.parent)
                    parents[child].append((parent, mount))

        def is_app(router: tuple[str, str]) -> bool:
            facts = self.files[router[0]]
            return router[1] in facts.apps or (router[1] not in facts.routers and router[1] in ("app", "application"))

        def prefixes(router: tuple[str, str], seen: frozenset[tuple[str, str]]) -> list[tuple[str, bool]]:
            """Everything that can be in front of the routes, and if it starts at an app."""
            own = self.files[router[0]].routers.get(router[1], "")
            if is_app(router):
                return [(own, True)]
            if router in seen or len(seen) > 8 or not parents[router]:
                return [(own, False)]
            result: list[tuple[str, bool]] = []
            for parent, mount in parents[router][:10]:
                for prefix, complete in prefixes(parent, seen | {router})[:10]:
                    middle = mount.prefix if mount.replaces_prefix else _add(mount.prefix, own)
                    result.append((_add(prefix, middle), complete))
            return result

        found: list[_Route] = []
        known: dict[tuple[str, str], list[tuple[str, bool]]] = {}
        for facts in self.files.values():
            for raw in facts.routes:
                router = self.find_name(facts.path, raw.router.split(".")) or (facts.path, raw.router)
                if router not in known:
                    known[router] = prefixes(router, frozenset())
                place = Place(facts.path, raw.line, facts.language)
                for prefix, complete in known[router]:
                    found.append(_Route(_add(prefix, raw.path), raw.methods, place, complete))
            route = _file_route(facts)
            if route:
                found.append(route)
        return found

    def calls(self) -> Iterator[tuple[_Facts, _Call]]:
        for facts in self.files.values():
            for call in facts.calls:
                yield facts, call
            for name, call in facts.client_calls:
                if name == "axios" and facts.names.get(name, ("axios", None))[0] == "axios":
                    yield facts, call
                    continue
                found = self.find_name(facts.path, [name])
                if found and found[1] in self.files[found[0]].clients:
                    base = self.files[found[0]].clients[found[1]]
                    yield facts, _Call(_join_url(base, call.url), call.method, call.line)

    # Files

    def find_file(self, caller: str, text: str, folder: str = "") -> tuple[Optional[str], bool]:
        """The submitted file that a path means, and whether the path is completely known."""
        if text.startswith("file://"):
            text = text[7:]
        if folder and not text.startswith(("/", _HERE, _ANY)):
            text = _join([folder, text])
        here = posixpath.dirname(caller)
        if text.startswith(_HERE):
            text = posixpath.join(here, text[1:].lstrip("/"))
            if _ANY not in text:
                path = posixpath.normpath(text)
                return (path if path in self.paths else None), True
        if _ANY in text or text.startswith("/"):
            rest = posixpath.normpath(text.rpartition(_ANY)[2].lstrip("/"))
            while rest.startswith("../"):
                rest = rest[3:]
            found = self.by_end.get(rest, [])
            return (found[0] if len(found) == 1 else None), False
        for base in ("", here):
            path = posixpath.normpath(posixpath.join(base, text))
            if path in self.paths:
                return path, True
        return None, True


def _add(prefix: str, path: str) -> str:
    """Frameworks add a prefix by putting it in front."""
    return f"{prefix.rstrip('/')}/{path.lstrip('/')}" if prefix and path else prefix or path


def _file_route(facts: _Facts) -> Optional[_Route]:
    """Next.js makes routes from files such as ``app/api/users/[id]/route.ts``."""
    if facts.language == "python":
        return None
    match = re.fullmatch(r"(?:.*/)?(?:(?:src/)?app/(api/.+)/route|(?:src/)?pages/(api/.+))\.(?:js|ts)x?", facts.path)
    if not match:
        return None
    path = re.sub(r"(^|/)index$", "", match[1] or match[2])
    path = re.sub(r"\[\[?\.\.\.[^/\]]+\]\]?", "*", path)
    path = re.sub(r"\[[^/\]]+\]", _ANY, path)
    return _Route(f"/{path}", None, Place(facts.path, 1, facts.language))


_REST = "\2"


@lru_cache(maxsize=4096)
def _segments(path: str) -> tuple[str, ...]:
    """Split a path. Parameters become ``_ANY`` and a parameter for the rest becomes ``_REST``."""
    path = re.split(r"[?#]", path, maxsplit=1)[0]
    result = []
    for segment in path.split("/"):
        if not segment:
            continue
        if re.fullmatch(r"\{[^{}]*:path\}|<path:[^<>]*>|\*.*|:\w+\*", segment):
            result.append(_REST)
            break
        result.append(re.sub(r"\{[^{}]*\}|<[^<>]*>|^:[\w$]+(?:\([^()]*\))?\??$", _ANY, segment))
    return tuple(result)


def _fits(pattern: str, text: str) -> bool:
    """Whether ``text`` fits a segment in which ``_ANY`` is any text."""
    parts = pattern.split(_ANY)
    if len(parts) == 1:
        return pattern == text
    if not text.startswith(parts[0]) or not text.endswith(parts[-1]) or len(text) < len(parts[0]) + len(parts[-1]):
        return False
    index, end = len(parts[0]), len(text) - len(parts[-1])
    for part in parts[1:-1]:
        index = text.find(part, index, end)
        if index < 0:
            return False
        index += len(part)
    return True


def _distance(call: tuple[str, ...], route: tuple[str, ...]) -> Optional[int]:
    """How well a call fits a route: 0 is best, None means that it doesn't fit."""
    rest = bool(route) and route[-1] == _REST
    if len(call) < len(route) - rest or (len(call) > len(route) and not rest):
        return None
    total = 3 if rest else 0
    for ours, theirs in zip(call, route):
        if theirs == _REST:
            break
        if ours == theirs:
            continue
        if _ANY in theirs and (ours == _ANY or _ANY not in ours):
            if ours != _ANY and not _fits(theirs, ours):
                return None
            total += 1
        elif _ANY in ours and (_ANY in theirs or _fits(ours, theirs)):
            total += 2
        else:
            return None
    return total


_LOCAL_HOST = re.compile(r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])", re.IGNORECASE)


def _split_address(url: str) -> Optional[tuple[str, bool]]:
    """The path of an address and whether it is complete. None for other servers."""
    match = re.match(r"(?:(?:https?|wss?):)?//([^/?#]*)(.*)", url, re.IGNORECASE | re.DOTALL)
    if match:
        host, path = match[1], match[2]
        name = re.sub(r":[\d\0]*$", "", host)
        if _LOCAL_HOST.fullmatch(name):
            return path or "/", True
        if _ANY in name:
            return path or "/", False
        return None
    if re.match(r"[a-z][a-z0-9+.-]*:", url, re.IGNORECASE):
        return None
    if url.startswith("/"):
        return url, True
    unknown, separator, path = url.partition("/")
    if separator and _ANY in unknown:
        return f"/{path}", False
    return None


def _show(text: str) -> str:
    return re.sub(r"\0+", "…", text).replace(_HERE, ".").replace(_REST, "*")


def _http_connection(facts: _Facts, call: _Call, routes: Sequence[_Route]) -> Optional[Connection]:
    source = Place(facts.path, call.line, facts.language)
    detail = f"{call.method or '?'} {_show(call.url)}"
    address = _split_address(call.url)
    if address is None:
        if call.url.strip(_ANY):
            return None  # Another server, or a path that depends on the page
        return Connection("http", "unknown", detail, source, None, "The address is only known at run time.")
    path, complete = address
    segments = _segments(path)

    def answers(route: _Route) -> bool:
        if call.method is None or route.methods is None or call.method in route.methods:
            return True
        return call.method in ("HEAD", "OPTIONS") and "GET" in route.methods

    def connect(status: Status, route: Optional[_Route], message: Optional[str] = None) -> Connection:
        return Connection("http", status, detail, source, route.place if route else None, message)

    fitting: list[tuple[bool, int, int, _Route]] = []
    partly: list[_Route] = []
    shares_start = False
    for index, route in enumerate(routes):
        parts = _segments(route.path)
        if route.complete:
            distance = _distance(segments, parts)
            if distance is not None:
                fitting.append((not answers(route), distance, index, route))
                continue
            shares_start = shares_start or bool(segments and parts and segments[0] == parts[0] != _ANY)
        # One side has an unknown start, so compare only the ends. A parameter alone fits everything.
        size = min(len(segments), len(parts))
        end = parts[len(parts) - size :]
        if (
            answers(route)
            and (size == len(parts) if complete else size == len(segments) or not route.complete)
            and any(_ANY not in item and item != _REST for item in end)
            and _distance(segments[len(segments) - size :], end) is not None
        ):
            partly.append(route)
    if fitting:
        wrong_method, _, _, route = min(fitting, key=lambda item: item[:3])
        if not wrong_method:
            if call.method is None and route.methods is not None:
                return connect("unknown", route, "The method is only known at run time.")
            return connect("matched", route)
        if complete:
            allowed = sorted({method for _, _, _, item in fitting for method in item.methods or ()})
            return connect("wrong_method", route, f"This path only accepts {', '.join(allowed)}.")
    if len({item.place for item in partly}) == 1:
        side = "address" if partly[0].complete else "route"
        return connect("unknown", partly[0], f"Only the end of the path fits, because the start of the {side} isn't known.")
    if not complete or partly:
        return connect("unknown", None, "The start of the address or of a route isn't known.")
    if not shares_start:
        return connect("unknown", None, "The submitted files have no routes that start like this path.")
    return connect("not_found", None, "No route in the submitted files has this path.")


def _language_of(path: str) -> Optional[str]:
    return _STARTED_LANGUAGES.get(path.rpartition(".")[2].lower())


def _process_connection(project: _Project, facts: _Facts, start: _Start) -> Optional[Connection]:
    source = Place(facts.path, start.line, facts.language)
    detail = " ".join(_show(word) for word in start.words)[:200]
    words = list(start.words)
    for index, word in enumerate(words):
        script = word
        if word == "-m" and index + 1 < len(words) and re.search(r"python|\0", words[0]):
            script = words[index + 1].replace(".", "/") + ".py"
        elif word.startswith("-"):
            continue
        language = _language_of(script)
        if language is None or "://" in script or "node_modules/" in script:
            continue
        if language == facts.language:
            return None
        path, known = project.find_file(facts.path, script, start.folder)
        target = Place(path, None, language) if path else None
        if target and known:
            return Connection("process", "matched", detail, source, target)
        if target:
            message = "Only the end of the path fits, because its start isn't known."
            return Connection("process", "unknown", detail, source, target, message)
        if known:
            message = "The script isn't in the submitted files."
            return Connection("process", "not_found", detail, source, None, message)
        return Connection("process", "unknown", detail, source, None, "The path of the script isn't known.")
    return None


def _import_connections(project: _Project, facts: _Facts) -> Iterator[Connection]:
    if facts.language == "python":
        return
    for module, line in facts.imports:
        path = project.script_module(facts.path, module)
        language = LANGUAGES_BY_EXTENSION.get(path.rpartition(".")[2].lower()) if path else None
        if not path or language is None or language == facts.language:
            continue
        message = None
        if re.search(r"\.[mc]?jsx?$", module) and language == "typescript":
            message = "The import names the JavaScript file that is built from this TypeScript file."
        source = Place(facts.path, line, facts.language)
        yield Connection("import", "matched", module, source, Place(path, None, language), message)


def _shared_names(project: _Project) -> list[SharedName]:
    uses: dict[tuple[str, str], set[Place]] = defaultdict(set)
    for facts in project.files.values():
        for name, line in facts.variables:
            if name.upper() not in _COMMON_VARIABLES:
                uses["environment", name].add(Place(facts.path, line, facts.language))
        for text, line in facts.data_files:
            path, _ = project.find_file(facts.path, text)
            if path:
                uses["file", path].add(Place(facts.path, line, facts.language))
    shared = []
    for (kind, name), places in sorted(uses.items()):
        if len({place.language for place in places}) > 1:
            ordered = sorted(places, key=lambda place: (place.path, place.line or 0))
            shared.append(SharedName(kind, name, tuple(ordered)))  # type: ignore[arg-type]
    return shared


def _read(path: str, content: str, language: str) -> _Facts:
    facts = _Facts(path, language)
    if language == "python":
        tree = ast.parse(content)
        _PythonReader(facts, tree).visit(tree)
    else:
        _ScriptReader(facts, content).read()
    return facts


def analyze_cross_language(files: Sequence[SourceFile]) -> CrossLanguageReport:
    """Find the connections between the languages of a project."""
    facts: list[_Facts] = []
    skipped: list[SkippedFile] = []
    for item in files:
        language = LANGUAGES_BY_EXTENSION.get(item.path.rpartition(".")[2].lower())
        if language is None:
            if not _DATA_FILE.fullmatch(posixpath.basename(item.path)) and _language_of(item.path) is None:
                skipped.append(SkippedFile(item.path, "The language isn't supported."))
            continue
        try:
            facts.append(_read(item.path, item.content, language))
        except SyntaxError as exc:
            skipped.append(SkippedFile(item.path, f"Syntax error in line {exc.lineno}."))
        except (ValueError, RecursionError, MemoryError):
            skipped.append(SkippedFile(item.path, "The file couldn't be parsed."))

    project = _Project(facts, [item.path for item in files])
    routes = project.routes()
    calls = list(project.calls())
    connections: list[Connection] = []
    for owner, call in calls[:MAX_COMPARED]:
        found = _http_connection(owner, call, routes[:MAX_COMPARED])
        if found and (found.target is None or found.target.language != owner.language):
            connections.append(found)
    for item in facts:
        for start in item.starts:
            connection = _process_connection(project, item, start)
            if connection:
                connections.append(connection)
        connections.extend(_import_connections(project, item))

    order = {"not_found": 0, "wrong_method": 0, "unknown": 1, "matched": 2}
    connections.sort(key=lambda item: (order[item.status], item.source.path, item.source.line or 0))
    languages: dict[str, int] = defaultdict(int)
    for item in facts:
        languages[item.language] += 1
    return CrossLanguageReport(
        languages=dict(sorted(languages.items())),
        connections=tuple(connections[:MAX_CONNECTIONS]),
        total_connections=len(connections),
        shared=tuple(_shared_names(project)),
        skipped=tuple(skipped),
        complete=len(calls) <= MAX_COMPARED and len(routes) <= MAX_COMPARED,
    )
