"""Read the imports of a project and arrange its modules in layers.

Modules in layer 0 import no other module of the project. Every other module is
one layer above the highest module that it imports. Modules that import each
other in a circle share a layer and are reported as a cycle.

The files are parsed, not run.
"""

from __future__ import annotations

import ast
import posixpath
import re
import sys
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from typing import Iterator, Optional, Sequence

from backend.js_parser import tokenize

LANGUAGES_BY_EXTENSION = {
    "py": "python", "pyi": "python",
    "js": "javascript", "jsx": "javascript", "mjs": "javascript", "cjs": "javascript",
    "ts": "typescript", "tsx": "typescript", "mts": "typescript", "cts": "typescript",
}
_SCRIPT_ENDINGS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
# `./x.js` in TypeScript names the file that is built from `x.ts`.
_SOURCE_ENDINGS = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
# Files that are imported but aren't modules.
_ASSET = re.compile(r"\.(?:css|scss|sass|less|svg|png|jpe?g|gif|webp|ico|woff2?|json|md|txt|html|wasm)(?:\?.*)?$")
# No project has deeper folders, and looking for longer names would be slow.
_MAX_PARTS = 50
_STANDARD_LIBRARY: frozenset[str] = frozenset(getattr(sys, "stdlib_module_names", ()))


@dataclass(frozen=True)
class SourceFile:
    path: str
    content: str


@dataclass(frozen=True)
class Module:
    path: str
    language: str
    # The folder that the module is in, or an empty text for the top folder.
    folder: str
    lines: int
    layer: int
    uses: int
    used_by: int
    # Packages that aren't part of the submitted files.
    packages: tuple[str, ...]


@dataclass(frozen=True)
class Dependency:
    source: str
    target: str
    # The first line that imports the target.
    line: int
    # True if the import is only needed to check types, so it doesn't run.
    type_only: bool


@dataclass(frozen=True)
class Cycle:
    modules: tuple[str, ...]
    # One of the shortest ways around. It starts and ends with the same module.
    path: tuple[str, ...]


@dataclass(frozen=True)
class UnresolvedImport:
    source: str
    line: int
    name: str


@dataclass(frozen=True)
class SkippedFile:
    path: str
    reason: str


@dataclass(frozen=True)
class Architecture:
    modules: tuple[Module, ...]
    dependencies: tuple[Dependency, ...]
    # Paths by layer. The first list is layer 0.
    layers: tuple[tuple[str, ...], ...]
    cycles: tuple[Cycle, ...]
    unresolved: tuple[UnresolvedImport, ...]
    skipped: tuple[SkippedFile, ...]


@dataclass(frozen=True)
class _Import:
    # `./x`, `react`, `package.module` or `..module`
    module: str
    line: int
    type_only: bool = False
    # For `from module import name` in Python
    name: Optional[str] = None


def language_of(path: str) -> Optional[str]:
    return LANGUAGES_BY_EXTENSION.get(path.rpartition(".")[2].lower())


# Reading imports


def _is_type_checking(test: ast.expr) -> bool:
    name = test.attr if isinstance(test, ast.Attribute) else getattr(test, "id", "")
    return name == "TYPE_CHECKING"


def _python_imports(code: str) -> Iterator[_Import]:
    waiting: deque[tuple[ast.AST, bool]] = deque([(ast.parse(code), False)])
    while waiting:
        node, type_only = waiting.popleft()
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield _Import(alias.name, node.lineno, type_only)
        elif isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
            for alias in node.names:
                yield _Import(module, node.lineno, type_only, alias.name)
        elif isinstance(node, ast.If) and _is_type_checking(node.test):
            waiting.extend((child, True) for child in node.body)
            waiting.extend((child, type_only) for child in node.orelse)
        elif not isinstance(node, ast.expr):
            waiting.extend((child, type_only) for child in ast.iter_child_nodes(node))


def _script_imports(code: str) -> Iterator[_Import]:
    tokens = [token for token in tokenize(code) if token.kind != "comment"]

    def value(index: int) -> str:
        if not 0 <= index < len(tokens) or tokens[index].kind in ("string", "template", "regex"):
            return ""
        return tokens[index].value

    statement = -1  # The last `import` or `export`
    for index, token in enumerate(tokens):
        if token.kind == "keyword" and token.value in ("import", "export"):
            statement = index
        if token.kind != "string":
            continue
        before = value(index - 1)
        if before == "from" and statement >= 0:
            # `import type from "x"` imports a value with the name `type`.
            type_only = value(statement + 1) == "type" and value(statement + 2) not in ("from", ",")
            yield _Import(token.value[1:-1], token.line, type_only)
        elif before == "import" or (before == "(" and value(index - 2) in ("import", "require")):
            if value(index - 3) != ".":
                yield _Import(token.value[1:-1], token.line)


