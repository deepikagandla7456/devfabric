"""Semantic code search engine for DevFabric.

Indexes functions, classes, and modules across Python, JavaScript, and
TypeScript using AST/structural extraction and semantic concept expansion so
natural-language queries match relevant functionality even when exact identifier
names differ.
"""

from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass, field
from typing import Any, Optional

# Semantic concept clusters mapping high-level intent to related code terms.
SEMANTIC_CONCEPTS: dict[str, set[str]] = {
    "authentication": {
        "auth", "authenticate", "login", "logout", "signin", "signup", "password",
        "passwd", "credential", "credentials", "token", "jwt", "bearer", "oauth",
        "session", "hmac", "signature", "verify", "permission", "role", "rbac",
    },
    "database": {
        "db", "database", "sql", "sqlite", "postgres", "mysql", "query", "select",
        "insert", "update", "delete", "orm", "table", "row", "record", "cursor",
        "connection", "pool", "transaction", "migration",
    },
    "networking": {
        "http", "https", "request", "response", "fetch", "axios", "httpx", "url",
        "uri", "endpoint", "api", "client", "server", "socket", "webhook", "header",
        "status", "timeout", "rest", "graphql",
    },
    "resilience": {
        "retry", "retries", "backoff", "attempt", "attempts", "circuit", "fallback",
        "recover", "timeout", "resilient", "rate", "limit", "throttle",
    },
    "caching": {
        "cache", "cached", "memoize", "lru", "ttl", "expire", "evict", "redis",
        "memory", "store", "lookup",
    },
    "parsing": {
        "parse", "parser", "json", "yaml", "xml", "csv", "serialize", "deserialize",
        "encode", "decode", "marshal", "unmarshal", "loads", "dumps", "stringify",
        "format", "regex", "tokenize", "ast",
    },
    "validation": {
        "validate", "validator", "sanitize", "clean", "normalize", "check",
        "schema", "constraint", "assert", "guard", "raise", "error", "exception",
    },
    "filesystem": {
        "file", "files", "path", "dir", "directory", "read", "write", "open",
        "save", "load", "disk", "stream", "buffer", "fs",
    },
    "concurrency": {
        "async", "await", "concurrent", "parallel", "thread", "process", "task",
        "worker", "queue", "lock", "mutex", "promise", "future",
    },
}

_TERM_TO_CONCEPTS: dict[str, set[str]] = {}
for _concept, _words in SEMANTIC_CONCEPTS.items():
    _TERM_TO_CONCEPTS.setdefault(_concept, set()).add(_concept)
    for _w in _words:
        _TERM_TO_CONCEPTS.setdefault(_w, set()).add(_concept)

_STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "to", "of", "in", "on", "with",
    "by", "from", "is", "are", "that", "this", "it", "as", "at", "be", "do",
    "code", "function", "method", "class", "def", "return", "self", "cls",
    "const", "let", "var", "none", "null", "true", "false",
}


@dataclass
class SemanticUnit:
    """Indexed code unit with extracted structural and semantic features."""

    path: str
    language: str
    symbol: str
    kind: str
    start_line: int
    end_line: int
    code: str
    docstring: str = ""
    calls: list[str] = field(default_factory=list)
    tokens: list[str] = field(default_factory=list)
    concepts: set[str] = field(default_factory=set)


def split_identifier_tokens(text: str) -> list[str]:
    """Split camelCase, PascalCase, snake_case, and prose into normalized lowercase tokens."""
    expanded = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    raw_tokens = re.findall(r"[A-Za-z][A-Za-z0-9]*", expanded)
    return [
        tok.lower()
        for tok in raw_tokens
        if len(tok) >= 2 and tok.lower() not in _STOPWORDS
    ]


def infer_concepts(tokens: list[str]) -> set[str]:
    """Map tokens to semantic concept labels."""
    concepts: set[str] = set()
    for tok in tokens:
        if tok in _TERM_TO_CONCEPTS:
            concepts.update(_TERM_TO_CONCEPTS[tok])
    return concepts


def _extract_python_units(path: str, code: str) -> list[SemanticUnit]:
    units: list[SemanticUnit] = []
    lines = code.splitlines()
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return _extract_fallback_unit(path, "python", code)

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = node.lineno
            end = getattr(node, "end_lineno", start)
            snippet = "\n".join(lines[start - 1 : end])
            doc = ast.get_docstring(node) or ""
            calls: list[str] = []
            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    if isinstance(child.func, ast.Name):
                        calls.append(child.func.id)
                    elif isinstance(child.func, ast.Attribute):
                        calls.append(child.func.attr)

            tokens = split_identifier_tokens(f"{node.name} {doc} {' '.join(calls)} {snippet}")
            concepts = infer_concepts(tokens)
            if isinstance(node, ast.AsyncFunctionDef):
                concepts.add("concurrency")

            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            units.append(
                SemanticUnit(
                    path=path,
                    language="python",
                    symbol=node.name,
                    kind=kind,
                    start_line=start,
                    end_line=end,
                    code=snippet,
                    docstring=doc,
                    calls=calls,
                    tokens=tokens,
                    concepts=concepts,
                )
            )

    return units or _extract_fallback_unit(path, "python", code)


