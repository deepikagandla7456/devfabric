"""Security rules for the analyzer registry.

The rules read parsed Python code and JavaScript/TypeScript tokens, so text in
comments or ordinary strings doesn't trigger them. They look at one file at a
time and don't follow data between functions or files. Messages never repeat a
secret or a card number.
"""

from __future__ import annotations

import ast
import re
from bisect import bisect_left
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator, Optional, Sequence

from backend.analyzer.registry import AnalysisContext, AnalyzerRule, Finding, Severity
from backend.js_parser import Token, tokenize

PYTHON = frozenset({"python"})
SCRIPT = frozenset({"javascript", "typescript"})

# Longest argument list or expression that the JavaScript checks look at, in tokens.
_MAX_EXPRESSION_TOKENS = 200

_MAX_SQL_LENGTH = 2000
_SQL = re.compile(
    r"\b(?:select\b.+\bfrom|insert\s+into|update\b.+\bset|delete\s+from|drop\s+table|alter\s+table)\b",
    re.IGNORECASE | re.DOTALL,
)
_SQL_METHODS = frozenset({"execute", "executemany", "executescript", "raw", "query", "$queryRawUnsafe", "$executeRawUnsafe"})
_WEAK_HASHES = frozenset({"md5", "sha1", "sha-1", "md4"})
_LOG_METHODS = frozenset({"debug", "info", "warning", "warn", "error", "critical", "exception", "log", "trace"})
_LOCAL_HOST = re.compile(
    r"localhost|127\..*|0\.0\.0\.0|\[::1\]|.+\.(?:local|localhost|test|example)|(?:.+\.)?example\.(?:com|org|net)", re.I
)


# Names and values


def _words(name: str) -> list[str]:
    """Split ``apiKey``, ``API_KEY`` and ``api-key`` into ``["api", "key"]``."""
    return [word.lower() for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name)]


_SECRET_WORDS = frozenset({"password", "passwd", "pwd", "passphrase", "secret", "apikey", "credentials"})
_SECRET_PAIRS = frozenset(
    {(first, "key") for first in ("api", "secret", "private", "access", "encryption", "signing", "auth")}
    | {(first, "token") for first in ("access", "auth", "api", "refresh", "bearer", "session", "reset", "csrf")}
)
_CARD_WORDS = frozenset({"pan", "cvv", "cvv2", "cvc", "cvc2", "cardnumber"})
_CARD_PAIRS = frozenset({("card", "number"), ("card", "num"), ("card", "no"), ("cvv", "2"), ("cvc", "2"), ("security", "code")})


def _is_secret_name(name: str) -> bool:
    words = _words(name)
    return bool(words) and (words[-1] in _SECRET_WORDS or tuple(words[-2:]) in _SECRET_PAIRS)


def _is_card_name(name: str) -> bool:
    words = _words(name)
    return bool(words) and (words[-1] in _CARD_WORDS or tuple(words[-2:]) in _CARD_PAIRS)


def _needs_secure_random(name: str) -> bool:
    words = _words(name)
    return _is_secret_name(name) or (bool(words) and words[-1] in {"token", "otp", "salt", "nonce"})


_PLACEHOLDER = re.compile(
    r"(?:x+|\*+|\.+|-+|<.*>|\$.*|%.*|\{.*|your.*|change.?me.*|replace.?me.*|example.*|dummy.*|placeholder.*"
    r"|todo.*|none|null|undefined|true|false|string)",
    re.IGNORECASE,
)
_ENV_NAME = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")


def _is_real_secret(name: str, value: str) -> bool:
    """Tell a hard-coded secret from a label, a placeholder or the name of a variable."""
    if len(value) < 4 or re.search(r"\s", value) or _ENV_NAME.fullmatch(value):
        return False
    if _PLACEHOLDER.fullmatch(value) and not (re.search(r"[a-z]", value) and re.search(r"\d", value)):
        return False
    words = _words(value)
    # ``PASSWORD = "password"`` names a form field or a type.
    return words != _words(name) and not (words and _is_secret_name(value) and not re.search(r"\d", value))


_URL_WITH_PASSWORD = re.compile(r"[a-z][a-z0-9+.-]*://[^\s:/@{$]+:([^\s:/@{$<]+)@", re.IGNORECASE)