# Finding the imported files


class _Paths:
    def __init__(self, paths: Sequence[str]) -> None:
        self.paths = frozenset(paths)
        self.by_end: dict[str, list[str]] = defaultdict(list)
        for path in sorted(paths):
            parts = path.split("/")
            for index in range(len(parts)):
                self.by_end["/".join(parts[index:])].append(path)

    def _python_file(self, base: str) -> Optional[str]:
        names = (f"{base}.py", f"{base}/__init__.py", f"{base}.pyi", f"{base}/__init__.pyi")
        return next((name for name in names if name in self.paths), None)

    def _python_target(self, root: str, parts: Sequence[str], name: Optional[str]) -> Optional[str]:
        """The longest part of ``root/parts/name`` that is a file."""
        base = posixpath.normpath(posixpath.join(root, *parts)) if root or parts else ""
        if name is not None:
            found = self._python_file(posixpath.join(base, name))
            if found:
                return found
        while parts:
            found = self._python_file(base)
            if found:
                return found
            if name is not None:
                return None
            parts = parts[:-1]
            base = posixpath.dirname(base)
        package = posixpath.join(base, "__init__.py")
        return package if name is not None and package in self.paths else None

    def python(self, source: str, item: _Import) -> Optional[str]:
        level = len(item.module) - len(item.module.lstrip("."))
        parts = [part for part in item.module.lstrip(".").split(".") if part]
        if len(parts) > _MAX_PARTS or level > _MAX_PARTS:
            return None
        folder = posixpath.dirname(source)
        if level:
            for _ in range(level - 1):
                folder = posixpath.dirname(folder)
            return self._python_target(folder, parts, item.name)
        if parts[0] in _STANDARD_LIBRARY:
            return None
        # Python looks in the folders that a project adds. These are the top folder, `src`, or the folder of a script.
        folders = [folder]
        while folder:
            folder = posixpath.dirname(folder)
            folders.append(folder)
        for root in reversed(folders):
            if self._python_file(posixpath.join(root, parts[0])) or any(
                path.startswith(posixpath.join(root, parts[0]) + "/") for path in self.paths
            ):
                found = self._python_target(root, parts, item.name)
                if found:
                    return found
        found_files = self.by_end.get("/".join(parts) + ".py", []) if len(parts) > 1 else []
        return found_files[0] if len(found_files) == 1 else None

    def _script_file(self, base: str) -> Optional[str]:
        if base in self.paths:
            return base
        stem, ending = posixpath.splitext(base)
        names = [stem + item for item in _SOURCE_ENDINGS.get(ending, ())]
        names += [base + item for item in _SCRIPT_ENDINGS]
        names += [posixpath.join(base, f"index{item}") for item in _SCRIPT_ENDINGS]
        return next((name for name in names if name in self.paths), None)

    def script(self, source: str, module: str) -> Optional[str]:
        if module.startswith("."):
            return self._script_file(posixpath.normpath(posixpath.join(posixpath.dirname(source), module)))
        # `@/x` and `~/x` are usual short names for a folder of the project. Only a clear match counts.
        rest = module[2:]
        names = [rest, *(rest + item for item in _SCRIPT_ENDINGS), *(f"{rest}/index{item}" for item in _SCRIPT_ENDINGS)]
        found = {path for name in names for path in self.by_end.get(name, [])}
        return found.pop() if len(found) == 1 else None


def _package_of(module: str) -> str:
    if module.startswith("@"):
        return "/".join(module.split("/")[:2])
    return module.split("/")[0]


# Layers and cycles


def _components(modules: Sequence[str], uses: dict[str, set[str]]) -> dict[str, frozenset[str]]:
    """Modules that reach each other, for every module. Most modules are alone."""
    order: list[str] = []
    seen: set[str] = set()
    for start in modules:
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(sorted(uses[start])))]
        while stack:
            module, rest = stack[-1]
            following = next((item for item in rest if item not in seen), None)
            if following is None:
                order.append(module)
                stack.pop()
            else:
                seen.add(following)
                stack.append((following, iter(sorted(uses[following]))))
    used_by: dict[str, set[str]] = defaultdict(set)
    for source, targets in uses.items():
        for target in targets:
            used_by[target].add(source)
    result: dict[str, frozenset[str]] = {}
    for start in reversed(order):
        if start in result:
            continue
        group, waiting = {start}, [start]
        while waiting:
            for item in used_by[waiting.pop()]:
                if item not in result and item not in group:
                    group.add(item)
                    waiting.append(item)
        result.update(dict.fromkeys(group, frozenset(group)))
    return result


