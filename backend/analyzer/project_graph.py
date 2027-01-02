"""Cross-file dependency graph analysis for multi-file projects.

Complements ``/api/ai/analyze-project`` by resolving relative imports across a
set of files, detecting circular dependencies, computing fan-in/fan-out
coupling metrics, and identifying architectural entrypoints and hotspots.
"""

from __future__ import annotations

import ast
import posixpath
import re
from dataclasses import dataclass
from typing import Optional, Sequence

_JS_IMPORT_RE = re.compile(
    r"""(?:import|export)\s+(?:[^'"]*?from\s+)?['"](\.[^'"]+)['"]|require\(\s*['"](\.[^'"]+)['"]\s*\)"""
)
_EXT_LANG = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}


@dataclass(frozen=True)
class ProjectSource:
    path: str
    content: str


@dataclass(frozen=True)
class FileNodeMetrics:
    path: str
    language: Optional[str]
    lines: int
    fan_in: int
    fan_out: int
    imports: tuple[str, ...]
    imported_by: tuple[str, ...]
    unresolved_imports: tuple[str, ...]
    is_entrypoint: bool


@dataclass(frozen=True)
class ProjectGraphReport:
    file_count: int
    edge_count: int
    cycles: tuple[tuple[str, ...], ...]
    entrypoints: tuple[str, ...]
    hotspots: tuple[str, ...]
    nodes: tuple[FileNodeMetrics, ...]
    summary: str


def _lang_for(path: str) -> Optional[str]:
    _, _, ext = path.rpartition(".")
    return _EXT_LANG.get(f".{ext.lower()}") if ext else None


def _extract_relative_specs(content: str, language: Optional[str]) -> list[str]:
    specs: list[str] = []
    if language == "python":
        try:
            tree = ast.parse(content)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level > 0:
                    prefix = "." * node.level
                    mod = node.module or ""
                    specs.append(f"{prefix}{mod}")
        except SyntaxError:
            pass
    elif language in {"javascript", "typescript"}:
        for match in _JS_IMPORT_RE.finditer(content):
            spec = match.group(1) or match.group(2)
            if spec and spec not in specs:
                specs.append(spec)
    return specs


def _resolve(src_path: str, spec: str, language: Optional[str], known: set[str]) -> Optional[str]:
    base_dir = posixpath.dirname(src_path)
    if language == "python":
        dots = len(spec) - len(spec.lstrip("."))
        mod = spec[dots:]
        cur = base_dir
        for _ in range(max(0, dots - 1)):
            cur = posixpath.dirname(cur)
        target = posixpath.normpath(posixpath.join(cur, *mod.split("."))) if mod else (cur or ".")
        candidates = [f"{target}.py", posixpath.join(target, "__init__.py")]
    else:
        target = posixpath.normpath(posixpath.join(base_dir, spec))
        candidates = [f"{target}{ext}" for ext in ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")]
        candidates += [posixpath.join(target, f"index{ext}") for ext in (".ts", ".tsx", ".js", ".jsx")]

    for cand in candidates:
        norm = cand[2:] if cand.startswith("./") else cand
        if norm in known and norm != src_path:
            return norm
    return None


def _find_cycles(edges: dict[str, list[str]]) -> list[tuple[str, ...]]:
    cycles: list[tuple[str, ...]] = []
    seen_canonical: set[tuple[str, ...]] = set()
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    stack: list[str] = []

    def dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in edges.get(node, ()):
            st = state.get(nxt, 0)
            if st == 0:
                dfs(nxt)
            elif st == 1 and nxt in stack:
                idx = stack.index(nxt)
                cyc = tuple(stack[idx:])
                min_i = min(range(len(cyc)), key=lambda i: cyc[i])
                canon = cyc[min_i:] + cyc[:min_i]
                if canon not in seen_canonical:
                    seen_canonical.add(canon)
                    cycles.append(canon + (canon[0],))
        stack.pop()
        state[node] = 2

    for n in sorted(edges):
        if state.get(n, 0) == 0:
            dfs(n)
    return cycles


def analyze_project_graph(files: Sequence[ProjectSource]) -> ProjectGraphReport:
    """Build cross-file dependency graph and detect cycles and hotspots."""
    known = {f.path for f in files}
    edges: dict[str, list[str]] = {f.path: [] for f in files}
    reverse: dict[str, list[str]] = {f.path: [] for f in files}
    unresolved_map: dict[str, list[str]] = {f.path: [] for f in files}
    langs: dict[str, Optional[str]] = {}
    line_counts: dict[str, int] = {}

    for f in files:
        lang = _lang_for(f.path)
        langs[f.path] = lang
        line_counts[f.path] = len(f.content.splitlines())
        for spec in _extract_relative_specs(f.content, lang):
            target = _resolve(f.path, spec, lang, known)
            if target is None:
                unresolved_map[f.path].append(spec)
            elif target not in edges[f.path]:
                edges[f.path].append(target)
                reverse[target].append(f.path)

    cycles = _find_cycles(edges)
    nodes: list[FileNodeMetrics] = []
    for f in sorted(files, key=lambda x: x.path):
        importers = tuple(sorted(reverse[f.path]))
        imports = tuple(sorted(edges[f.path]))
        nodes.append(
            FileNodeMetrics(
                path=f.path,
                language=langs[f.path],
                lines=line_counts[f.path],
                fan_in=len(importers),
                fan_out=len(imports),
                imports=imports,
                imported_by=importers,
                unresolved_imports=tuple(unresolved_map[f.path]),
                is_entrypoint=(len(importers) == 0 and len(imports) > 0),
            )
        )

    entrypoints = tuple(n.path for n in nodes if n.is_entrypoint)
    hotspots = tuple(
        n.path
        for n in sorted(nodes, key=lambda x: (x.fan_in + x.fan_out), reverse=True)
        if (n.fan_in + n.fan_out) >= 2
    )[:5]
    edge_count = sum(len(v) for v in edges.values())

    summary = (
        f"Project graph: {len(files)} file(s), {edge_count} internal edge(s), "
        f"{len(cycles)} circular dependency cycle(s), {len(entrypoints)} entrypoint(s)."
    )
    return ProjectGraphReport(
        file_count=len(files),
        edge_count=edge_count,
        cycles=tuple(cycles),
        entrypoints=entrypoints,
        hotspots=hotspots,
        nodes=tuple(nodes),
        summary=summary,
    )