def _has_password_in_url(value: str) -> bool:
    match = _URL_WITH_PASSWORD.match(value)
    return bool(match) and _is_real_secret("", match.group(1))


def _is_open_http(value: str) -> bool:
    match = re.match(r"http://(\[[\d:a-f]*\]|[^/\s:{$?#]+)", value, re.I)
    return bool(match) and not _LOCAL_HOST.fullmatch(match.group(1))


# Python


@dataclass(frozen=True)
class _PythonCall:
    node: ast.Call
    name: str
    scope: int
    function: str

    @property
    def method(self) -> str:
        return self.name.rpartition(".")[2]

    def keyword(self, name: str) -> Optional[ast.expr]:
        return next((item.value for item in self.node.keywords if item.arg == name), None)

    def argument(self, position: int = 0) -> Optional[ast.expr]:
        return self.node.args[position] if len(self.node.args) > position else None


@dataclass
class _PythonFacts:
    calls: list[_PythonCall] = field(default_factory=list)
    # Target name, value, line, scope. Also arguments, dictionary items and defaults.
    values: list[tuple[str, ast.expr, int, int]] = field(default_factory=list)
    strings: list[tuple[str, int]] = field(default_factory=list)
    decorators: list[tuple[str, int]] = field(default_factory=list)
    assigned: dict[tuple[int, str], list[tuple[int, ast.expr]]] = field(default_factory=dict)

    def value_of(self, name: str, scope: int, line: int) -> Optional[ast.expr]:
        """The value that ``name`` got last before ``line``, in the same function or the module."""
        for where in (scope, 0):
            items = self.assigned.get((where, name), [])
            position = bisect_left(items, line, key=lambda item: item[0])
            if position:
                return items[position - 1][1]
        return None


def _dotted(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    parts.append(node.id if isinstance(node, ast.Name) else "()")
    return ".".join(reversed(parts))


def _target_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return str(node.slice.value)
    return ""


def _python_facts(tree: ast.AST) -> _PythonFacts:
    facts = _PythonFacts()
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.asname:
                    aliases[item.asname] = item.name
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for item in node.names:
                aliases[item.asname or item.name] = f"{node.module}.{item.name}"

    def resolve(node: ast.AST) -> str:
        first, dot, rest = _dotted(node).partition(".")
        return f"{aliases.get(first, first)}{dot}{rest}"

    def remember(target: ast.AST, value: Optional[ast.expr], line: int, scope: int) -> None:
        name = _target_name(target)
        if not name or value is None:
            return
        facts.values.append((name, value, line, scope))
        if isinstance(target, ast.Name):
            facts.assigned.setdefault((scope, name), []).append((line, value))

    stack: list[tuple[ast.AST, int, str]] = [(tree, 0, "")]
    scopes = 0
    while stack:
        node, scope, function = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            arguments = node.args
            positional = [*arguments.posonlyargs, *arguments.args]
            pairs = [
                *zip(positional[len(positional) - len(arguments.defaults):], arguments.defaults),
                *zip(arguments.kwonlyargs, arguments.kw_defaults),
            ]
            facts.values.extend((arg.arg, value, arg.lineno, scope) for arg, value in pairs if value is not None)
            if not isinstance(node, ast.Lambda):
                facts.decorators.extend((resolve(item), item.lineno) for item in node.decorator_list)
                function = node.name
            scopes += 1
            scope = scopes
        elif isinstance(node, ast.ClassDef):
            facts.decorators.extend((resolve(item), item.lineno) for item in node.decorator_list)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                remember(target, node.value, node.lineno, scope)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)):
            remember(node.target, node.value, node.lineno, scope)
        elif isinstance(node, ast.Dict):
            facts.values.extend(
                (key.value, value, key.lineno, scope)
                for key, value in zip(node.keys, node.values)
                if isinstance(key, ast.Constant) and isinstance(key.value, str)
            )
        elif isinstance(node, ast.Call):
            facts.calls.append(_PythonCall(node, resolve(node.func), scope, function))
            facts.values.extend((item.arg, item.value, item.value.lineno, scope) for item in node.keywords if item.arg)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            facts.strings.append((node.value, node.lineno))
        stack.extend((child, scope, function) for child in ast.iter_child_nodes(node))
    for items in facts.assigned.values():
        items.sort(key=lambda item: item[0])
    return facts