def _shortest_cycle(group: frozenset[str], uses: dict[str, set[str]]) -> tuple[str, ...]:
    """A shortest way from the first module of the group back to itself."""
    start = min(group)
    came_from: dict[str, str] = {}
    waiting = deque([start])
    while waiting:
        module = waiting.popleft()
        for target in sorted(uses[module] & group):
            if target == start:
                path = [start]
                while module != start:
                    path.append(module)
                    module = came_from[module]
                return (start, *reversed(path[1:]), start)
            if target not in came_from:
                came_from[target] = module
                waiting.append(target)
    return ()


def _layers(modules: Sequence[str], uses: dict[str, set[str]], groups: dict[str, frozenset[str]]) -> dict[str, int]:
    waiting_for: dict[frozenset[str], set[frozenset[str]]] = {}
    above: dict[frozenset[str], set[frozenset[str]]] = defaultdict(set)
    for group in set(groups.values()):
        waiting_for[group] = {groups[target] for module in group for target in uses[module]} - {group}
        for other in waiting_for[group]:
            above[other].add(group)
    layer = {group: 0 for group in waiting_for}
    ready = deque(group for group, others in waiting_for.items() if not others)
    missing = {group: len(others) for group, others in waiting_for.items()}
    while ready:
        group = ready.popleft()
        for higher in above[group]:
            layer[higher] = max(layer[higher], layer[group] + 1)
            missing[higher] -= 1
            if not missing[higher]:
                ready.append(higher)
    return {module: layer[groups[module]] for module in modules}


def map_architecture(files: Sequence[SourceFile]) -> Architecture:
    """Build the graph of the modules of a project."""
    skipped: list[SkippedFile] = []
    languages: dict[str, str] = {}
    for item in files:
        language = language_of(item.path)
        if language is None:
            skipped.append(SkippedFile(item.path, "The language isn't supported."))
        else:
            languages[item.path] = language

    paths = _Paths(list(languages))
    found: dict[tuple[str, str], Dependency] = {}
    packages: dict[str, set[str]] = defaultdict(set)
    unresolved: set[UnresolvedImport] = set()
    for item in files:
        language = languages.get(item.path)
        if language is None:
            continue
        try:
            imports = list(_python_imports(item.content) if language == "python" else _script_imports(item.content))
        except SyntaxError as exc:
            skipped.append(SkippedFile(item.path, f"Its imports are missing. Syntax error in line {exc.lineno}."))
            continue
        except (ValueError, RecursionError, MemoryError):
            skipped.append(SkippedFile(item.path, "Its imports are missing. The file couldn't be parsed."))
            continue
        for entry in imports:
            if language == "python":
                target = paths.python(item.path, entry)
                package = entry.module.split(".")[0]
                inside, is_package = entry.module.startswith("."), package not in _STANDARD_LIBRARY
            else:
                inside = entry.module.startswith((".", "@/", "~/"))
                target = paths.script(item.path, entry.module) if inside else None
                package = _package_of(entry.module)
                is_package = bool(package) and not entry.module.startswith("node:")
            if target is None:
                if not inside and is_package:
                    packages[item.path].add(package)
                elif inside and not _ASSET.search(entry.module):
                    name = entry.module
                    if entry.name:
                        name += entry.name if name.endswith(".") else f".{entry.name}"
                    unresolved.add(UnresolvedImport(item.path, entry.line, name))
            elif target != item.path:
                known = found.get((item.path, target))
                found[item.path, target] = Dependency(
                    item.path,
                    target,
                    min(entry.line, known.line) if known else entry.line,
                    entry.type_only and (known is None or known.type_only),
                )

    names = sorted(languages)
    uses: dict[str, set[str]] = {name: set() for name in names}
    for dependency in found.values():
        # Imports that don't run can't cause the problems of a cycle.
        if not dependency.type_only:
            uses[dependency.source].add(dependency.target)
    groups = _components(names, uses)
    layer = _layers(names, uses, groups)
    contents = {item.path: item.content for item in files}
    uses_count = Counter(source for source, _ in found)
    used_by_count = Counter(target for _, target in found)
    modules = tuple(
        Module(
            path=name,
            language=languages[name],
            folder=posixpath.dirname(name),
            lines=len(contents[name].splitlines()),
            layer=layer[name],
            uses=uses_count[name],
            used_by=used_by_count[name],
            packages=tuple(sorted(packages[name])),
        )
        for name in names
    )
    cycles = [
        Cycle(tuple(sorted(group)), _shortest_cycle(group, uses)) for group in set(groups.values()) if len(group) > 1
    ]
    return Architecture(
        modules=modules,
        dependencies=tuple(found[key] for key in sorted(found)),
        layers=tuple(
            tuple(name for name in names if layer[name] == level) for level in range(max(layer.values(), default=-1) + 1)
        ),
        cycles=tuple(sorted(cycles, key=lambda cycle: cycle.modules)),
        unresolved=tuple(sorted(unresolved, key=lambda entry: (entry.source, entry.line, entry.name))),
        skipped=tuple(skipped),
    )