def _extract_generic_units(path: str, language: str, code: str) -> list[SemanticUnit]:
    units: list[SemanticUnit] = []
    lines = code.splitlines()
    fn_pattern = re.compile(
        r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\("
        r"|^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>"
        r"|^\s*(?:export\s+)?class\s+([A-Za-z_$][\w$]*)\b"
    )

    i = 0
    while i < len(lines):
        match = fn_pattern.match(lines[i])
        if not match:
            i += 1
            continue

        symbol = match.group(1) or match.group(2) or match.group(3) or "anonymous"
        kind = "class" if match.group(3) else "function"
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

        snippet = "\n".join(lines[start_line - 1 : end_line])
        tokens = split_identifier_tokens(f"{symbol} {snippet}")
        concepts = infer_concepts(tokens)
        if "async" in lines[i]:
            concepts.add("concurrency")

        units.append(
            SemanticUnit(
                path=path,
                language=language,
                symbol=symbol,
                kind=kind,
                start_line=start_line,
                end_line=end_line,
                code=snippet,
                tokens=tokens,
                concepts=concepts,
            )
        )
        i = max(end_line, i + 1)

    return units or _extract_fallback_unit(path, language, code)


def _extract_fallback_unit(path: str, language: str, code: str) -> list[SemanticUnit]:
    lines = code.splitlines()
    if not code.strip():
        return []
    tokens = split_identifier_tokens(f"{path} {code}")
    return [
        SemanticUnit(
            path=path,
            language=language,
            symbol="<module>",
            kind="module",
            start_line=1,
            end_line=max(len(lines), 1),
            code=code,
            tokens=tokens,
            concepts=infer_concepts(tokens),
        )
    ]


def extract_semantic_units(path: str, language: str, code: str) -> list[SemanticUnit]:
    """Extract indexable semantic units from a source file."""
    lang = language.strip().lower()
    if lang == "python":
        return _extract_python_units(path, code)
    return _extract_generic_units(path, lang, code)


def search_codebase(
    *,
    query: str,
    sources: list[tuple[str, str, str]],
    limit: int = 10,
    min_score: float = 0.05,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Search code units using lexical + semantic concept similarity.

    Args:
        query: Natural-language or identifier search query.
        sources: List of ``(path, language, code)`` tuples.
        limit: Maximum number of results to return.
        min_score: Minimum relevance score threshold in ``[0.0, 1.0]``.
    """
    units: list[SemanticUnit] = []
    for path, language, code in sources:
        units.extend(extract_semantic_units(path, language, code))

    query_tokens = split_identifier_tokens(query)
    query_token_set = set(query_tokens)
    query_concepts = infer_concepts(query_tokens)

    # Document frequency for IDF weighting across indexed units
    df: dict[str, int] = {}
    for unit in units:
        for tok in set(unit.tokens):
            df[tok] = df.get(tok, 0) + 1
    num_units = max(len(units), 1)

    scored: list[dict[str, Any]] = []
    for unit in units:
        unit_token_set = set(unit.tokens)
        symbol_tokens = set(split_identifier_tokens(unit.symbol))
        doc_tokens = set(split_identifier_tokens(unit.docstring))

        # 1. Weighted lexical overlap (TF-IDF style)
        lexical_score = 0.0
        max_possible_lexical = 0.0
        for qtok in query_token_set:
            idf = math.log((num_units + 1) / (df.get(qtok, 0) + 1)) + 1.0
            max_possible_lexical += idf
            if qtok in unit_token_set:
                lexical_score += idf
            if qtok in symbol_tokens:
                lexical_score += 0.6 * idf
            if qtok in doc_tokens:
                lexical_score += 0.3 * idf

        lexical_norm = min(lexical_score / max(max_possible_lexical, 1.0), 1.0)

        # 2. Semantic concept overlap
        matched_concepts = sorted(query_concepts & unit.concepts)
        concept_norm = (
            len(matched_concepts) / len(query_concepts)
            if query_concepts
            else 0.0
        )

        # Combined semantic relevance score
        combined = (
            0.55 * concept_norm + 0.45 * lexical_norm
            if query_concepts
            else lexical_norm
        )
        score = round(min(combined, 1.0), 3)

        if score < min_score:
            continue

        summary = (
            unit.docstring.splitlines()[0].strip()
            if unit.docstring
            else f"{unit.kind.capitalize()} `{unit.symbol}` in {unit.path}"
        )
        scored.append(
            {
                "path": unit.path,
                "language": unit.language,
                "symbol": unit.symbol,
                "kind": unit.kind,
                "start_line": unit.start_line,
                "end_line": unit.end_line,
                "score": score,
                "matched_concepts": matched_concepts,
                "summary": summary,
                "snippet": unit.code,
            }
        )

    scored.sort(key=lambda item: (-item["score"], item["path"], item["start_line"]))
    results = scored[: max(limit, 1)]

    metadata: dict[str, Any] = {
        "provider": "local-semantic-search",
        "indexed_units": len(units),
        "query_concepts": sorted(query_concepts),
        "result_count": len(results),
    }
    return results, metadata