def _constant_text(node: Optional[ast.AST]) -> Optional[str]:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _text_parts(node: ast.AST) -> tuple[str, list[ast.AST]]:
    """Split an expression that builds a string into its fixed text and its other parts."""
    text: list[str] = []
    other: list[ast.AST] = []
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, ast.Constant):
            text.append(str(item.value))
        elif isinstance(item, ast.JoinedStr):
            stack.extend(reversed(item.values))
        elif isinstance(item, ast.FormattedValue):
            stack.append(item.value)
        elif isinstance(item, ast.BinOp) and isinstance(item.op, (ast.Add, ast.Mod)):
            stack.extend((item.right, item.left))
        elif isinstance(item, (ast.Tuple, ast.List)):
            stack.extend(reversed(item.elts))
        elif isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr == "format":
            stack.extend([*(keyword.value for keyword in item.keywords), *reversed(item.args), item.func.value])
        else:
            other.append(item)
    return " ".join(text), other


def _changes(node: ast.AST, facts: _PythonFacts, scope: int, line: int, seen: Optional[set[str]] = None) -> bool:
    """True unless every part of the expression is fixed text, a constant or quoted."""
    seen = set() if seen is None else seen
    for part in _text_parts(node)[1]:
        name = _target_name(part) if isinstance(part, (ast.Name, ast.Attribute)) else ""
        if name and name.isupper():
            continue
        if isinstance(part, ast.Name):
            if part.id in seen:
                continue
            seen.add(part.id)
            value = facts.value_of(part.id, scope, line)
            if value is not None and not _changes(value, facts, scope, value.lineno, seen):
                continue
        if isinstance(part, ast.Call):
            called = _dotted(part.func)
            if called.endswith(("quote", "escape", "sanitize", "int", "float", "len")):
                continue
            # ", ".join("?" for _ in ids) makes placeholders.
            if called.endswith(".join") and any(
                _constant_text(item) in {"?", "%s"} for item in ast.walk(part) if isinstance(item, ast.Constant)
            ):
                continue
        return True
    return False


def _read_names(node: ast.AST) -> Iterator[str]:
    """Names whose value an expression uses directly, so not ``mask(password)``."""
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, (ast.Name, ast.Attribute, ast.Subscript)):
            yield _target_name(item)
        elif isinstance(item, ast.Call):
            if isinstance(item.func, ast.Attribute) and item.func.attr == "format":
                stack.extend([*item.args, *(keyword.value for keyword in item.keywords)])
        elif not isinstance(item, (ast.Compare, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(item))


_Hits = Iterable[tuple[int, str]]


def _py_sql(facts: _PythonFacts) -> _Hits:
    for call in facts.calls:
        if call.method not in _SQL_METHODS:
            continue
        query = call.argument()
        if isinstance(query, ast.Call) and _dotted(query.func).rpartition(".")[2] == "text" and query.args:
            query = query.args[0]
        line = call.node.lineno
        if isinstance(query, ast.Name):
            query, line = facts.value_of(query.id, call.scope, line), line
        if query is not None and _SQL.search(_text_parts(query)[0][:_MAX_SQL_LENGTH]) and _changes(query, facts, call.scope, line):
            yield call.node.lineno, f"The SQL for `{call.method}()` is built from values."


def _py_command(facts: _PythonFacts) -> _Hits:
    always = {"os.system", "os.popen", "subprocess.getoutput", "subprocess.getstatusoutput"}
    for call in facts.calls:
        command = call.argument() or call.keyword("args")
        shell = call.keyword("shell")
        with_shell = call.name.startswith("subprocess.") and isinstance(shell, ast.Constant) and shell.value is True
        if command is None or not (call.name in always or with_shell):
            continue
        if _changes(command, facts, call.scope, call.node.lineno):
            yield call.node.lineno, f"`{call.name}()` runs a shell command that is built from values."


_PICKLES = frozenset(
    f"{module}.{name}" for module in ("pickle", "cPickle", "dill", "cloudpickle", "marshal") for name in ("load", "loads", "Unpickler")
) | {"shelve.open", "joblib.load", "yaml.unsafe_load", "yaml.unsafe_load_all"}


def _py_deserialize(facts: _PythonFacts) -> _Hits:
    for call in facts.calls:
        unsafe = call.name in _PICKLES
        if call.name in {"yaml.load", "yaml.load_all"}:
            loader = call.keyword("Loader") or call.argument(1)
            unsafe = loader is None or "Safe" not in _dotted(loader)
        if unsafe:
            yield call.node.lineno, f"`{call.name}()` can run code that is hidden in the data."


def _py_hash(facts: _PythonFacts) -> _Hits:
    for call in facts.calls:
        flag = call.keyword("usedforsecurity")
        if isinstance(flag, ast.Constant) and flag.value is False:
            continue
        name = call.name.partition("hashlib.")[2] if call.name.startswith("hashlib.") else ""
        if name == "new":
            name = (_constant_text(call.argument()) or "").lower()
        if name in _WEAK_HASHES:
            yield call.node.lineno, f"{name.upper()} is broken and not safe for security."


def _py_random(facts: _PythonFacts) -> _Hits:
    weak = {f"random.{name}" for name in ("random", "randint", "randrange", "choice", "choices", "sample", "getrandbits", "uniform", "randbytes")}
    lines = {}
    calls = {id(call.node): call for call in facts.calls if call.name in weak}
    if not calls:
        return
    for name, value, _, _ in facts.values:
        if _needs_secure_random(name):
            for node in ast.walk(value):
                if id(node) in calls:
                    lines[calls[id(node)].node.lineno] = name
    for call in calls.values():
        if _needs_secure_random(call.function):
            lines.setdefault(call.node.lineno, call.function)
    for line, name in lines.items():
        yield line, f"`{name}` comes from `random`, so its value can be guessed."


_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "request", "stream", "urlopen"})


