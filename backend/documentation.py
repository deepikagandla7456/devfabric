"""Write Markdown documentation from the code and comments of a project.

Three documents are made: an API reference, an architecture page and the start
of a user guide. Everything in them is taken from the files. If a function has
no description, the reference says so and lists it as a gap. Nothing is made up.

The files are parsed, not run.
"""

from __future__ import annotations

import ast
import inspect
import json
import posixpath
import re
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from backend.architecture import Architecture, SourceFile, language_of, map_architecture
from backend.js_parser import Token, tokenize

Kind = Literal["function", "class", "method", "type", "constant"]

_TEST_FILE = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$|\.(test|spec)\.[cm]?[jt]sx?$")
# Files that aren't code but tell how a project is installed and started.
_PROJECT_FILES = frozenset({"package.json", "pyproject.toml", "requirements.txt"})
# Types and the head of a class are shorter than this. Otherwise, the code is broken.
_MAX_TOKENS = 300
_SECRET = re.compile(r"key|secret|token|passw|credential|dsn|_url$|_uri$", re.IGNORECASE)


@dataclass(frozen=True)
class Gap:
    """Something public without a description."""

    path: str
    line: int
    kind: Kind
    name: str


@dataclass(frozen=True)
class Document:
    path: str
    title: str
    content: str


@dataclass(frozen=True)
class SkippedFile:
    path: str
    reason: str


@dataclass(frozen=True)
class Documentation:
    documents: tuple[Document, ...]
    gaps: tuple[Gap, ...]
    # Public functions, classes, methods, types and constants
    total: int
    documented: int
    skipped: tuple[SkippedFile, ...]


@dataclass
class _Comment:
    """A docstring or JSDoc comment, split into its parts."""

    text: str = ""
    parameters: dict[str, str] = field(default_factory=dict)
    types: dict[str, str] = field(default_factory=dict)
    returns: str = ""
    return_type: str = ""
    raises: list[tuple[str, str]] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)
    deprecated: str | None = None
    internal: bool = False


@dataclass(frozen=True)
class _Parameter:
    name: str
    type: str = ""
    default: str = ""


@dataclass
class _Symbol:
    kind: Kind
    name: str
    line: int
    # The declaration, as it is shown in the reference
    code: str
    comment: _Comment
    parameters: list[_Parameter] = field(default_factory=list)
    return_type: str = ""
    # Attributes of a class: name, type, default
    fields: list[_Parameter] = field(default_factory=list)
    members: list[_Symbol] = field(default_factory=list)


@dataclass(frozen=True)
class _Route:
    method: str
    path: str
    handler: str
    summary: str
    line: int


@dataclass(frozen=True)
class _Option:
    names: str
    help: str
    default: str
    required: bool


@dataclass(frozen=True)
class _Setting:
    name: str
    default: str
    path: str
    line: int


@dataclass
class _File:
    path: str
    language: str
    purpose: str = ""
    symbols: list[_Symbol] = field(default_factory=list)
    routes: list[_Route] = field(default_factory=list)
    options: list[_Option] = field(default_factory=list)
    settings: list[_Setting] = field(default_factory=list)
    is_program: bool = False
    uses_package_imports: bool = False


# Docstrings

_SECTIONS = {
    "args": "parameters", "arguments": "parameters", "parameters": "parameters", "params": "parameters",
    "other parameters": "parameters", "keyword args": "parameters", "keyword arguments": "parameters",
    "returns": "returns", "return": "returns", "yields": "returns",
    "raises": "raises", "throws": "raises",
    "example": "examples", "examples": "examples",
}


def _entries(lines: Sequence[str]) -> Iterator[tuple[str, str]]:
    """The entries of a section. Lines that are indented more continue an entry."""
    head, rest = "", []
    for line in lines:
        if line and not line[0].isspace():
            if head:
                yield head, " ".join(rest).strip()
            head, rest = line.strip(), []
        elif line.strip():
            rest.append(line.strip())
    if head:
        yield head, " ".join(rest).strip()


def _add_section(comment: _Comment, kind: str, lines: list[str], numpy: bool) -> None:
    body = inspect.cleandoc("\n".join(["", *lines]))
    entries = list(_entries(body.splitlines()))
    if kind == "examples":
        comment.examples.append(body)
    elif kind == "returns":
        if numpy and entries:
            comment.return_type, comment.returns = entries[0][0].rpartition(":")[2].strip(), entries[0][1]
        else:
            match = re.match(r"([\w.\[\], |]+):\s+(.*)", body, re.DOTALL)
            comment.return_type, comment.returns = (match[1], match[2]) if match else ("", body)
            comment.returns = " ".join(comment.returns.split())
    else:
        for head, rest in entries:
            if numpy:
                name, _, kind_of = (part.strip() for part in head.partition(":"))
            else:
                match = re.match(r"([*\w., ]+?)\s*(?:\(([^()]*(?:\([^()]*\))?[^()]*)\))?\s*:\s*(.*)", head[:500])
                if not match:
                    continue
                name, kind_of, rest = match[1], match[2] or "", f"{match[3]} {rest}".strip()
            if kind == "raises":
                comment.raises.append((name, rest))
                continue
            for item in name.split(","):
                comment.parameters[item.strip().lstrip("*")] = rest
                comment.types[item.strip().lstrip("*")] = kind_of.removesuffix(", optional")


