"""Code snippet library and reusable pattern / extraction detector."""

from __future__ import annotations

import ast
import hashlib
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any, Optional


@dataclass
class SnippetEntry:
    """Reusable code snippet stored in the DevFabric snippet library."""

    id: str
    name: str
    language: str
    code: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "language": self.language,
            "code": self.code,
            "description": self.description,
            "tags": list(self.tags),
            "created_at": self.created_at,
        }


@dataclass
class CodeBlock:
    """Normalized code unit extracted from source code for reuse analysis."""

    path: str
    language: str
    symbol: str
    start_line: int
    end_line: int
    raw_code: str
    normalized: str
    fingerprint: str
    param_count: int = 0


def _default_starter_snippets() -> list[SnippetEntry]:
    return [
        SnippetEntry(
            id="py-safe-json-loads",
            name="safe_json_loads",
            language="python",
            description="Parse JSON strings with a fallback default instead of raising ValueError.",
            tags=["json", "parsing", "utility"],
            code=(
                "import json\n\n"
                "def safe_json_loads(raw: str, default=None):\n"
                "    try:\n"
                "        return json.loads(raw)\n"
                "    except (TypeError, ValueError):\n"
                "        return default\n"
            ),
        ),
        SnippetEntry(
            id="py-retry-operation",
            name="retry_operation",
            language="python",
            description="Retry a callable with bounded attempts.",
            tags=["retry", "resilience", "utility"],
            code=(
                "def retry_operation(fn, attempts: int = 3):\n"
                "    last_error = None\n"
                "    for _ in range(attempts):\n"
                "        try:\n"
                "            return fn()\n"
                "        except Exception as exc:\n"
                "            last_error = exc\n"
                "    raise last_error\n"
            ),
        ),
        SnippetEntry(
            id="js-debounce",
            name="debounce",
            language="javascript",
            description="Delay invoking a callback until wait milliseconds have elapsed.",
            tags=["timing", "utility", "frontend"],
            code=(
                "export function debounce(fn, wait = 200) {\n"
                "  let timer = null;\n"
                "  return (...args) => {\n"
                "    clearTimeout(timer);\n"
                "    timer = setTimeout(() => fn(...args), wait);\n"
                "  };\n"
                "}\n"
            ),
        ),
    ]


class SnippetLibrary:
    """In-memory library of reusable code snippets."""

    def __init__(self, seed_defaults: bool = True) -> None:
        self._entries: dict[str, SnippetEntry] = {}
        if seed_defaults:
            for entry in _default_starter_snippets():
                self._entries[entry.id] = entry

    def list(
        self,
        *,
        language: Optional[str] = None,
        tag: Optional[str] = None,
    ) -> list[SnippetEntry]:
        items = list(self._entries.values())
        if language:
            lang = language.strip().lower()
            items = [item for item in items if item.language.lower() == lang]
        if tag:
            target_tag = tag.strip().lower()
            items = [
                item
                for item in items
                if any(t.lower() == target_tag for t in item.tags)
            ]
        return items

    def get(self, snippet_id: str) -> Optional[SnippetEntry]:
        return self._entries.get(snippet_id)

    def add(
        self,
        *,
        name: str,
        language: str,
        code: str,
        description: str = "",
        tags: Optional[list[str]] = None,
        snippet_id: Optional[str] = None,
    ) -> SnippetEntry:
        entry_id = snippet_id or f"snip-{uuid.uuid4().hex[:8]}"
        entry = SnippetEntry(
            id=entry_id,
            name=name.strip(),
            language=language.strip().lower(),
            code=code,
            description=description.strip(),
            tags=[t.strip() for t in (tags or []) if t.strip()],
        )
        self._entries[entry.id] = entry
        return entry

    def delete(self, snippet_id: str) -> bool:
        return self._entries.pop(snippet_id, None) is not None


class _AstNormalizer(ast.NodeTransformer):
    """Normalize Python AST identifiers and function names for structural comparison."""

    def __init__(self) -> None:
        self._var_map: dict[str, str] = {}

    def _alias(self, name: str) -> str:
        if name not in self._var_map:
            self._var_map[name] = f"v{len(self._var_map)}"
        return self._var_map[name]

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        node.name = "fn"
        self.generic_visit(node)
        return node

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
        node.name = "fn"
        self.generic_visit(node)
        return node

    def visit_arg(self, node: ast.arg) -> ast.AST:
        node.arg = self._alias(node.arg)
        node.annotation = None
        return node

    def visit_Name(self, node: ast.Name) -> ast.AST:
        if node.id not in {"True", "False", "None", "len", "range", "Exception", "ValueError", "TypeError"}:
            node.id = self._alias(node.id)
        return node