def _py_tls(facts: _PythonFacts) -> _Hits:
    for call in facts.calls:
        if call.name in {"ssl._create_unverified_context", "ssl._create_stdlib_context"}:
            yield call.node.lineno, f"`{call.name}()` doesn't check certificates."
        verify = call.keyword("verify")
        if (
            isinstance(verify, ast.Constant)
            and verify.value is False
            and call.method in _HTTP_METHODS | {"Client", "AsyncClient"}
        ):
            yield call.node.lineno, "`verify=False` turns off the certificate check."
    for name, value, line, _ in facts.values:
        if name == "check_hostname" and isinstance(value, ast.Constant) and value.value is False:
            yield line, "`check_hostname = False` accepts certificates of other servers."
        if name in {"verify_mode", "cert_reqs"} and _dotted(value).endswith("CERT_NONE"):
            yield line, "`CERT_NONE` turns off the certificate check."


def _py_http(facts: _PythonFacts) -> _Hits:
    for call in facts.calls:
        if call.method not in _HTTP_METHODS or not call.name.startswith(("requests.", "httpx.", "urllib.")):
            continue
        for node in [*call.node.args[:2], *(item.value for item in call.node.keywords if item.arg == "url")]:
            if isinstance(node, ast.Name):
                node = facts.value_of(node.id, call.scope, call.node.lineno) or node
            first = node.values[0] if isinstance(node, ast.JoinedStr) and node.values else node
            while isinstance(first, ast.BinOp):
                first = first.left
            if _is_open_http(_constant_text(first) or ""):
                yield call.node.lineno, f"`{call.name}()` sends data over unencrypted HTTP."
                break


def _py_secret(facts: _PythonFacts) -> _Hits:
    for name, value, line, _ in facts.values:
        text = _constant_text(value)
        if text is not None and _is_secret_name(name) and _is_real_secret(name, text):
            yield line, f"`{name}` has a secret written in the code."
    for text, line in facts.strings:
        if _has_password_in_url(text):
            yield line, "This address has a password written in the code."


def _py_debug(facts: _PythonFacts) -> _Hits:
    for call in facts.calls:
        debug = call.keyword("debug")
        if call.method == "run" and isinstance(debug, ast.Constant) and debug.value is True:
            yield call.node.lineno, f"`{call.name}()` starts the app in debug mode."
    for name, value, line, scope in facts.values:
        if name == "DEBUG" and scope == 0 and isinstance(value, ast.Constant) and value.value is True:
            yield line, "`DEBUG` is switched on."