def _read_docstring(docstring: str | None) -> _Comment:
    """Read the Google, NumPy and Sphinx styles."""
    comment = _Comment()
    lines = inspect.cleandoc(docstring or "").splitlines()
    text: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        google = re.fullmatch(r"([A-Za-z ]+):", line)
        numpy = index + 1 < len(lines) and re.fullmatch(r"-{3,}", lines[index + 1].strip()) is not None
        kind = _SECTIONS.get((google[1] if google else line.strip()).lower()) if google or numpy else None
        sphinx = re.match(r":(param|parameter|arg|returns?|rtype|raises?|type)\b\s*([^:]*):\s*(.*)", line)
        if kind:
            start = index + (1 if google else 2)
            end = start
            while end < len(lines):
                # Below a first line, cleandoc has removed the indentation of the section.
                if google and (not lines[end] if index == 0 else lines[end] and not lines[end][0].isspace()):
                    break
                if numpy and end + 1 < len(lines) and re.fullmatch(r"-{3,}", lines[end + 1].strip()):
                    break
                end += 1
            _add_section(comment, kind, lines[start:end], numpy)
            index = end
        elif sphinx:
            tag, name, value = sphinx[1], sphinx[2].strip(), sphinx[3]
            index += 1
            while index < len(lines) and lines[index][:1].isspace():
                value += f" {lines[index].strip()}"
                index += 1
            value = value.strip()
            if tag in ("param", "parameter", "arg") and name:
                *kinds, last = name.split()
                comment.parameters[last.lstrip("*")] = value
                if kinds:
                    comment.types[last.lstrip("*")] = " ".join(kinds)
            elif tag == "type":
                comment.types[name] = value
            elif tag == "rtype":
                comment.return_type = value
            elif tag.startswith("return"):
                comment.returns = value
            else:
                comment.raises.append((name, value))
        else:
            text.append(line)
            index += 1
    comment.text = "\n".join(text).strip()
    return comment


def _read_jsdoc(raw: str | None) -> _Comment:
    comment = _Comment()
    if not raw:
        return comment
    if raw.startswith("/*"):
        lines = [re.sub(r"^\s*\*(?!/) ?", "", line) for line in raw[2:].removesuffix("*/").lstrip("*").splitlines()]
    else:
        lines = [re.sub(r"^\s*//+ ?", "", line) for line in raw.splitlines()]
    blocks = re.split(r"\n(?=[ \t]*@\w)", "\n".join(lines).strip())
    if not blocks[0].lstrip().startswith("@"):
        comment.text = inspect.cleandoc(blocks.pop(0)).strip()
    for block in blocks:
        match = re.match(r"\s*@(\w+)\s*(.*)", block, re.DOTALL)
        if not match:
            continue
        tag, value = match[1].lower(), match[2].strip()
        kind = ""
        if value.startswith("{"):
            depth = 0
            for position, character in enumerate(value):
                depth += {"{": 1, "}": -1}.get(character, 0)
                if not depth:
                    kind, value = value[1:position].strip(), value[position + 1 :].strip()
                    break
        if tag in ("param", "arg", "argument"):
            found = re.match(r"(\[[^\]]*\]|[\w$.]+)\s*(?:-\s*)?(.*)", value, re.DOTALL)
            if found:
                name = found[1].strip("[]").partition("=")[0].strip()
                comment.parameters[name] = " ".join(found[2].split())
                comment.types[name] = kind
        elif tag in ("returns", "return"):
            comment.returns, comment.return_type = " ".join(value.lstrip("- ").split()), kind
        elif tag in ("throws", "exception"):
            comment.raises.append((kind or "Error", " ".join(value.split())))
        elif tag == "example":
            comment.examples.append(value)
        elif tag == "deprecated":
            comment.deprecated = " ".join(value.split())
        elif tag in ("private", "internal", "ignore", "hidden"):
            comment.internal = True
        elif tag in ("file", "fileoverview", "overview", "description", "module"):
            comment.text = f"{comment.text}\n\n{value}".strip()
    return comment


# Python