def _normalize_text_code(code: str) -> str:
    """Normalize whitespace and comments for language-agnostic token comparison."""
    without_comments = re.sub(r"#.*$|//.*$", "", code, flags=re.MULTILINE)
    tokens = re.findall(r"[A-Za-z_]\w*|\d+|[^\s\w]", without_comments)
    return " ".join(tokens)


def _normalize_python_node(node: ast.AST) -> str:
    cloned = ast.fix_missing_locations(ast.parse(ast.unparse(node)))
    normalized_tree = _AstNormalizer().visit(cloned)
    return ast.dump(normalized_tree, include_attributes=False)


def _fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _extract_python_blocks(path: str, code: str) -> list[CodeBlock]:
    blocks: list[CodeBlock] = []
    lines = code.splitlines()
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return blocks

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = node.lineno
            end = getattr(node, "end_lineno", start)
            if end - start + 1 < 2:
                continue
            raw = "\n".join(lines[start - 1 : end])
            norm = _normalize_python_node(node)
            blocks.append(
                CodeBlock(
                    path=path,
                    language="python",
                    symbol=node.name,
                    start_line=start,
                    end_line=end,
                    raw_code=raw,
                    normalized=norm,
                    fingerprint=_fingerprint(norm),
                    param_count=len(node.args.args),
                )
            )
    return blocks


def _extract_generic_blocks(path: str, language: str, code: str) -> list[CodeBlock]:
    blocks: list[CodeBlock] = []
    lines = code.splitlines()
    fn_pattern = re.compile(
        r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)"
        r"|^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(([^)]*)\)\s*=>"
    )

    i = 0
    while i < len(lines):
        match = fn_pattern.match(lines[i])
        if not match:
            i += 1
            continue

        symbol = match.group(1) or match.group(3) or "anonymous"
        params = (match.group(2) or match.group(4) or "").strip()
        param_count = len([p for p in params.split(",") if p.strip()]) if params else 0

        start_line = i + 1
        brace_depth = 0
        seen_brace = False
        end_line = start_line

        for j in range(i, len(lines)):
            for ch in lines[j]:
                if ch == "{":
                    brace_depth += 1
                    seen_brace = True
                elif ch == "}":
                    brace_depth -= 1
            end_line = j + 1
            if seen_brace and brace_depth <= 0:
                break

        if end_line - start_line + 1 >= 2:
            raw = "\n".join(lines[start_line - 1 : end_line])
            # Normalize function name out so structurally identical helpers match
            body_only = re.sub(
                r"\b" + re.escape(symbol) + r"\b", "fn", raw, count=1
            )
            norm = _normalize_text_code(body_only)
            blocks.append(
                CodeBlock(
                    path=path,
                    language=language,
                    symbol=symbol,
                    start_line=start_line,
                    end_line=end_line,
                    raw_code=raw,
                    normalized=norm,
                    fingerprint=_fingerprint(norm),
                    param_count=param_count,
                )
            )
        i = max(end_line, i + 1)

    return blocks


def extract_code_blocks(path: str, language: str, code: str) -> list[CodeBlock]:
    """Extract candidate function/block units from source code."""
    lang = language.strip().lower()
    if lang == "python":
        return _extract_python_blocks(path, code)
    return _extract_generic_blocks(path, lang, code)


def _suggested_library_module(language: str) -> str:
    if language == "python":
        return "utils/shared_helpers.py"
    if language == "typescript":
        return "src/lib/sharedHelpers.ts"
    return "src/lib/sharedHelpers.js"


