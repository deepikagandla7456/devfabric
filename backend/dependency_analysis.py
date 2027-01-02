"""Which external packages a project imports, declares, and really uses.

Works offline on the submitted files only. Nothing is installed or run. See
``docs/dependency-analysis.md`` for the rules and their limits.
"""

from __future__ import annotations

import ast
import json
import posixpath
import re
import sys
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Iterator, Mapping, Optional, Sequence

from pydantic import BaseModel, Field

from backend.ts_analyzer import _parse_typescript

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    tomllib = None  # type: ignore[assignment]


class Ecosystem(str, Enum):
    PYTHON = "python"
    NPM = "npm"


class PackageStatus(str, Enum):
    USED = "used"
    UNUSED = "unused"
    UNDECLARED = "undeclared"
    UNCHECKED = "unchecked"


class Declaration(BaseModel):
    manifest: str = Field(..., description="Manifest file that lists the package")
    group: str = Field(..., description="For example dependencies, devDependencies, or an extra")
    version: str = Field("", description="Version requirement as written in the manifest")


class Usage(BaseModel):
    path: str
    line: Optional[int] = Field(None, description="1-indexed line number, if the usage is an import")
    module: str = Field(..., description="Module as written in the import")
    names: list[str] = Field(default_factory=list, description="Imported names, `*` for all")
    declared: Optional[bool] = Field(
        None, description="Whether a manifest for this file lists the package, null if unknown"
    )


class PackageReport(BaseModel):
    name: str
    ecosystem: Ecosystem
    status: PackageStatus
    declarations: list[Declaration] = Field(default_factory=list)
    usages: list[Usage] = Field(default_factory=list)


class ManifestReport(BaseModel):
    path: str
    ecosystem: Ecosystem
    error: Optional[str] = Field(None, description="Why the manifest couldn't be read")


class GraphNode(BaseModel):
    id: str = Field(..., description="`file:<path>`, `python:<package>` or `npm:<package>`")
    type: str = Field(..., description="file or package")
    label: str


class GraphEdge(BaseModel):
    source: str
    target: str


class DependencyGraph(BaseModel):
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list, description="The source imports the target")


class DependencyReport(BaseModel):
    """External packages of a project, where they are used, and a graph."""

    packages: list[PackageReport] = Field(default_factory=list)
    manifests: list[ManifestReport] = Field(default_factory=list)
    unread_files: list[str] = Field(
        default_factory=list, description="Source files whose imports couldn't be read"
    )
    graph: DependencyGraph = Field(default_factory=DependencyGraph)


@dataclass(frozen=True)
class _Import:
    module: str
    line: int
    names: tuple[str, ...] = ()


@dataclass
class _Manifest:
    path: str
    ecosystem: Ecosystem
    # package name -> where and how it is declared
    packages: dict[str, list[Declaration]] = field(default_factory=dict)
    own_name: str = ""
    scripts: str = ""
    error: Optional[str] = None

    @property
    def folder(self) -> str:
        return posixpath.dirname(self.path)

    def add(self, name: str, group: str, version: Any) -> None:
        self.packages.setdefault(name, []).append(
            Declaration(manifest=self.path, group=group, version=version if isinstance(version, str) else "")
        )


_JS_EXTENSIONS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")

# Left the standard library in some of the supported Python versions, or joined it later.
_STDLIB = frozenset(sys.stdlib_module_names) | {
    "aifc", "asynchat", "asyncore", "audioop", "cgi", "cgitb", "chunk", "crypt", "distutils", "imghdr",
    "imp", "lib2to3", "mailcap", "msilib", "nis", "nntplib", "ossaudiodev", "pipes", "smtpd", "sndhdr",
    "spwd", "sunau", "telnetlib", "tomllib", "uu", "xdrlib",
}