def _dotted(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _literal(node: ast.AST | None) -> str:
    """A constant as text. Other values are only known when the program runs."""
    if isinstance(node, ast.Constant) and node.value is not None:
        return str(node.value)
    return ""


class _PythonFile:
    def __init__(self, path: str, code: str) -> None:
        self.file = _File(path, "python")
        self.tree = ast.parse(code)

    def read(self) -> _File:
        comment = _read_docstring(ast.get_docstring(self.tree))
        self.file.purpose = comment.text
        exported = self._exported_names()
        for node in self.tree.body:
            name = getattr(node, "name", "")
            if not name or (name not in exported if exported is not None else name.startswith("_")):
                continue
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.file.symbols.append(self._function(node, "function"))
            elif isinstance(node, ast.ClassDef):
                self.file.symbols.append(self._class(node))
        for node in ast.walk(self.tree):
            self._usage(node)
        self.file.settings.sort(key=lambda item: item.line)
        return self.file

    def _exported_names(self) -> set[str] | None:
        for node in self.tree.body:
            if (
                isinstance(node, ast.Assign)
                and isinstance(node.value, (ast.List, ast.Tuple))
                and any(_dotted(target) == "__all__" for target in node.targets)
            ):
                return {_literal(item) for item in node.value.elts}
        return None

    @staticmethod
    def _parameters(arguments: ast.arguments, skip_first: bool) -> list[_Parameter]:
        def make(argument: ast.arg, default: ast.expr | None = None, stars: str = "") -> _Parameter:
            return _Parameter(
                stars + argument.arg,
                ast.unparse(argument.annotation) if argument.annotation else "",
                ast.unparse(default) if default is not None else "",
            )

        positional = [*arguments.posonlyargs, *arguments.args]
        missing: list[ast.expr | None] = [None] * (len(positional) - len(arguments.defaults))
        result = [make(item, default) for item, default in zip(positional, [*missing, *arguments.defaults])]
        if skip_first:
            result = result[1:]
        if arguments.vararg:
            result.append(make(arguments.vararg, stars="*"))
        elif arguments.kwonlyargs:
            result.append(_Parameter("*"))
        result += [make(item, default) for item, default in zip(arguments.kwonlyargs, arguments.kw_defaults)]
        if arguments.kwarg:
            result.append(make(arguments.kwarg, stars="**"))
        return result

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, kind: Kind) -> _Symbol:
        decorators = {_dotted(item) for item in node.decorator_list}
        bound = kind == "method" and "staticmethod" not in decorators
        parameters = self._parameters(node.args, bound)
        returns = ast.unparse(node.returns) if node.returns else ""
        prefix = "async " if isinstance(node, ast.AsyncFunctionDef) else ""
        marks = "".join(f"@{name}\n" for name in ("staticmethod", "classmethod") if name in decorators)
        code = f"{marks}{prefix}def {node.name}({_signature(parameters)}){f' -> {returns}' if returns else ''}"
        return _Symbol(
            kind, node.name, node.lineno, code, _read_docstring(ast.get_docstring(node)), parameters, returns
        )

    def _class(self, node: ast.ClassDef) -> _Symbol:
        bases = ", ".join(ast.unparse(item) for item in node.bases)
        code = f"class {node.name}({bases})" if bases else f"class {node.name}"
        symbol = _Symbol("class", node.name, node.lineno, code, _read_docstring(ast.get_docstring(node)))
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                if not item.target.id.startswith("_"):
                    default = ast.unparse(item.value) if item.value is not None else ""
                    symbol.fields.append(_Parameter(item.target.id, ast.unparse(item.annotation), default))
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                decorators = {_dotted(entry).rpartition(".")[2] for entry in item.decorator_list}
                if item.name == "__init__":
                    symbol.parameters = self._parameters(item.args, True)
                    own = _read_docstring(ast.get_docstring(item))
                    symbol.comment.parameters = {**own.parameters, **symbol.comment.parameters}
                    symbol.comment.text = symbol.comment.text or own.text
                elif item.name.startswith("_") or decorators & {"setter", "deleter", "overload"}:
                    continue
                elif decorators & {"property", "cached_property"}:
                    returns = ast.unparse(item.returns) if item.returns else ""
                    summary = _first_sentence(_read_docstring(ast.get_docstring(item)).text)
                    symbol.fields.append(_Parameter(item.name, returns))
                    symbol.comment.parameters.setdefault(item.name, summary)
                else:
                    symbol.members.append(self._function(item, "method"))
        return symbol

    def _usage(self, node: ast.AST) -> None:
        if isinstance(node, ast.ImportFrom) and node.level:
            self.file.uses_package_imports = True
        elif isinstance(node, ast.If):
            test = node.test
            if isinstance(test, ast.Compare) and _dotted(test.left) == "__name__":
                self.file.is_program = self.file.is_program or _literal(test.comparators[0]) == "__main__"
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call):
                    self._decorated(node, decorator)
        elif isinstance(node, ast.Subscript) and _dotted(node.value) in ("os.environ", "environ"):
            self._setting(node.slice, None, node.lineno)
        elif isinstance(node, ast.Call) and node.args:
            name = _dotted(node.func)
            if name in ("os.getenv", "getenv", "os.environ.get", "environ.get"):
                self._setting(node.args[0], node.args[1] if len(node.args) > 1 else None, node.lineno)
            elif name.endswith(".add_argument"):
                self._option(node)

    def _setting(self, name: ast.AST, default: ast.AST | None, line: int) -> None:
        if _literal(name):
            self.file.settings.append(_Setting(_literal(name), _literal(default), self.file.path, line))

    def _option(self, node: ast.Call) -> None:
        names = [_literal(item) for item in node.args]
        options = {item.arg: item.value for item in node.keywords}
        if all(names):
            self.file.options.append(
                _Option(
                    ", ".join(names),
                    _literal(options.get("help")),
                    _literal(options.get("default")),
                    _literal(options.get("required")) == "True"
                    or (not names[0].startswith("-") and _literal(options.get("nargs")) not in ("*", "?")),
                )
            )

    def _decorated(self, node: ast.FunctionDef | ast.AsyncFunctionDef, decorator: ast.Call) -> None:
        name = _dotted(decorator.func)
        method = name.rpartition(".")[2]
        first = _literal(decorator.args[0]) if decorator.args else ""
        if name in ("click.option", "click.argument"):
            self._option(decorator)
        elif first.startswith("/") and "." in name:
            methods = [method.upper()] if method in ("get", "post", "put", "patch", "delete", "websocket") else []
            if method in ("route", "api_route"):
                listed = next((item.value for item in decorator.keywords if item.arg == "methods"), None)
                methods = [_literal(item) for item in listed.elts] if isinstance(listed, (ast.List, ast.Tuple)) else ["GET"]
            summary = _first_sentence(_read_docstring(ast.get_docstring(node)).text)
            for entry in filter(None, methods):
                self.file.routes.append(_Route(entry, first, node.name, summary, node.lineno))