def detect_reusable_patterns(
    sources: list[tuple[str, str, str]],
    library: SnippetLibrary,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Identify duplicate/reusable patterns and suggest library extraction.

    Args:
        sources: List of ``(path, language, code)`` tuples.
        library: Existing ``SnippetLibrary`` to match against.

    Returns:
        ``(findings, metadata)``
    """
    all_blocks: list[CodeBlock] = []
    for path, language, code in sources:
        all_blocks.extend(extract_code_blocks(path, language, code))

    findings: list[dict[str, Any]] = []
    matched_block_keys: set[tuple[str, int]] = set()

    # 1. Detect duplicate or structurally identical blocks across functions/files
    by_fingerprint: dict[tuple[str, str], list[CodeBlock]] = {}
    for block in all_blocks:
        by_fingerprint.setdefault((block.language, block.fingerprint), []).append(block)

    for (_lang, _fp), group in by_fingerprint.items():
        if len(group) < 2:
            continue
        primary = group[0]
        for b in group:
            matched_block_keys.add((b.path, b.start_line))

        names = ", ".join(sorted({b.symbol for b in group}))
        module_path = _suggested_library_module(primary.language)
        findings.append(
            {
                "kind": "duplicate_pattern",
                "title": f"Repeated logic across {len(group)} function(s): {names}",
                "language": primary.language,
                "similarity": 1.0,
                "locations": [
                    {
                        "path": b.path,
                        "symbol": b.symbol,
                        "start_line": b.start_line,
                        "end_line": b.end_line,
                    }
                    for b in group
                ],
                "suggested_name": f"shared_{primary.symbol}",
                "suggested_module": module_path,
                "suggestion": (
                    f"Extract the shared logic from {names} into a reusable helper "
                    f"in `{module_path}` and save it to the snippet library."
                ),
                "extracted_snippet": primary.raw_code,
                "matched_snippet_id": None,
            }
        )

    # 2. Match blocks against existing snippets in the library
    for block in all_blocks:
        candidates = library.list(language=block.language)
        best_entry: Optional[SnippetEntry] = None
        best_score = 0.0

        block_tokens = _normalize_text_code(block.raw_code)
        for entry in candidates:
            if entry.name == block.symbol:
                score = 0.95
            else:
                entry_tokens = _normalize_text_code(entry.code)
                score = SequenceMatcher(None, block_tokens, entry_tokens).ratio()
            if score > best_score:
                best_score = score
                best_entry = entry

        if best_entry is not None and best_score >= 0.72:
            matched_block_keys.add((block.path, block.start_line))
            findings.append(
                {
                    "kind": "library_match",
                    "title": f"`{block.symbol}` matches library snippet `{best_entry.name}`",
                    "language": block.language,
                    "similarity": round(best_score, 2),
                    "locations": [
                        {
                            "path": block.path,
                            "symbol": block.symbol,
                            "start_line": block.start_line,
                            "end_line": block.end_line,
                        }
                    ],
                    "suggested_name": best_entry.name,
                    "suggested_module": _suggested_library_module(block.language),
                    "suggestion": (
                        f"Reuse existing library snippet `{best_entry.name}` "
                        f"({best_entry.id}) instead of maintaining a local copy."
                    ),
                    "extracted_snippet": best_entry.code,
                    "matched_snippet_id": best_entry.id,
                }
            )

    # 3. Suggest extraction for standalone multi-line utility functions not yet in library
    for block in all_blocks:
        if (block.path, block.start_line) in matched_block_keys:
            continue
        line_span = block.end_line - block.start_line + 1
        if line_span >= 4 and block.param_count >= 1:
            module_path = _suggested_library_module(block.language)
            findings.append(
                {
                    "kind": "extract_candidate",
                    "title": f"`{block.symbol}` is a candidate for library extraction",
                    "language": block.language,
                    "similarity": 0.0,
                    "locations": [
                        {
                            "path": block.path,
                            "symbol": block.symbol,
                            "start_line": block.start_line,
                            "end_line": block.end_line,
                        }
                    ],
                    "suggested_name": block.symbol,
                    "suggested_module": module_path,
                    "suggestion": (
                        f"Consider extracting `{block.symbol}` ({line_span} lines, "
                        f"{block.param_count} parameter(s)) into `{module_path}` for reuse."
                    ),
                    "extracted_snippet": block.raw_code,
                    "matched_snippet_id": None,
                }
            )

    metadata: dict[str, Any] = {
        "provider": "local-analyzer",
        "analyzed_blocks": len(all_blocks),
        "library_size": len(library.list()),
        "finding_count": len(findings),
    }
    return findings, metadata