# Import names that differ from the package name. The first package is named when none is declared.
_PYTHON_PACKAGES: dict[str, tuple[str, ...]] = {
    "attr": ("attrs",),
    "bs4": ("beautifulsoup4",),
    "Crypto": ("pycryptodome",),
    "cv2": ("opencv-python", "opencv-python-headless", "opencv-contrib-python"),
    "dateutil": ("python-dateutil",),
    "docx": ("python-docx",),
    "dotenv": ("python-dotenv",),
    "fitz": ("pymupdf",),
    "git": ("gitpython",),
    "github": ("pygithub",),
    "jose": ("python-jose",),
    "jwt": ("pyjwt",),
    "magic": ("python-magic",),
    "MySQLdb": ("mysqlclient",),
    "multipart": ("python-multipart",),
    "OpenSSL": ("pyopenssl",),
    "PIL": ("pillow",),
    "pkg_resources": ("setuptools",),
    "pptx": ("python-pptx",),
    "psycopg": ("psycopg", "psycopg-binary"),
    "psycopg2": ("psycopg2", "psycopg2-binary"),
    "rest_framework": ("djangorestframework",),
    "serial": ("pyserial",),
    "skimage": ("scikit-image",),
    "sklearn": ("scikit-learn",),
    "slugify": ("python-slugify",),
    "socks": ("pysocks",),
    "telegram": ("python-telegram-bot",),
    "usb": ("pyusb",),
    "yaml": ("pyyaml",),
    "zmq": ("pyzmq",),
}

_NODE_BUILTINS = frozenset(
    (
        "assert async_hooks buffer child_process cluster console constants crypto dgram diagnostics_channel dns "
        "domain events fs http http2 https inspector module net os path perf_hooks process punycode querystring "
        "readline repl stream string_decoder sys timers tls trace_events tty url util v8 vm wasi worker_threads zlib"
    ).split()
)

# Longer module names than any real project has would only cost time.
_MAX_MODULE_PARTS = 20

# Commands in package.json scripts that differ from the package name.
_NPM_COMMANDS = {"typescript": "tsc"}

_NPM_NAME = re.compile(r"(?:@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*", re.IGNORECASE)
_NPM_GROUPS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
_REQUIREMENT = re.compile(r"([A-Za-z0-9](?:[\w.-]*[A-Za-z0-9])?)\s*(?:\[[^\]]*\])?\s*(.*)")


def _python_name(name: str) -> str:
    """Normalize a package name as PyPI does."""
    return re.sub(r"[-_.]+", "-", name).lower()


# --- Manifests ---


def _manifest_ecosystem(path: str) -> Optional[Ecosystem]:
    folder, name = posixpath.split(path.lower())
    if name == "package.json":
        return Ecosystem.NPM
    in_requirements = posixpath.basename(folder) == "requirements" and name.endswith(".txt")
    if name == "pyproject.toml" or in_requirements or re.fullmatch(r"([\w.-]+[-_.])?requirements([-_.][\w.-]+)?\.txt", name):
        return Ecosystem.PYTHON
    return None


def _add_requirement(manifest: _Manifest, text: str, group: str) -> None:
    text = text.strip()
    egg = re.search(r"#egg=([\w.-]+)", text)
    if egg:
        manifest.add(_python_name(egg.group(1)), group, "")
        return
    match = _REQUIREMENT.fullmatch(text)
    # Skips options (-r other.txt), links and local folders, which don't name a package.
    if match and not match.group(2).startswith((":", "/", "\\", "+")):
        manifest.add(_python_name(match.group(1)), group, match.group(2).strip())


def _read_requirements(manifest: _Manifest, content: str) -> None:
    for line in content.replace("\\\r\n", " ").replace("\\\n", " ").splitlines():
        _add_requirement(manifest, re.split(r"(?:^|\s)#", line)[0].split(" --")[0], "requirements")


def _table(value: Any, *keys: str) -> dict[str, Any]:
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value if isinstance(value, dict) else {}


def _strings(value: Any) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _read_pyproject(manifest: _Manifest, content: str) -> bool:
    """Read a pyproject.toml. Returns False if it isn't used to declare packages."""
    data = tomllib.loads(content)
    project, poetry = _table(data, "project"), _table(data, "tool", "poetry")
    groups = _table(data, "dependency-groups")
    for text in _strings(project.get("dependencies")):
        _add_requirement(manifest, text, "dependencies")
    for group, texts in [*_table(project, "optional-dependencies").items(), *groups.items()]:
        for text in _strings(texts):
            _add_requirement(manifest, text, group)
    poetry_groups = {"dependencies": poetry.get("dependencies"), "dev-dependencies": poetry.get("dev-dependencies")}
    for group, value in _table(poetry, "group").items():
        poetry_groups[group] = _table(value, "dependencies")
    for group, packages in poetry_groups.items():
        for name, version in _table(packages).items():
            if name != "python":
                version = version.get("version") if isinstance(version, dict) else version
                manifest.add(_python_name(name), group, version)
    dynamic = "dependencies" in _strings(project.get("dynamic"))
    return bool(manifest.packages) or (bool(project) and not dynamic)