def _signature(parameters: Sequence[_Parameter]) -> str:
    parts = []
    for item in parameters:
        text = f"{item.name}: {item.type}" if item.type else item.name
        if item.default:
            text += f" = {item.default}" if item.type else f"={item.default}"
        parts.append(text)
    line = ", ".join(parts)
    return line if len(line) <= 80 else "\n" + "".join(f"    {part},\n" for part in parts)


# JavaScript and TypeScript


class _ScriptFile:
    _OPEN: ClassVar[dict[str, str]] = {"(": ")", "[": "]", "{": "}"}
    _MODIFIERS = frozenset(
        {"public", "private", "protected", "static", "async", "readonly", "abstract", "override", "declare", "get", "set"}
    )

    def __init__(self, path: str, code: str) -> None:
        self.file = _File(path, language_of(path) or "javascript")
        self.code = code
        self.tokens: list[Token] = []
        self.before: dict[int, str] = {}
        comment: list[Token] = []
        first_comment: list[Token] = []
        for token in tokenize(code):
            if token.kind == "comment":
                if comment and token.value.startswith("//") and comment[-1].value.startswith("//"):
                    comment.append(token)
                else:
                    comment = [token]
                continue
            if comment:
                if not self.tokens:
                    first_comment = comment
                # Only a JSDoc comment right in front of something describes it.
                if comment[0].value.startswith("/**"):
                    self.before[len(self.tokens)] = comment[0].value
                comment = []
            self.tokens.append(token)
        self.ends = self._find_ends()
        self._find_purpose(first_comment)

    def _find_purpose(self, comment: list[Token]) -> None:
        if not comment:
            return
        raw = "\n".join(token.value for token in comment)
        if re.search(r"copyright|licen[sc]e|eslint|@ts-|prettier", raw, re.IGNORECASE):
            return
        gap = self.code[comment[-1].end : self.tokens[0].start] if self.tokens else ""
        about_file = re.search(r"@(file|fileoverview|overview|module)\b", raw)
        # Without a blank line, the comment belongs to the first declaration.
        if about_file or gap.count("\n") > 1 or self._value(0) == "import":
            self.file.purpose = _read_jsdoc(raw).text
            self.before.pop(0, None)

    def _find_ends(self) -> dict[int, int]:
        ends: dict[int, int] = {}
        waiting: list[int] = []
        for index, token in enumerate(self.tokens):
            if token.kind != "punctuator":
                continue
            if token.value in self._OPEN:
                waiting.append(index)
            elif waiting and self._OPEN[self.tokens[waiting[-1]].value] == token.value:
                ends[waiting.pop()] = index
        return ends

    def _value(self, index: int) -> str:
        if not 0 <= index < len(self.tokens) or self.tokens[index].kind in ("string", "template", "regex"):
            return ""
        return self.tokens[index].value

    def _source(self, start: int, end: int) -> str:
        """The code of some tokens in one line."""
        if start >= end:
            return ""
        return " ".join(self.code[self.tokens[start].start : self.tokens[end - 1].end].split())

    def _skip_type_parameters(self, index: int) -> int:
        if self._value(index) != "<":
            return index
        depth, start = 0, index
        while index < len(self.tokens):
            if index > start + _MAX_TOKENS:
                return start
            depth += {"<": 1, ">": -1, ">>": -2, ">>>": -3}.get(self._value(index), 0)
            index += 1
            if depth <= 0:
                break
        return index

    def read(self) -> _File:
        declared: dict[str, _Symbol] = {}
        exported: set[str] = set()
        index = 0
        while index < len(self.tokens):
            start = index
            is_export = self._value(index) == "export"
            if is_export:
                index += 1
                if self._value(index) == "default":
                    index += 1
                    if re.fullmatch(r"[\w$]+", self._value(index)) and self._value(index + 1) in (";", ""):
                        exported.add(self._value(index))
                if self._value(index) == "{" and self._value(self.ends.get(index, index) + 1) != "from":
                    exported |= self._names_in(index)
            elif self._value(index) == "module" and self._value(index + 2) == "exports" and self._value(index + 3) == "=":
                if self._value(index + 4) == "{":
                    exported |= self._names_in(index + 4)
                else:
                    exported.add(self._value(index + 4))
            symbol = self._declaration(index, _read_jsdoc(self.before.get(start) or self.before.get(index)))
            if symbol:
                declared.setdefault(symbol.name, symbol)
                if is_export:
                    exported.add(symbol.name)
            index = self._next_statement(index)
        self.file.symbols = [item for item in declared.values() if item.name in exported and not item.comment.internal]
        self._settings()
        return self.file

    def _names_in(self, opener: int) -> set[str]:
        """``{ a, b as c, d: e }``: the local names a, b and e."""
        names = set()
        for start, end in self._split(opener):
            index = start + 2 if self._value(start + 1) == ":" else start
            if index < end:
                names.add(self._value(index))
        return names

    def _next_statement(self, index: int) -> int:
        """Skip to the next token that isn't within brackets and starts a statement."""
        while index < len(self.tokens):
            closing = self.ends.get(index)
            value = self._value(index)
            index = (closing if closing is not None else index) + 1
            if value == ";" or index >= len(self.tokens):
                return index
            new_line = self.tokens[index].line > self.tokens[index - 1].line
            if self._value(index) == "export" or (value == "{" and closing is not None and new_line):
                return index
            if new_line and self._value(index) in ("function", "class", "const", "let", "var", "interface", "type", "enum",
                                                   "async", "abstract", "module", "declare"):
                return index
        return index

    def _split(self, opener: int) -> list[tuple[int, int]]:
        """The parts between brackets. Commas in ``Map<string, number>`` don't count."""
        end = self.ends.get(opener)
        if end is None:
            return []
        parts: list[tuple[int, int]] = []
        start = index = opener + 1
        depth = 0
        while index < end:
            value = self._value(index)
            depth = max(0, depth + {"<": 1, ">": -1, ">>": -2}.get(value, 0))
            if value == "," and not depth:
                parts.append((start, index))
                start = index + 1
            index = self.ends.get(index, index) + 1
        if start < end:
            parts.append((start, end))
        return parts

    def _declaration(self, index: int, comment: _Comment) -> _Symbol | None:
        line = self.tokens[index].line if index < len(self.tokens) else 1
        is_async = self._value(index) == "async"
        while self._value(index) in ("async", "abstract", "declare"):
            index += 1
        word, name = self._value(index), self._value(index + 1)
        if word == "function":
            if name == "*":
                index += 1
                name = self._value(index + 1)
            if not re.fullmatch(r"[\w$]+", name):
                return None
            return self._function("function", name, index + 2, line, comment, "async function" if is_async else "function")
        if word == "class" and re.fullmatch(r"[\w$]+", name):
            return self._class(name, index, line, comment)
        if word in ("interface", "enum") or (word == "type" and self._value(self._skip_type_parameters(index + 2)) == "="):
            end = self._next_statement(index)
            text = inspect.cleandoc(self.code[self.tokens[index].start : self.tokens[end - 1].end])
            return _Symbol("type", name, line, text, comment)
        if word in ("const", "let", "var") and re.fullmatch(r"[\w$]+", name):
            value = index + 2
            while value < len(self.tokens) and self._value(value) not in ("=", ";") and value < index + 60:
                value = self.ends.get(value, value) + 1
            if self._value(value) != "=":
                return None
            value += 1
            prefix = "async " if self._value(value) == "async" else ""
            value += bool(prefix)
            opener = self._skip_type_parameters(value)
            if self._value(value) == "function":
                return self._function("function", name, value + 1 + (self._value(value + 1) != "("), line, comment, "function")
            if self._value(opener) == "(" and self._ends_as_arrow(opener):
                return self._function("function", name, value, line, comment, f"{prefix}function")
            return _Symbol("constant", name, line, f"{word} {self._source(index + 1, value - 1 - bool(prefix))}", comment)
        return None

    def _return_type(self, index: int) -> tuple[int, int]:
        """Where the type after ``):`` starts and ends."""
        if self._value(index) != ":":
            return index, index
        start = index = index + 1
        while index < min(len(self.tokens), start + _MAX_TOKENS):
            value = self._value(index)
            if value in ("=>", ";") or (value == "{" and index > start and self._value(index - 1) not in ("|", "&", "<", ",")):
                break
            index = self.ends.get(index, index) + 1
            if self._value(index - 1) == "}" and self._value(index) not in ("|", "&", "[", ">", ","):
                break
        return start, index

    def _ends_as_arrow(self, opener: int) -> bool:
        closing = self.ends.get(opener)
        return closing is not None and self._value(self._return_type(closing + 1)[1]) == "=>"

    def _function(self, kind: Kind, name: str, start: int, line: int, comment: _Comment, word: str) -> _Symbol | None:
        opener = self._skip_type_parameters(start)
        closing = self.ends.get(opener)
        if self._value(opener) != "(" or closing is None:
            return None
        first, last = self._return_type(closing + 1)
        returns = self._source(first, last)
        code = f"{name}{self._source(start, closing + 1)}{f': {returns}' if returns else ''}"
        return _Symbol(
            kind, name, line, f"{word} {code}".strip(), comment, self._parameters(opener), returns or comment.return_type
        )

    def _parameters(self, opener: int) -> list[_Parameter]:
        result = []
        for start, end in self._split(opener):
            while self._value(start) in self._MODIFIERS and start + 1 < end:
                start += 1
            colon = equals = None
            index = start
            while index < end:
                if self._value(index) == ":" and colon is None and equals is None:
                    colon = index
                elif self._value(index) == "=" and equals is None:
                    equals = index
                index = self.ends.get(index, index) + 1
            stop = equals if equals is not None else end
            name = self._source(start, colon if colon is not None else stop)
            kind = self._source(colon + 1, stop) if colon is not None else ""
            result.append(_Parameter(name, kind, self._source(equals + 1, end) if equals is not None else ""))
        return result

    def _class(self, name: str, index: int, line: int, comment: _Comment) -> _Symbol | None:
        opener = index
        while opener < index + _MAX_TOKENS and self._value(opener) != "{":
            opener += 1
        end = self.ends.get(opener)
        if end is None:
            return None
        symbol = _Symbol("class", name, line, self._source(index, opener), comment)
        index = opener + 1
        while index < end:
            start = index
            while self._value(index) == "@":  # A decorator
                index += 2
                while self._value(index) == ".":
                    index += 2
                index = self.ends.get(index, index - 1) + 1 if self._value(index) == "(" else index
            words = set()
            while self._value(index) in self._MODIFIERS and self._value(index + 1) not in ("(", "=", ":", ";", "?"):
                words.add(self._value(index))
                index += 1
            member = self._value(index)
            if member == "*":
                index += 1
                member = self._value(index)
            public = not words & {"private", "protected"} and re.fullmatch(r"(?!_)[\w$]+", member) is not None
            own = _read_jsdoc(self.before.get(start) or self.before.get(index))
            opens = self._skip_type_parameters(index + 1)
            if self._value(opens) == "(":
                prefix = " ".join(word for word in ("static", "async", "get", "set") if word in words)
                method = self._function("method", member, index + 1, self.tokens[index].line, own, prefix)
                if method and member == "constructor":
                    symbol.parameters = method.parameters
                    symbol.comment.parameters = {**own.parameters, **symbol.comment.parameters}
                elif method and public and not own.internal:
                    if "get" in words:
                        symbol.fields.append(_Parameter(member, method.return_type))
                        symbol.comment.parameters.setdefault(member, _first_sentence(own.text))
                    elif "set" not in words:
                        symbol.members.append(method)
                index = self._return_type(self.ends.get(opens, opens) + 1)[1]
                index = self.ends.get(index, index) + 1
                continue
            stop = index + 1
            while stop < end and self._value(stop) != ";":
                if self.tokens[stop].line > self.tokens[stop - 1].line and self._value(stop - 1) not in ("=", ":", "|", "=>"):
                    break
                stop = self.ends.get(stop, stop) + 1
            if public and self._value(index + 1) in (":", "=", "?", ";", "!"):
                colon = index + 1 + (self._value(index + 1) in ("?", "!"))
                equals = next((place for place in range(colon, stop) if self._value(place) == "="), stop)
                kind = self._source(colon + 1, equals) if self._value(colon) == ":" else ""
                symbol.fields.append(_Parameter(member, kind, self._source(equals + 1, stop)))
                symbol.comment.parameters.setdefault(member, _first_sentence(own.text))
            index = max(stop + (self._value(stop) == ";"), index + 1)
        return symbol

    def _settings(self) -> None:
        for index, token in enumerate(self.tokens):
            if token.value != "env" or self._value(index - 1) != ".":
                continue
            owner = self._value(index - 2)
            name = self._value(index + 2)
            if owner not in ("process", "meta") or self._value(index + 1) not in (".", "?."):
                continue
            if re.fullmatch(r"[A-Z_][A-Z0-9_]*", name):
                default = ""
                if self._value(index + 3) in ("||", "??") and index + 4 < len(self.tokens):
                    value = self.tokens[index + 4]
                    default = value.value.strip("'\"") if value.kind in ("string", "number") else ""
                self.file.settings.append(_Setting(name, default, self.file.path, token.line))


