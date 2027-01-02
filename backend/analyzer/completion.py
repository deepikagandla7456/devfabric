"""Context-aware code block completion suggestions for DevFabric.

Uses an optional OpenAI-compatible provider (via ``backend.providers``) when
configured, and always falls back cleanly to a deterministic, project-aware
local completion engine so completions work out of the box with no API key.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence

from backend.providers import ModelProvider, ProviderError, get_model_provider

CompletionKind = Literal[
    "block",
    "function",
    "error_handling",
    "test",
    "endpoint",
    "docstring",
    "pattern",
]

_PY_DEF_RE = re.compile(r"^(\s*)(async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)")
_PY_CLASS_RE = re.compile(r"^(\s*)class\s+([A-Za-z_][A-Za-z0-9_]*)")
_PY_IMPORT_RE = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))")
_JS_FUNC_RE = re.compile(r"(?:async\s+)?(?:function\s+([A-Za-z_$][\w$]*)|const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\()")
_JS_IMPORT_RE = re.compile(r"""import\s+.*?from\s+['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\)""")

_COMPLETION_SYSTEM_PROMPT = (
    "You are DevFabric's code completion engine. Given code before and after the cursor "
    "plus project context, return ONLY a valid JSON array of up to the requested number "
    "of completion objects. Each object must have keys: "
    "'title' (string), 'kind' (one of block, function, error_handling, test, endpoint, docstring, pattern), "
    "'code' (string to insert at the cursor), 'description' (string), and 'confidence' (number 0-1)."
)


@dataclass(frozen=True)
class ContextFileSnippet:
    """Optional snippet from another file in the same project."""

    path: str
    content: str


@dataclass(frozen=True)
class ContextSummary:
    """Extracted local & project context surrounding the cursor."""

    language: str
    file_path: str
    cursor_line: int
    indent: str
    detected_symbols: tuple[str, ...]
    detected_imports: tuple[str, ...]
    detected_frameworks: tuple[str, ...]
    prefix_tail: str
    suffix_head: str


@dataclass(frozen=True)
class CompletionSuggestion:
    """A single context-aware code block completion."""

    id: str
    title: str
    code: str
    kind: CompletionKind
    confidence: float
    source: Literal["llm", "local-context"]
    description: str = ""


@dataclass(frozen=True)
class CompletionReport:
    """Structured response containing ranked code block suggestions."""

    language: str
    provider: str
    model: Optional[str]
    fallback_used: bool
    context: ContextSummary
    suggestions: tuple[CompletionSuggestion, ...]
    metadata: dict[str, object] = field(default_factory=dict)


def _indent_block(text: str, indent: str) -> str:
    return "\n".join((f"{indent}{line}" if line else "") for line in text.splitlines())


def _detect_frameworks(imports: Sequence[str], combined_code: str) -> tuple[str, ...]:
    lower_imports = " ".join(imports).lower()
    lower_code = combined_code.lower()
    detected: list[str] = []

    checks = (
        ("fastapi", ("fastapi", "apirouter", "@app.", "@router.")),
        ("pytest", ("pytest", "def test_")),
        ("pydantic", ("pydantic", "basemodel")),
        ("asyncio", ("asyncio", "async def")),
        ("react", ("react", "usestate", "useeffect")),
        ("express", ("express", "req, res")),
        ("jest", ("describe(", "expect(")),
    )
    for name, markers in checks:
        if any(m in lower_imports or m in lower_code for m in markers):
            detected.append(name)
    return tuple(detected)


def extract_completion_context(
    prefix: str,
    suffix: str = "",
    *,
    language: str = "python",
    file_path: str = "",
    context_files: Sequence[ContextFileSnippet] = (),
) -> ContextSummary:
    """Extract indentation, symbols, imports, and frameworks around the cursor."""
    norm_lang = language.strip().lower() or "python"
    prefix_lines = prefix.splitlines()
    cursor_line = max(1, len(prefix_lines))
    last_line = prefix_lines[-1] if prefix_lines else ""
    indent_match = re.match(r"^(\s*)", last_line)
    indent = indent_match.group(1) if indent_match else ""

    combined_sources = "\n".join(
        [prefix, suffix, *(snippet.content[:2000] for snippet in context_files)]
    )

    symbols: list[str] = []
    imports: list[str] = []

    if norm_lang == "python":
        for line in combined_sources.splitlines():
            dm = _PY_DEF_RE.match(line)
            if dm and dm.group(3) not in symbols:
                symbols.append(dm.group(3))
            cm = _PY_CLASS_RE.match(line)
            if cm and cm.group(2) not in symbols:
                symbols.append(cm.group(2))
            im = _PY_IMPORT_RE.match(line)
            if im:
                mod = im.group(1) or im.group(2)
                if mod and mod not in imports:
                    imports.append(mod)
    else:
        for line in combined_sources.splitlines():
            fm = _JS_FUNC_RE.search(line)
            if fm:
                name = fm.group(1) or fm.group(2)
                if name and name not in symbols:
                    symbols.append(name)
            im = _JS_IMPORT_RE.search(line)
            if im:
                mod = im.group(1) or im.group(2)
                if mod and mod not in imports:
                    imports.append(mod)

    frameworks = _detect_frameworks(imports, combined_sources)
    prefix_tail = "\n".join(prefix_lines[-12:])
    suffix_head = "\n".join(suffix.splitlines()[:6])

    return ContextSummary(
        language=norm_lang,
        file_path=file_path.strip(),
        cursor_line=cursor_line,
        indent=indent,
        detected_symbols=tuple(symbols[:15]),
        detected_imports=tuple(imports[:15]),
        detected_frameworks=frameworks,
        prefix_tail=prefix_tail,
        suffix_head=suffix_head,
    )


def _local_python_completions(
    prefix: str,
    ctx: ContextSummary,
    max_suggestions: int,
) -> list[CompletionSuggestion]:
    suggestions: list[CompletionSuggestion] = []
    lines = prefix.splitlines()
    last_non_empty = next((ln for ln in reversed(lines) if ln.strip()), "")
    stripped = last_non_empty.strip()
    base_indent = re.match(r"^(\s*)", last_non_empty).group(1) if last_non_empty else ""  # type: ignore[union-attr]
    body_indent = base_indent + "    "

    def_match = _PY_DEF_RE.match(last_non_empty)
    class_match = _PY_CLASS_RE.match(last_non_empty)

    # 1. After a function definition header
    if def_match and stripped.endswith(":"):
        is_async = bool(def_match.group(2))
        func_name = def_match.group(3)
        raw_params = def_match.group(4).strip()
        param_names = [
            p.split(":")[0].split("=")[0].strip().lstrip("*")
            for p in raw_params.split(",")
            if p.strip() and p.strip() not in ("self", "cls")
        ]

        if func_name.startswith("test_") or "pytest" in ctx.detected_frameworks:
            call_args = ", ".join(param_names)
            body = (
                f'"""Verify {func_name} behavior."""\n'
                "# Arrange\n"
                "# Act\n"
                f"# result = {func_name}({call_args})\n"
                "# Assert\n"
                "assert True  # TODO: replace with concrete assertion"
            )
            suggestions.append(
                CompletionSuggestion(
                    id="py-pytest-body",
                    title=f"Pytest arrange-act-assert body for {func_name}",
                    code=_indent_block(body, body_indent),
                    kind="test",
                    confidence=0.88,
                    source="local-context",
                    description="Test scaffold matching pytest conventions in this file.",
                )
            )
        elif "fastapi" in ctx.detected_frameworks and is_async:
            body = (
                f'"""Handle {func_name} request."""\n'
                "try:\n"
                "    return {'status': 'ok'}\n"
                "except ValueError as exc:\n"
                "    raise HTTPException(status_code=422, detail=str(exc)) from exc"
            )
            suggestions.append(
                CompletionSuggestion(
                    id="py-fastapi-handler",
                    title=f"FastAPI handler body for {func_name}",
                    code=_indent_block(body, body_indent),
                    kind="endpoint",
                    confidence=0.85,
                    source="local-context",
                    description="Async FastAPI handler with structured error mapping.",
                )
            )

        guard_lines = [f'"""{func_name.replace("_", " ").capitalize()}."""']
        if param_names:
            first = param_names[0]
            guard_lines.extend(
                [
                    f"if {first} is None:",
                    f'    raise ValueError("{first} must not be None.")',
                ]
            )
        guard_lines.append("return None  # TODO: implement logic")
        suggestions.append(
            CompletionSuggestion(
                id="py-guarded-body",
                title=f"Guarded function body for {func_name}",
                code=_indent_block("\n".join(guard_lines), body_indent),
                kind="function",
                confidence=0.82,
                source="local-context",
                description="Adds docstring, input guard, and explicit return placeholder.",
            )
        )

    # 2. After a class definition header
    elif class_match and stripped.endswith(":"):
        cls_name = class_match.group(2)
        body = (
            f'"""Represents {cls_name}."""\n\n'
            "def __init__(self) -> None:\n"
            "    pass\n\n"
            "def __repr__(self) -> str:\n"
            f'    return f"{cls_name}()"'
        )
        suggestions.append(
            CompletionSuggestion(
                id="py-class-scaffold",
                title=f"Initializer and __repr__ for {cls_name}",
                code=_indent_block(body, body_indent),
                kind="block",
                confidence=0.84,
                source="local-context",
                description="Standard Python class scaffold with docstring and repr.",
            )
        )

    # 3. After `try:` block
    elif stripped == "try:" or stripped.startswith("try:"):
        block = (
            "except Exception as exc:\n"
            "    logging.exception('Unexpected error: %s', exc)\n"
            "    raise"
        )
        suggestions.append(
            CompletionSuggestion(
                id="py-except-block",
                title="Safe except handler with logging",
                code=_indent_block(block, base_indent),
                kind="error_handling",
                confidence=0.9,
                source="local-context",
                description="Avoids bare or silent except blocks by logging and re-raising.",
            )
        )

    # 4. General context-aware fallback block
    if not suggestions:
        ref = ctx.detected_symbols[-1] if ctx.detected_symbols else "value"
        fallback_code = (
            "def _helper(data: object) -> object:\n"
            f'    """Process {ref} safely."""\n'
            "    if data is None:\n"
            '        raise ValueError("data must not be None.")\n'
            "    return data"
        )
        suggestions.append(
            CompletionSuggestion(
                id="py-context-helper",
                title=f"Typed helper block referencing {ref}",
                code=_indent_block(fallback_code, ctx.indent),
                kind="pattern",
                confidence=0.65,
                source="local-context",
                description="General typed helper pattern adapted to file context.",
            )
        )

    return suggestions[:max_suggestions]


def _local_js_ts_completions(
    prefix: str,
    ctx: ContextSummary,
    max_suggestions: int,
) -> list[CompletionSuggestion]:
    suggestions: list[CompletionSuggestion] = []
    lines = prefix.splitlines()
    last_non_empty = next((ln for ln in reversed(lines) if ln.strip()), "")
    stripped = last_non_empty.strip()
    base_indent = re.match(r"^(\s*)", last_non_empty).group(1) if last_non_empty else ""  # type: ignore[union-attr]
    body_indent = base_indent + "  "

    if stripped.endswith("try {") or stripped == "try{":
        block = (
            "} catch (error) {\n"
            "  console.error('Operation failed:', error);\n"
            "  throw error;\n"
            "}"
        )
        suggestions.append(
            CompletionSuggestion(
                id="js-catch-block",
                title="Catch block with error logging",
                code=_indent_block(block, base_indent),
                kind="error_handling",
                confidence=0.9,
                source="local-context",
                description="Structured catch block matching JS/TS best practices.",
            )
        )
    elif "react" in ctx.detected_frameworks and ("useEffect" in last_non_empty or stripped.endswith("=> {")):
        block = (
            "let cancelled = false;\n"
            "async function load() {\n"
            "  try {\n"
            "    // TODO: fetch data\n"
            "  } catch (error) {\n"
            "    if (!cancelled) {\n"
            "      console.error(error);\n"
            "    }\n"
            "  }\n"
            "}\n"
            "load();\n"
            "return () => {\n"
            "  cancelled = true;\n"
            "};"
        )
        suggestions.append(
            CompletionSuggestion(
                id="js-react-effect",
                title="Cancellation-safe React effect block",
                code=_indent_block(block, body_indent),
                kind="pattern",
                confidence=0.84,
                source="local-context",
                description="Prevents state updates after unmount inside async effects.",
            )
        )
    elif "express" in ctx.detected_frameworks and stripped.endswith("{"):
        block = (
            "try {\n"
            "  return res.status(200).json({ ok: true });\n"
            "} catch (error) {\n"
            "  return res.status(500).json({ detail: String(error) });\n"
            "}"
        )
        suggestions.append(
            CompletionSuggestion(
                id="js-express-handler",
                title="Express handler try/catch block",
                code=_indent_block(block, body_indent),
                kind="endpoint",
                confidence=0.82,
                source="local-context",
                description="Returns explicit JSON status codes on success and failure.",
            )
        )
    elif stripped.endswith("{"):
        block = (
            "if (!input) {\n"
            "  throw new Error('Input is required');\n"
            "}\n"
            "return input;"
        )
        suggestions.append(
            CompletionSuggestion(
                id="js-guard-block",
                title="Guarded function body",
                code=_indent_block(block, body_indent),
                kind="block",
                confidence=0.72,
                source="local-context",
                description="Adds an early guard check before returning.",
            )
        )

    if not suggestions:
        suggestions.append(
            CompletionSuggestion(
                id="js-helper-pattern",
                title="Async helper with error handling",
                code=_indent_block(
                    "async function handleItem(item) {\n"
                    "  if (item == null) {\n"
                    "    throw new Error('item is required');\n"
                    "  }\n"
                    "  return item;\n"
                    "}",
                    ctx.indent,
                ),
                kind="function",
                confidence=0.65,
                source="local-context",
                description="Reusable async helper template.",
            )
        )

    return suggestions[:max_suggestions]


def _try_provider_completions(
    ctx: ContextSummary,
    max_suggestions: int,
    provider: ModelProvider,
) -> tuple[Optional[list[CompletionSuggestion]], Optional[str], Optional[str]]:
    prompt = (
        f"Language: {ctx.language}\n"
        f"File: {ctx.file_path or 'untitled'}\n"
        f"Detected frameworks: {', '.join(ctx.detected_frameworks) or 'none'}\n"
        f"Symbols: {', '.join(ctx.detected_symbols) or 'none'}\n"
        f"Imports: {', '.join(ctx.detected_imports) or 'none'}\n"
        f"Max suggestions: {max_suggestions}\n\n"
        f"Code before cursor:\n```\n{ctx.prefix_tail}\n```\n\n"
        f"Code after cursor:\n```\n{ctx.suffix_head}\n```\n"
    )
    try:
        response = provider.complete(prompt, system_prompt=_COMPLETION_SYSTEM_PROMPT)
    except ProviderError as exc:
        return None, provider.model_name, str(exc)

    raw = response.content.strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

    try:
        parsed = json.loads(raw)
    except ValueError:
        return None, response.model, "Provider returned non-JSON completion payload."

    if not isinstance(parsed, list):
        return None, response.model, "Provider completion payload was not a JSON array."

    valid_kinds = {"block", "function", "error_handling", "test", "endpoint", "docstring", "pattern"}
    results: list[CompletionSuggestion] = []
    for idx, entry in enumerate(parsed[:max_suggestions], start=1):
        if not isinstance(entry, dict):
            continue
        code = entry.get("code")
        title = entry.get("title")
        if not isinstance(code, str) or not code.strip():
            continue
        kind = str(entry.get("kind", "block")).lower()
        if kind not in valid_kinds:
            kind = "block"
        try:
            conf = max(0.0, min(1.0, float(entry.get("confidence", 0.75))))
        except (TypeError, ValueError):
            conf = 0.75
        results.append(
            CompletionSuggestion(
                id=f"llm-{idx}",
                title=(title.strip() if isinstance(title, str) and title.strip() else f"Suggestion {idx}"),
                code=code,
                kind=kind,  # type: ignore[arg-type]
                confidence=round(conf, 2),
                source="llm",
                description=str(entry.get("description", "")).strip(),
            )
        )

    if not results:
        return None, response.model, "Provider returned no usable completion items."
    return results, response.model, None


def generate_completions(
    prefix: str,
    suffix: str = "",
    *,
    language: str = "python",
    file_path: str = "",
    context_files: Sequence[ContextFileSnippet] = (),
    max_suggestions: int = 3,
    use_provider: bool = True,
    provider: Optional[ModelProvider] = None,
) -> CompletionReport:
    """Generate context-aware code block completions for the cursor position."""
    limit = max(1, min(5, max_suggestions))
    ctx = extract_completion_context(
        prefix,
        suffix,
        language=language,
        file_path=file_path,
        context_files=context_files,
    )

    fallback_used = False
    provider_error: Optional[str] = None
    active_model: Optional[str] = None

    if use_provider:
        active_provider = provider if provider is not None else get_model_provider()
        if active_provider.is_configured():
            llm_items, active_model, provider_error = _try_provider_completions(
                ctx, limit, active_provider
            )
            if llm_items:
                return CompletionReport(
                    language=ctx.language,
                    provider=active_provider.provider_name,
                    model=active_model,
                    fallback_used=False,
                    context=ctx,
                    suggestions=tuple(llm_items),
                    metadata={
                        "provider": active_provider.provider_name,
                        "model": active_model,
                        "suggestion_count": len(llm_items),
                    },
                )
            fallback_used = True

    if ctx.language == "python":
        local_items = _local_python_completions(prefix, ctx, limit)
    else:
        local_items = _local_js_ts_completions(prefix, ctx, limit)

    metadata: dict[str, object] = {
        "provider": "local-completion-engine",
        "suggestion_count": len(local_items),
        "fallback_used": fallback_used,
    }
    if provider_error:
        metadata["provider_error"] = provider_error

    return CompletionReport(
        language=ctx.language,
        provider="local-completion-engine",
        model=None,
        fallback_used=fallback_used,
        context=ctx,
        suggestions=tuple(local_items),
        metadata=metadata,
    )