def _py_xss(facts: _PythonFacts) -> _Hits:
    for call in facts.calls:
        if call.name in {"django.utils.safestring.mark_safe", "markupsafe.Markup", "flask.Markup"}:
            value = call.argument()
            if value is not None and _changes(value, facts, call.scope, call.node.lineno):
                yield call.node.lineno, f"`{call.method}()` puts a value into the page without escaping it."


def _py_csrf(facts: _PythonFacts) -> _Hits:
    names = [*facts.decorators, *((call.name, call.node.lineno) for call in facts.calls)]
    for name, line in names:
        if name.rpartition(".")[2] == "csrf_exempt":
            yield line, "`csrf_exempt` turns off the protection against forged requests."


def _py_temp_file(facts: _PythonFacts) -> _Hits:
    for call in facts.calls:
        if call.name == "tempfile.mktemp":
            yield call.node.lineno, "Another program can create the file of `tempfile.mktemp()` first."


def _py_logged(matches: Callable[[str], bool]) -> Callable[[_PythonFacts], _Hits]:
    def find(facts: _PythonFacts) -> _Hits:
        for call in facts.calls:
            owner = call.name.rpartition(".")[0].lower()
            if call.name == "print" or (call.method in _LOG_METHODS and "log" in owner):
                for argument in [*call.node.args, *(item.value for item in call.node.keywords)]:
                    for name in _read_names(argument):
                        if matches(name):
                            yield call.node.lineno, f"`{name}` is written to the log."

    return find


# JavaScript and TypeScript


@dataclass(frozen=True)
class _ScriptCall:
    name: str
    line: int
    position: int
    arguments: tuple[tuple[Token, ...], ...]

    @property
    def method(self) -> str:
        return self.name.rpartition(".")[2]


@dataclass
class _ScriptFacts:
    tokens: list[Token]
    calls: list[_ScriptCall] = field(default_factory=list)
    # Name, value, line, position.
    values: list[tuple[str, tuple[Token, ...], int, int]] = field(default_factory=list)
    assigned: dict[str, list[tuple[int, tuple[Token, ...]]]] = field(default_factory=dict)

    def value_of(self, name: str, position: int) -> tuple[Token, ...]:
        """The value that ``name`` got last before ``position``."""
        items = self.assigned.get(name, [])
        index = bisect_left(items, position, key=lambda item: item[0])
        return items[index - 1][1] if index else ()


def _expressions(tokens: list[Token], start: int, single: bool) -> tuple[tuple[Token, ...], ...]:
    """Read the arguments after ``(``, or one value after ``=`` or ``:``."""
    parts: list[list[Token]] = [[]]
    depth = 0
    for token in tokens[start:start + _MAX_EXPRESSION_TOKENS]:
        mark = token.value if token.kind == "punctuator" else ""
        if depth == 0 and (mark in {")", "]", "}", ";"} or (single and mark == ",")):
            break
        if single and depth == 0 and parts[0] and token.line > parts[0][-1].line:
            # A new line ends the value, unless an operator continues it.
            if parts[0][-1].kind != "punctuator" and token.kind != "punctuator":
                break
        if mark in {"(", "[", "{"}:
            depth += 1
        elif mark in {")", "]", "}"}:
            depth -= 1
        elif mark == "," and depth == 0:
            parts.append([])
            continue
        parts[-1].append(token)
    return tuple(tuple(part) for part in parts)


def _script_facts(code: str) -> _ScriptFacts:
    tokens = [token for token in tokenize(code) if token.kind != "comment"]
    facts = _ScriptFacts(tokens)
    for position, token in enumerate(tokens):
        previous = tokens[position - 1] if position else None
        if token.kind != "punctuator" or previous is None:
            continue
        if token.value in {"=", ":", "+="} and previous.kind in {"identifier", "string", "keyword"}:
            value = _expressions(tokens, position + 1, single=True)[0]
            name = previous.value.strip("'\"")
            facts.values.append((name, value, previous.line, position))
            if token.value == "=":
                facts.assigned.setdefault(name, []).append((position, value))
        elif token.value == "(" and previous.kind in {"identifier", "keyword"}:
            start = position - 1
            parts = [previous.value]
            while start >= 2 and tokens[start - 1].value in {".", "?."} and len(parts) < 20:
                owner = tokens[start - 2]
                parts.append(owner.value if owner.kind in {"identifier", "keyword"} else "()")
                start -= 2
            if start and tokens[start - 1].value == "function":
                continue
            name = ".".join(reversed(parts))
            if start and tokens[start - 1].value == "new":
                name = f"new {name}"
            facts.calls.append(_ScriptCall(name, token.line, position, _expressions(tokens, position + 1, single=False)))
    return facts