# Writing Markdown


def _first_sentence(text: str) -> str:
    paragraph = " ".join(text.partition("\n\n")[0].split())
    match = re.match(r"(.+?[.!?])(?:\s|$)", paragraph)
    return match[1] if match else paragraph


def _code(text: str) -> str:
    """Inline code. Text with backticks needs longer marks."""
    text = " ".join(text.split())
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    marks = "`" * (longest + 1)
    space = " " if longest else ""
    return f"{marks}{space}{text}{space}{marks}"


def _block(text: str, language: str = "") -> str:
    longest = max((len(run) for run in re.findall(r"`{3,}", text)), default=2)
    marks = "`" * max(3, longest + 1)
    return f"{marks}{language}\n{text}\n{marks}"


def _prose(text: str) -> str:
    """Text of a comment. ``<`` can't start HTML, and examples of a Python prompt become code."""
    result: list[str] = []
    prompt: list[str] = []
    fence = False
    for line in [*text.splitlines(), ""]:
        if prompt and not line.strip():
            result.append(_block("\n".join(prompt), "python"))
            prompt = []
        if prompt or (line.lstrip().startswith(">>>") and not fence):
            prompt.append(line)
            continue
        if line.lstrip().startswith("```"):
            fence = not fence
        elif not fence:
            parts = re.split(r"(`[^`]+`)", line)
            line = "".join(part if index % 2 else part.replace("<", "&lt;") for index, part in enumerate(parts))
            line = re.sub(r"^(\s*)#", r"\1\\#", line)
        result.append(line)
    if fence:
        result.append("```")
    return "\n".join(result).strip()