def _read_package_json(manifest: _Manifest, content: str) -> None:
    data = json.loads(content.lstrip("\ufeff"))
    if not isinstance(data, dict):
        raise ValueError("not an object")
    for group in _NPM_GROUPS:
        for name, version in _table(data, group).items():
            manifest.add(name, group, version)
    manifest.own_name = data["name"] if isinstance(data.get("name"), str) else ""
    manifest.scripts = "\n".join(text for text in _table(data, "scripts").values() if isinstance(text, str))


def _read_manifests(files: Mapping[str, str]) -> list[_Manifest]:
    manifests = []
    for path, content in files.items():
        ecosystem = _manifest_ecosystem(path)
        if ecosystem is None:
            continue
        manifest = _Manifest(path, ecosystem)
        try:
            if ecosystem is Ecosystem.NPM:
                _read_package_json(manifest, content)
            elif not path.lower().endswith(".toml"):
                _read_requirements(manifest, content)
            elif tomllib is None:
                manifest.error = "Reading pyproject.toml needs Python 3.11 or newer on the server."
            elif not _read_pyproject(manifest, content):
                continue
        except (ValueError, RecursionError):
            manifest.error = "The file isn't valid JSON." if ecosystem is Ecosystem.NPM else "The file isn't valid TOML."
        manifests.append(manifest)
    return manifests


# --- Imports ---