_INTERPOLATION = re.compile(r"\$\{([^{}]*)\}")


def _script_text(token: Token) -> str:
    return token.value[1:-1] if token.kind in {"string", "template"} else ""


def _script_fixed(value: Sequence[Token]) -> bool:
    """True if a value is only fixed text, constants and safe calls."""
    if any(token.kind == "identifier" and re.search("sanitize|escape|quote", token.value, re.I) for token in value):
        return True
    for token in value:
        if token.kind == "identifier" and not token.value.isupper():
            return False
        if token.kind == "template":
            parts = [part.strip() for part in _INTERPOLATION.findall(token.value)]
            if token.value.count("${") != len(parts):
                return False
            if any(not (part.isupper() or "placeholder" in part.lower()) for part in parts):
                return False
    return True


def _js_sql(facts: _ScriptFacts) -> _Hits:
    for call in facts.calls:
        if call.method not in _SQL_METHODS or not call.arguments[0]:
            continue
        query = call.arguments[0]
        if len(query) == 1 and query[0].kind == "identifier":
            query = facts.value_of(query[0].value, call.position)
        # ``sql`...``` tags separate the values from the query.
        tagged = any(first.kind == "identifier" and second.kind == "template" for first, second in zip(query, query[1:]))
        if not tagged and _SQL.search(" ".join(map(_script_text, query))[:_MAX_SQL_LENGTH]) and not _script_fixed(query):
            yield call.line, f"The SQL for `{call.method}()` is built from values."


def _js_command(facts: _ScriptFacts) -> _Hits:
    if not any(token.kind == "string" and _script_text(token) in {"child_process", "node:child_process"} for token in facts.tokens):
        return
    for call in facts.calls:
        owner = call.name.rpartition(".")[0]
        if call.method in {"exec", "execSync"} and owner in {"", "child_process", "childProcess", "cp"}:
            if not _script_fixed(call.arguments[0]):
                yield call.line, f"`{call.name}()` runs a shell command that is built from values."


def _js_code(facts: _ScriptFacts) -> _Hits:
    for call in facts.calls:
        if call.name in {"eval", "window.eval", "globalThis.eval", "new Function"} and call.arguments[0]:
            if not all(_script_fixed(argument) for argument in call.arguments):
                yield call.line, f"`{call.name}()` runs text as code."


def _js_hash(facts: _ScriptFacts) -> _Hits:
    for call in facts.calls:
        first = call.arguments[0]
        if call.method in {"createHash", "createHmac"} and first and _script_text(first[0]).lower() in _WEAK_HASHES:
            yield call.line, f"{_script_text(first[0]).upper()} is broken and not safe for security."


def _js_random(facts: _ScriptFacts) -> _Hits:
    for name, value, line, _ in facts.values:
        if _needs_secure_random(name):
            names = [token.value for token in value]
            if any(names[i:i + 3] == ["Math", ".", "random"] for i in range(len(names))):
                yield line, f"`{name}` comes from `Math.random()`, so its value can be guessed."


def _js_tls(facts: _ScriptFacts) -> _Hits:
    for name, value, line, _ in facts.values:
        if name == "rejectUnauthorized" and value and value[0].value == "false":
            yield line, "`rejectUnauthorized: false` turns off the certificate check."
        if name == "NODE_TLS_REJECT_UNAUTHORIZED" and value and value[0].value.strip("'\"") == "0":
            yield line, "`NODE_TLS_REJECT_UNAUTHORIZED` turns off the certificate check."


def _js_http(facts: _ScriptFacts) -> _Hits:
    for call in facts.calls:
        if call.name in {"fetch", "window.fetch", "axios"} or call.name.startswith(("axios.", "http.")):
            first = call.arguments[0]
            if len(first) == 1 and first[0].kind == "identifier":
                first = facts.value_of(first[0].value, call.position)
            if first and _is_open_http(_script_text(first[0])):
                yield call.line, f"`{call.name}()` sends data over unencrypted HTTP."