def _cell(text: str) -> str:
    return " ".join(_prose(text).split()).replace("|", "\\|")


def _code_cell(text: str) -> str:
    return _code(text).replace("|", "\\|") if text else ""


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """A table without the columns that are empty in every row."""
    used = [index for index in range(len(head)) if index == 0 or any(row[index] for row in rows)]
    lines = [[head[index] for index in used], ["---"] * len(used), *([row[index] for index in used] for row in rows)]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def _write_symbol(symbol: _Symbol, language: str, level: int) -> list[str]:
    comment = symbol.comment
    parts = [f"{'#' * level} {_code(symbol.name)}", _block(symbol.code, language)]
    if comment.deprecated is not None:
        parts.append(f"**Deprecated.** {_prose(comment.deprecated)}".strip())
    parts.append(_prose(comment.text) if comment.text else "*No description.*")
    rows = []
    for item in symbol.parameters:
        name = item.name.lstrip("*.").rstrip("?")
        if name:
            kind = item.type or comment.types.get(name, "")
            rows.append([_code_cell(item.name), _code_cell(kind), _code_cell(item.default), _cell(comment.parameters.get(name, ""))])
    if any(any(row[1:]) for row in rows):  # Names alone are already in the declaration.
        parts.append(_table(["Parameter", "Type", "Default", "Description"], rows))
    if symbol.fields:
        rows = [
            [_code_cell(item.name), _code_cell(item.type), _code_cell(item.default), _cell(comment.parameters.get(item.name, ""))]
            for item in symbol.fields
        ]
        parts.append(_table(["Attribute", "Type", "Default", "Description"], rows))
    returns = symbol.return_type or comment.return_type
    if comment.returns:
        parts.append(f"**Returns** {f'{_code(returns)}: ' if returns else ''}{_prose(comment.returns)}")
    if comment.raises:
        parts.append("**Raises**")
        parts.append("\n".join(f"- {_code(name)}{f': {_cell(text)}' if text else ''}" for name, text in comment.raises))
    for example in comment.examples:
        parts += ["**Example**", _prose(example) if re.search(r"^\s*(>>>|```)", example, re.MULTILINE) else _block(example, language)]
    for member in symbol.members:
        parts += _write_symbol(member, language, level + 1)
    return parts