def _python_imports(content: str) -> list[_Import]:
    imports = []
    for node in ast.walk(ast.parse(content)):
        if isinstance(node, ast.Import):
            imports += [_Import(alias.name, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            imports.append(_Import(node.module, node.lineno, tuple(alias.name for alias in node.names)))
    return sorted(imports, key=lambda item: item.line)


def _text(node: Any) -> str:
    return node.text.decode("utf-8", "replace") if node is not None else ""


def _js_names(statement: Any) -> tuple[str, ...]:
    """Names that an import or export statement takes from the module."""
    names, todo = [], list(statement.named_children)
    while todo:
        node = todo.pop(0)
        if node.type in ("import_specifier", "export_specifier"):
            names.append(_text(node.child_by_field_name("name")))
        elif node.type in ("namespace_import", "namespace_export"):
            names.append("*")
        elif node.type == "import_clause":
            names += ["default" for child in node.named_children if child.type == "identifier"]
            todo = node.named_children + todo
        elif node.type in ("named_imports", "export_clause"):
            todo = node.named_children + todo
    if statement.type == "export_statement" and any(child.type == "*" for child in statement.children):
        names.append("*")
    return tuple(names)


def _js_imports(path: str, content: str) -> list[_Import]:
    # Only .ts has syntax that the JSX grammar can't read.
    grammar = "typescript" if path.lower().endswith((".ts", ".mts", ".cts")) else "tsx"
    imports, todo = [], [_parse_typescript(content, grammar).root_node]
    while todo:
        node = todo.pop()
        todo += node.children
        source, names = None, ()
        if node.type in ("import_statement", "export_statement"):
            source, names = node.child_by_field_name("source"), _js_names(node)
        elif node.type == "import_require_clause":
            source = node.child_by_field_name("source")
        elif node.type == "call_expression" and _text(node.child_by_field_name("function")) in ("import", "require"):
            arguments = node.child_by_field_name("arguments")
            source = arguments.named_children[0] if arguments is not None and arguments.named_children else None
        if source is not None and source.type == "string":
            imports.append(_Import(_text(source)[1:-1], node.start_point[0] + 1, names))
    return sorted(imports, key=lambda item: item.line)


# --- Matching imports with packages ---


def _parents(path: str) -> Iterator[str]:
    """Folders that contain the file, from the nearest to the root."""
    while path:
        path = posixpath.dirname(path)
        yield path


def _python_file(module: str, names: Sequence[str], roots: Iterable[str], files: Mapping[str, str]) -> Optional[str]:
    """Submitted file that an absolute import loads."""
    parts = module.split(".")[:_MAX_MODULE_PARTS]
    for root in roots:
        # `from package import module` can name a file too.
        for target in [[*parts, name] for name in names] + [parts[:end] for end in range(len(parts), 0, -1)]:
            base = posixpath.join(root, *target)
            for candidate in (f"{base}.py", f"{base}/__init__.py"):
                if candidate in files:
                    return candidate
    return None


def _python_modules(files: Iterable[str]) -> dict[str, list[str]]:
    """Each module or package name of the project with the folders that contain it."""
    modules: dict[str, set[str]] = {}
    for path in files:
        if path.endswith(".py"):
            target = path[: -len(".py")]
            for folder in _parents(path):
                modules.setdefault(posixpath.basename(target), set()).add(folder)
                target = folder
    return {name: sorted(folders) for name, folders in modules.items()}


def _python_package(module: str, declared: Iterable[str]) -> tuple[str, bool]:
    """Package that provides a module, and whether it is a declared one."""
    parts = module.split(".")[:_MAX_MODULE_PARTS]
    known = set(declared)
    # google.cloud.storage comes from google-cloud-storage.
    candidates = [_python_name("-".join(parts[:end])) for end in range(len(parts), 0, -1)]
    aliases = _PYTHON_PACKAGES.get(parts[0], ())
    for name in (*aliases, *candidates):
        if name in known:
            return name, True
    return (aliases[0] if aliases else _python_name(parts[0])), False


def _npm_package(module: str) -> Optional[str]:
    """Package name in an import such as `@scope/name/file`, None if it isn't a package."""
    parts = module.split("/")
    name = "/".join(parts[:2] if module.startswith("@") else parts[:1])
    if not _NPM_NAME.fullmatch(name) or name.startswith("~"):
        return None  # relative paths, URLs, node:fs, and aliases such as @/file or #file
    return name


class _Analysis:
    def __init__(self, files: Mapping[str, str], references: Mapping[str, Sequence[str]]) -> None:
        self.files = files
        self.manifests = _read_manifests(files)
        self.usages: dict[tuple[Ecosystem, str], list[Usage]] = {}
        self.edges = {(f"file:{path}", f"file:{target}"): None for path, targets in references.items() for target in targets}
        self.sources: dict[Ecosystem, list[str]] = {Ecosystem.PYTHON: [], Ecosystem.NPM: []}
        self.unread: list[str] = []
        self.node_used = False
        self.python_modules = _python_modules(files)

    def manifests_for(self, path: str, ecosystem: Ecosystem) -> list[_Manifest]:
        """Python has one environment. Node looks in the folder of the file and above."""
        return [
            manifest
            for manifest in self.manifests
            if manifest.ecosystem is ecosystem and (ecosystem is Ecosystem.PYTHON or manifest.folder in _parents(path))
        ]

    def add(self, ecosystem: Ecosystem, package: str, path: str, item: _Import, found: bool) -> None:
        manifests = self.manifests_for(path, ecosystem)
        unknown = not manifests or any(manifest.error for manifest in manifests)
        usage = Usage(
            path=path,
            line=item.line,
            module=item.module,
            names=list(item.names),
            declared=True if found else None if unknown else False,
        )
        self.usages.setdefault((ecosystem, package), []).append(usage)
        self.edges[(f"file:{path}", f"{ecosystem.value}:{package}")] = None

    def read_python(self, path: str, content: str) -> None:
        declared = {name for manifest in self.manifests_for(path, Ecosystem.PYTHON) for name in manifest.packages}
        for item in _python_imports(content):
            top = item.module.split(".")[0]
            package, found = _python_package(item.module, declared)
            folders = self.python_modules.get(top, [])
            preferred = [folder for folder in ("", "src", *_parents(path)) if folder in folders]
            if found or top in _STDLIB:
                # Code in other folders (added to sys.path) is only meant if nothing else has that name.
                folders, preferred = [], [folder for folder in preferred if folder in ("", "src")]
            target = _python_file(item.module, item.names, [*preferred, *folders], self.files)
            if target and target != path:
                self.edges[(f"file:{path}", f"file:{target}")] = None
            elif top not in _STDLIB and not preferred and not folders:
                self.add(Ecosystem.PYTHON, package, path, item, found)

    def read_js(self, path: str, content: str) -> None:
        manifests = self.manifests_for(path, Ecosystem.NPM)
        folders = list(_parents(path))
        for item in _js_imports(path, content):
            package = _npm_package(item.module)
            found = any(package in manifest.packages for manifest in manifests)
            # Packages for browsers, such as events, can share the name of a Node module.
            if item.module.startswith("node:") or (package in _NODE_BUILTINS and not found):
                self.node_used = True
                continue
            if package is None:
                continue
            if not found:
                # Projects can import their own name, and folders with a TypeScript baseUrl.
                own = any(package == manifest.own_name for manifest in manifests)
                bases = [posixpath.join(folder, item.module.split("/")[0]) for folder in folders]
                if own or any(other.startswith(f"{base}/") for base in bases for other in self.files):
                    continue
            self.add(Ecosystem.NPM, package, path, item, found)

    def read_scripts(self) -> None:
        """Tools such as react-scripts are started by package.json and never imported."""
        for manifest in self.manifests:
            for name in manifest.packages if manifest.scripts else ():
                command = re.escape(_NPM_COMMANDS.get(name, name))
                if re.search(rf"(?<![\w@/.-]){command}(?![\w/.-])", manifest.scripts):
                    usage = Usage(path=manifest.path, module="scripts", declared=True)
                    self.usages.setdefault((Ecosystem.NPM, name), []).append(usage)
                    self.edges[(f"file:{manifest.path}", f"npm:{name}")] = None

    def typed_package_is_used(self, name: str) -> bool:
        """`@types/react` has the types of react, `@types/babel__core` those of @babel/core."""
        if not name.startswith("@types/"):
            return False
        target = name[len("@types/"):]
        if target == "node":
            return self.node_used
        if "__" in target:
            target = "@" + target.replace("__", "/", 1)
        return (Ecosystem.NPM, target) in self.usages

    def status(self, ecosystem: Ecosystem, name: str, usages: list[Usage]) -> PackageStatus:
        if any(usage.declared is False for usage in usages):
            return PackageStatus.UNDECLARED
        if any(usage.declared for usage in usages) or self.typed_package_is_used(name):
            return PackageStatus.USED
        # Without every import, "unused" would be a guess.
        complete = self.sources[ecosystem] and not set(self.sources[ecosystem]) & set(self.unread)
        return PackageStatus.UNCHECKED if usages or not complete else PackageStatus.UNUSED

    def run(self) -> DependencyReport:
        for path, content in self.files.items():
            lowered = path.lower()
            if lowered.endswith(".py"):
                ecosystem, read = Ecosystem.PYTHON, self.read_python
            elif lowered.endswith(_JS_EXTENSIONS):
                ecosystem, read = Ecosystem.NPM, self.read_js
            else:
                continue
            self.sources[ecosystem].append(path)
            try:
                read(path, content)
            except (SyntaxError, ValueError, RecursionError):
                self.unread.append(path)
        self.read_scripts()

        declarations: dict[tuple[Ecosystem, str], list[Declaration]] = {}
        for manifest in self.manifests:
            for name, items in manifest.packages.items():
                declarations.setdefault((manifest.ecosystem, name), []).extend(items)

        packages = []
        for ecosystem, name in sorted({*declarations, *self.usages}):
            usages = self.usages.get((ecosystem, name), [])
            packages.append(
                PackageReport(
                    name=name,
                    ecosystem=ecosystem,
                    status=self.status(ecosystem, name, usages),
                    declarations=declarations.get((ecosystem, name), []),
                    usages=usages,
                )
            )

        used_files = {end for edge in self.edges for end in edge if end.startswith("file:")}
        used_files |= {f"file:{path}" for paths in self.sources.values() for path in paths}
        nodes = [GraphNode(id=node, type="file", label=node[len("file:"):]) for node in sorted(used_files)]
        nodes += [GraphNode(id=f"{p.ecosystem.value}:{p.name}", type="package", label=p.name) for p in packages]
        return DependencyReport(
            packages=packages,
            manifests=[ManifestReport(path=m.path, ecosystem=m.ecosystem, error=m.error) for m in self.manifests],
            unread_files=self.unread,
            graph=DependencyGraph(
                nodes=nodes, edges=[GraphEdge(source=source, target=target) for source, target in sorted(self.edges)]
            ),
        )


def analyze_dependencies(files: Mapping[str, str], references: Mapping[str, Sequence[str]]) -> DependencyReport:
    """Report the external packages of a project.

    ``files`` maps each path to its content, manifests included. ``references``
    has the files that each file loads with relative imports, for the graph.
    """
    return _Analysis(files, references).run()