def _js_secret(facts: _ScriptFacts) -> _Hits:
    for name, value, line, _ in facts.values:
        if len(value) == 1 and value[0].kind in {"string", "template"} and "${" not in value[0].value:
            if _is_secret_name(name) and _is_real_secret(name, _script_text(value[0])):
                yield line, f"`{name}` has a secret written in the code."
    for token in facts.tokens:
        if token.kind in {"string", "template"} and _has_password_in_url(_script_text(token)):
            yield token.line, "This address has a password written in the code."


def _js_xss(facts: _ScriptFacts) -> _Hits:
    for name, value, line, _ in facts.values:
        if name in {"innerHTML", "outerHTML", "__html"} and value and not _script_fixed(value):
            yield line, f"`{name}` puts a value into the page without escaping it."
    for call in facts.calls:
        if call.name in {"document.write", "document.writeln"} or call.method == "insertAdjacentHTML":
            if not _script_fixed(call.arguments[-1]):
                yield call.line, f"`{call.name}()` puts a value into the page without escaping it."


def _script_names(value: Sequence[Token]) -> Iterator[str]:
    """Names whose value an argument uses directly, so not ``mask(password)``."""
    depth = 0
    for position, token in enumerate(value):
        following = value[position + 1].value if position + 1 < len(value) else ""
        if depth == 0 and token.kind == "identifier" and following not in {".", "?.", "(", ":"}:
            yield token.value
        if depth == 0 and token.kind == "template":
            for part in _INTERPOLATION.findall(token.value):
                if re.fullmatch(r"[\w$.?]+", part.strip()):
                    yield re.split(r"[.?]", part.strip())[-1]
        if token.value == "(":
            depth += 1
        elif token.value == ")":
            depth -= 1


def _js_logged(matches: Callable[[str], bool]) -> Callable[[_ScriptFacts], _Hits]:
    def find(facts: _ScriptFacts) -> _Hits:
        for call in facts.calls:
            owner = call.name.rpartition(".")[0].lower()
            if call.method in _LOG_METHODS and (owner.endswith("console") or "log" in owner):
                for argument in call.arguments:
                    for name in _script_names(argument):
                        if matches(name):
                            yield call.line, f"`{name}` is written to the log."

    return find


# Card numbers, in every language

_DIGITS = re.compile(r"(?<![\w.-])\d(?:[ -]?\d){12,18}(?![\w-]|\.\d)")
_CARD_START = re.compile(r"(?:4(?:\d{12}|\d{15}|\d{18})|5[1-5]\d{14}|2[2-7]\d{14}|3[47]\d{13}|35\d{14}|6(?:011|5\d\d)\d{12})")
# Numbers that payment providers publish for tests. They belong to nobody.
TEST_CARD_NUMBERS = frozenset(
    {
        "4242424242424242", "4111111111111111", "4012888888881881", "4000056655665556", "4222222222222",
        "5555555555554444", "5105105105105100", "2223003122003222", "378282246310005", "371449635398431",
        "6011111111111117", "6011000990139424", "3530111333300000", "3566002020360505",
    }
)