def _write_reference(name: str, files: Sequence[_File]) -> str:
    parts = [f"# {name}: API reference"]
    routes = [(file, route) for file in files for route in file.routes]
    if routes:
        rows = [
            [route.method, _code_cell(route.path), _code_cell(route.handler), _cell(route.summary), f"{_cell(file.path)}:{route.line}"]
            for file, route in routes
        ]
        parts += [
            "## HTTP routes",
            "The paths are shown as they are written at the handler. A prefix of a router isn't included.",
            _table(["Method", "Path", "Handler", "Description", "Place"], rows),
        ]
    for file in files:
        if not file.symbols:
            continue
        parts.append(f"## {_code(file.path)}")
        if file.purpose:
            parts.append(_prose(file.purpose))
        for symbol in file.symbols:
            parts += _write_symbol(symbol, file.language, 3)
    if len(parts) == 1:
        parts.append("The files have no public functions, classes or types.")
    return "\n\n".join(parts) + "\n"


def _label(text: str) -> str:
    """Text for a box of a Mermaid diagram."""
    return " ".join(text.split()).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def _write_architecture(name: str, files: dict[str, _File], architecture: Architecture) -> str:
    parts = [f"# {name}: Architecture"]
    languages: dict[str, int] = defaultdict(int)
    for module in architecture.modules:
        languages[module.language] += 1
    titles = {"python": "Python", "javascript": "JavaScript", "typescript": "TypeScript"}
    listed = ", ".join(f"{titles[language]} ({number})" for language, number in sorted(languages.items()))
    parts.append(f"Modules by language: {listed or 'none'}.")
    if architecture.dependencies:
        ids = {module.path: f"m{index}" for index, module in enumerate(architecture.modules)}
        lines = ["graph TD"]
        lines += [f'    {ids[path]}["{_label(path)}"]' for path in ids]
        lines += [
            f"    {ids[item.source]} {'-.->' if item.type_only else '-->'} {ids[item.target]}"
            for item in architecture.dependencies
        ]
        parts += ["## Dependencies", "An arrow points to the imported module.", _block("\n".join(lines), "mermaid")]
    if architecture.layers:
        parts += ["## Layers", "Every module is one layer above the highest module that it imports."]
        by_path = {module.path: module for module in architecture.modules}
        for level in range(len(architecture.layers) - 1, -1, -1):
            rows = [
                [
                    _code_cell(path),
                    _cell(_first_sentence(files[path].purpose)) if path in files else "",
                    ", ".join(_code_cell(item) for item in by_path[path].packages),
                ]
                for path in architecture.layers[level]
            ]
            parts += [f"### Layer {level}", _table(["Module", "Purpose", "Packages"], rows)]
    if architecture.cycles:
        parts += ["## Import cycles", "\n".join(f"- {' → '.join(map(_code, cycle.path))}" for cycle in architecture.cycles)]
    return "\n\n".join(parts) + "\n"


def _default(name: str, values: Sequence[str]) -> str:
    """Default values. One of a password or key could be real, so it isn't copied."""
    known = sorted({value for value in values if value})
    return "set in the code" if known and _SECRET.search(name) else ", ".join(map(_code_cell, known))


def _module_command(file: _File, paths: frozenset[str]) -> str:
    folder, name = posixpath.split(file.path)
    if name == "__main__.py" and folder:
        return f"python -m {folder.replace('/', '.')}"
    if file.uses_package_imports or (folder and f"{folder}/__init__.py" in paths):
        return f"python -m {file.path.removesuffix('.py').replace('/', '.')}"
    return f"python {file.path}"


def _read_package(path: str, content: str) -> dict[str, str]:
    """The scripts of a ``package.json``."""
    try:
        scripts = json.loads(content).get("scripts", {})
    except (ValueError, AttributeError, RecursionError):
        return {}
    if not isinstance(scripts, dict):
        return {}
    return {name: command for name, command in scripts.items() if isinstance(command, str)}


def _write_guide(name: str, files: Sequence[_File], others: dict[str, str]) -> str:
    parts = [f"# {name}: User guide"]
    paths = frozenset(file.path for file in files)
    steps = []
    for path in sorted(others):
        folder, file_name = posixpath.split(path)
        where = f" in {_code(folder)}" if folder else ""
        if file_name == "requirements.txt":
            steps.append(f"- {_code(f'pip install -r {path}')}")
        elif file_name == "pyproject.toml" and re.search(r"^\[(project|build-system)\]", others[path], re.MULTILINE):
            steps.append(f"- {_code('pip install .')}{where}")
        elif file_name == "package.json":
            steps.append(f"- {_code('npm install')}{where}")
    if steps:
        parts += ["## Installation", "\n".join(steps)]

    programs = [file for file in files if file.is_program or posixpath.basename(file.path) == "__main__.py"]
    rows = [[_code_cell(_module_command(file, paths)), _cell(_first_sentence(file.purpose))] for file in programs]
    for path in sorted(others):
        if posixpath.basename(path) == "package.json":
            folder = posixpath.dirname(path)
            rows += [
                [_code_cell(f"npm run {script}"), f"{_code_cell(command)}{f' in {_code_cell(folder)}' if folder else ''}"]
                for script, command in _read_package(path, others[path]).items()
            ]
    if rows:
        parts += ["## Commands", _table(["Command", "What it does"], rows)]
    for file in files:
        if file.options:
            rows = [
                [_code_cell(item.names), "yes" if item.required else "no", _default(item.names, [item.default]), _cell(item.help)]
                for item in file.options
            ]
            parts += [f"### Options of {_code(file.path)}", _table(["Option", "Required", "Default", "Description"], rows)]

    settings: dict[str, list[_Setting]] = defaultdict(list)
    for file in files:
        for item in file.settings:
            settings[item.name].append(item)
    if settings:
        rows = []
        for key in sorted(settings):
            shown = _default(key, [item.default for item in settings[key]])
            places = sorted({item.path for item in settings[key]})
            rows.append([_code_cell(key), shown, ", ".join(map(_code_cell, places))])
        parts += ["## Settings", "These environment variables are read by the code.", _table(["Variable", "Default", "Used in"], rows)]
    if len(parts) == 1:
        parts.append("The files have no commands, options or settings that can be read from the code.")
    return "\n\n".join(parts) + "\n"


def _count(path: str, symbols: Sequence[_Symbol]) -> Iterator[tuple[_Symbol, Gap]]:
    for symbol in symbols:
        yield symbol, Gap(path, symbol.line, symbol.kind, symbol.name)
        for member in symbol.members:
            yield member, Gap(path, member.line, member.kind, f"{symbol.name}.{member.name}")


def write_documentation(sources: Sequence[SourceFile], name: str = "Project") -> Documentation:
    """Write the three documents and list what has no description."""
    files: list[_File] = []
    others: dict[str, str] = {}
    skipped: list[SkippedFile] = []
    code: list[SourceFile] = []
    for item in sources:
        language = language_of(item.path)
        if posixpath.basename(item.path) in _PROJECT_FILES:
            others[item.path] = item.content
        elif language is None:
            skipped.append(SkippedFile(item.path, "The language isn't supported."))
        else:
            code.append(item)
            try:
                reader = _PythonFile if language == "python" else _ScriptFile
                files.append(reader(item.path, item.content).read())
            except SyntaxError as exc:
                skipped.append(SkippedFile(item.path, f"Syntax error in line {exc.lineno}."))
            except (ValueError, RecursionError, MemoryError):
                skipped.append(SkippedFile(item.path, "The file couldn't be parsed."))

    files.sort(key=lambda file: file.path)
    public = [file for file in files if not _TEST_FILE.search(file.path)]
    counted = [entry for file in public for entry in _count(file.path, file.symbols)]
    title = _cell(name)
    return Documentation(
        documents=(
            Document("api.md", "API reference", _write_reference(title, public)),
            Document(
                "architecture.md",
                "Architecture",
                _write_architecture(title, {file.path: file for file in files}, map_architecture(code)),
            ),
            Document("guide.md", "User guide", _write_guide(title, public, others)),
        ),
        gaps=tuple(gap for symbol, gap in counted if not symbol.comment.text),
        total=len(counted),
        documented=sum(bool(symbol.comment.text) for symbol, _ in counted),
        skipped=tuple(skipped),
    )