def _passes_luhn(number: str) -> bool:
    total = 0
    for position, digit in enumerate(reversed(number)):
        value = int(digit) * (2 if position % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def _card_numbers(ctx: AnalysisContext, test_numbers: bool) -> _Hits:
    for line, text in enumerate(ctx.lines, start=1):
        for match in _DIGITS.finditer(text):
            number = re.sub(r"\D", "", match.group())
            if (number in TEST_CARD_NUMBERS) is test_numbers and _CARD_START.fullmatch(number) and _passes_luhn(number):
                kind = "test card number" if test_numbers else "card number"
                yield line, f"This looks like a {kind} that ends in {number[-4:]}."


# The rules


class _Reader:
    """Reads each file once, although many rules need it."""

    def __init__(self) -> None:
        self._last: Optional[tuple[AnalysisContext, object]] = None

    def read(self, ctx: AnalysisContext) -> Optional[object]:
        last = self._last
        if last is not None and last[0] is ctx:
            return last[1]
        facts: Optional[object] = None
        if ctx.language in SCRIPT:
            facts = _script_facts(ctx.code)
        elif ctx.tree is not None:
            facts = _python_facts(ctx.tree)
        self._last = (ctx, facts)
        return facts


def create_security_rules() -> list[AnalyzerRule]:
    """Build the security rules. Use the result for one request or thread at a time."""
    reader = _Reader()

    def rule(
        name: str,
        title: str,
        severity: Severity,
        suggestion: str,
        python: Optional[Callable[[_PythonFacts], _Hits]] = None,
        script: Optional[Callable[[_ScriptFacts], _Hits]] = None,
    ) -> AnalyzerRule:
        def check(ctx: AnalysisContext, rule: AnalyzerRule) -> list[Finding]:
            facts = reader.read(ctx)
            find = python if ctx.language == "python" else script
            if facts is None or find is None:
                return []
            return [rule.finding(message, line=line) for line, message in sorted(set(find(facts)))]

        return AnalyzerRule(
            rule_id=f"security.{name}",
            name=title,
            description=title + ".",
            languages=(PYTHON if python else frozenset()) | (SCRIPT if script else frozenset()),
            severity=severity,
            check=check,
            default_suggestion=suggestion,
        )

    def card_rule(name: str, title: str, severity: Severity, suggestion: str, test_numbers: bool) -> AnalyzerRule:
        def check(ctx: AnalysisContext, rule: AnalyzerRule) -> list[Finding]:
            hits = sorted(set(_card_numbers(ctx, test_numbers)))
            return [rule.finding(message, line=line) for line, message in hits]

        return AnalyzerRule(f"security.{name}", title, title + ".", frozenset({"*"}), severity, check, suggestion)

    return [
        rule("sql-injection", "SQL built from values", "error",
             "Pass the values as query parameters.", _py_sql, _js_sql),
        rule("command-injection", "Shell command built from values", "error",
             "Pass the program and its arguments as a list, without a shell.", _py_command, _js_command),
        rule("code-injection", "Text run as code", "error",
             "Parse the data instead, for example with `JSON.parse()`.", script=_js_code),
        rule("unsafe-deserialization", "Unsafe loading of data", "warning",
             "Use JSON or `yaml.safe_load()` for data from outside.", _py_deserialize),
        rule("cross-site-scripting", "Unescaped value in a page", "warning",
             "Let the template escape the value, use `textContent`, or sanitize the HTML.", _py_xss, _js_xss),
        rule("csrf-disabled", "Protection against forged requests is off", "warning",
             "Keep the CSRF check, or verify a signature in the view.", _py_csrf),
        rule("hardcoded-secret", "Secret in the code", "error",
             "Read it from the environment or a secret store, and replace the exposed one.", _py_secret, _js_secret),
        rule("secret-in-log", "Secret in the log", "error",
             "Remove it from the log message.", _py_logged(_is_secret_name), _js_logged(_is_secret_name)),
        rule("card-data-in-log", "Card data in the log", "error",
             "Remove it, or log only the last four digits.", _py_logged(_is_card_name), _js_logged(_is_card_name)),
        rule("tls-check-disabled", "Certificate check is off", "error",
             "Keep the check on, and add your own certificate authority if you need one.", _py_tls, _js_tls),
        rule("unencrypted-http", "Unencrypted HTTP request", "warning", "Use `https://`.", _py_http, _js_http),
        rule("weak-hash", "Weak hash function", "warning",
             "Use SHA-256, or a password hash such as Argon2 or bcrypt for passwords.", _py_hash, _js_hash),
        rule("predictable-random", "Predictable random value", "warning",
             "Use `secrets` in Python or `crypto.randomUUID()` in JavaScript.", _py_random, _js_random),
        rule("debug-mode", "Debug mode is on", "warning",
             "Turn it on only for development, for example with an environment variable.", _py_debug),
        rule("insecure-temp-file", "Insecure temporary file", "warning",
             "Use `tempfile.NamedTemporaryFile()` or `tempfile.mkstemp()`.", _py_temp_file),
        card_rule("card-number", "Card number in the code", "error",
                  "Remove the number and use a published test number.", False),
        card_rule("test-card-number", "Test card number in the code", "info",
                  "Make sure that it isn't part of the production system.", True),
    ]
