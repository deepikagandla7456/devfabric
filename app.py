#!/usr/bin/env python3
"""DevFabric API - FastAPI AI Developer Experience Platform.

Supports both optional OpenAI-compatible LLM providers (configured via
environment variables) and a deterministic local static analyzer fallback
so the API works out-of-the-box without external credentials.
"""

from __future__ import annotations

import ast
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

# Load local .env file if present (does not override existing env vars)
load_dotenv()

# --- Configuration ---
APP_VERSION = "0.2.0"
API_HOST = os.getenv("DEVFABRIC_API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("DEVFABRIC_API_PORT", "8000"))
API_DEBUG = os.getenv("DEVFABRIC_DEBUG", "False").lower() == "true"

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

_raw_cors = os.getenv("CORS_ORIGINS", "*").strip()
CORS_ORIGINS = ["*"] if _raw_cors == "*" else [o.strip() for o in _raw_cors.split(",") if o.strip()]

MAX_CODE_LENGTH = 50_000


# --- Pydantic Models ---
class CodeQuery(BaseModel):
    """Code analysis or debugging request."""

    code: str = Field(..., description="Source code to analyze")
    query: str = Field("explain", description="What to do with the code")
    context: str = Field("", description="Optional project or task context")
    language: str = Field(
        "python",
        description="Programming language (python, javascript, typescript, java, cpp, go)",
    )

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Source code must not be empty.")
        if len(value) > MAX_CODE_LENGTH:
            raise ValueError(f"Source code exceeds maximum length of {MAX_CODE_LENGTH} characters.")
        return value


class AIResponse(BaseModel):
    """Code explanation and quality response."""

    analysis: str = Field(..., description="Formatted analysis report")
    execution: str = Field("", description="Reserved for optional execution output")
    suggestions: list[str] = Field(default_factory=list, description="Actionable improvement suggestions")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Response metadata")


class TestGeneration(BaseModel):
    """Unit test generation request."""

    language: str = Field("python", description="Programming language")
    code: str = Field(..., description="Source code to generate tests for")
    framework: str = Field(
        "pytest",
        description="Testing framework (e.g. pytest, jest, junit, googletest, testing)",
    )

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Source code must not be empty.")
        if len(value) > MAX_CODE_LENGTH:
            raise ValueError(f"Source code exceeds maximum length of {MAX_CODE_LENGTH} characters.")
        return value


class TestGenerationResponse(BaseModel):
    """Generated unit tests response."""

    tests: list[str] = Field(default_factory=list, description="Generated test case snippets")
    count: int = Field(..., description="Number of generated test cases")
    language: str = Field(..., description="Programming language")
    framework: str = Field(..., description="Testing framework")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Response metadata")


class DebugIssue(BaseModel):
    """Structured debugging finding."""

    severity: str = Field(..., description="info, warning, or error")
    message: str = Field(..., description="Description of the potential issue")
    line: Optional[int] = Field(None, description="1-indexed line number if available")
    suggestion: str = Field("", description="Recommended fix or debugging step")


class DebugResponse(BaseModel):
    """Debugging analysis response."""

    issues: list[str] = Field(default_factory=list, description="Human-readable issue summaries")
    details: list[DebugIssue] = Field(default_factory=list, description="Structured issue details")
    count: int = Field(..., description="Number of detected issues")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Response metadata")


# --- FastAPI App ---
app = FastAPI(
    title="DevFabric AI Platform",
    description=(
        "Open-source AI-powered Developer Experience Platform for code understanding, "
        "debugging assistance, test generation, and code quality checks."
    ),
    version=APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=CORS_ORIGINS != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- API Routes ---
@app.get("/")
async def root():
    """Service overview endpoint."""
    return {
        "name": "DevFabric AI Platform",
        "version": APP_VERSION,
        "status": "running",
        "llm_configured": bool(OPENAI_API_KEY),
        "docs": "/docs",
        "endpoints": {
            "health": "/api/health",
            "explain": "/api/ai/explain",
            "generate_tests": "/api/ai/generate-tests",
            "debug": "/api/ai/debug",
        },
    }


@app.get("/api/health")
async def health():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "version": APP_VERSION,
        "llm_configured": bool(OPENAI_API_KEY),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/api/ai/explain", response_model=AIResponse)
async def explain_code(query: CodeQuery):
    """Explain code functionality and suggest code quality improvements."""
    try:
        analysis, suggestions, metadata = analyze_snippet(
            code=query.code,
            query=query.query,
            context=query.context,
            language=query.language.lower(),
        )
        metadata["query_type"] = query.query
        metadata["language"] = query.language.lower()
        metadata["code_length"] = len(query.code)
        metadata["line_count"] = len(query.code.splitlines())

        return AIResponse(
            analysis=analysis,
            suggestions=suggestions,
            metadata=metadata,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Analysis failed: {exc}") from exc


@app.post("/api/ai/generate-tests", response_model=TestGenerationResponse)
async def generate_tests(test_req: TestGeneration):
    """Generate unit test stubs and edge-case templates for submitted code."""
    try:
        language = test_req.language.lower()
        framework = test_req.framework.lower()
        tests, metadata = generate_test_cases(test_req.code, language, framework)
        metadata["code_length"] = len(test_req.code)

        return TestGenerationResponse(
            tests=tests,
            count=len(tests),
            language=language,
            framework=framework,
            metadata=metadata,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Test generation failed: {exc}") from exc


@app.post("/api/ai/debug", response_model=DebugResponse)
async def debug_code(query: CodeQuery):
    """Analyze code for potential bugs, anti-patterns, and syntax errors."""
    try:
        language = query.language.lower()
        details, metadata = find_bugs(query.code, query.query, query.context, language)
        issues = [
            f"[{item.severity.upper()}]"
            + (f" (Line {item.line})" if item.line else "")
            + f" {item.message}"
            + (f" — Suggestion: {item.suggestion}" if item.suggestion else "")
            for item in details
        ]
        metadata["language"] = language
        metadata["code_length"] = len(query.code)

        return DebugResponse(
            issues=issues,
            details=details,
            count=len(details),
            metadata=metadata,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Debugging analysis failed: {exc}") from exc


# --- AI Provider Boundary ---
def _call_llm_provider(prompt: str) -> tuple[Optional[str], Optional[str]]:
    """Call an optional OpenAI-compatible chat completions endpoint.

    Returns a tuple of ``(response_text, error_message)``.
    If no API key is configured, returns ``(None, None)``.
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None, None

    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

    try:
        response = httpx.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are DevFabric, a concise, accurate software engineering assistant. "
                            "Respond in clear markdown."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 700,
                "temperature": 0.2,
            },
            timeout=20.0,
        )
        response.raise_for_status()
        payload = response.json()
        content = payload["choices"][0]["message"]["content"].strip()
        return content, None
    except Exception as exc:
        return None, str(exc)


# --- Local Static Analyzers ---
def _build_python_suggestions(code: str, tree: ast.AST) -> list[str]:
    """Generate practical code-quality suggestions from a Python AST."""
    suggestions: list[str] = []
    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]

    missing_type_hints = [
        fn.name
        for fn in functions
        if fn.returns is None or any(arg.annotation is None for arg in fn.args.args if arg.arg != "self")
    ]
    if missing_type_hints:
        suggestions.append(
            f"Add type hints to improve readability and static checks: {', '.join(missing_type_hints[:5])}."
        )

    missing_docstrings = [node.name for node in [*functions, *classes] if ast.get_docstring(node) is None]
    if missing_docstrings:
        suggestions.append(
            f"Add docstrings for clearer API documentation: {', '.join(missing_docstrings[:5])}."
        )

    long_functions = [
        fn.name
        for fn in functions
        if getattr(fn, "end_lineno", fn.lineno) - fn.lineno > 30
    ]
    if long_functions:
        suggestions.append(
            f"Consider breaking down longer functions into smaller helpers: {', '.join(long_functions[:5])}."
        )

    has_try = any(isinstance(n, ast.Try) for n in ast.walk(tree))
    if functions and not has_try:
        suggestions.append("Add explicit error handling for invalid inputs or edge cases.")

    if "print(" in code and "logging" not in code:
        suggestions.append("Consider using Python's `logging` module instead of `print()` for production code.")

    if not suggestions:
        suggestions.append("Structure looks clean! Consider adding unit tests covering edge cases.")

    return suggestions


def _explain_python_locally(code: str, query: str, context: str) -> tuple[str, list[str]]:
    """Produce a structured AST-based explanation for Python code."""
    lines = code.splitlines()
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        report = (
            f"**Code Analysis Report (Local AST Analyzer)**\n\n"
            f"> Query: {query or 'Explain code'}\n\n"
            f"**Syntax Error Detected**\n"
            f"- Line {exc.lineno}: {exc.msg}\n"
            f"- Check indentation, colons, parentheses, or quotes around that line."
        )
        return report, [
            f"Fix syntax error on line {exc.lineno}: {exc.msg}.",
            "Re-run analysis after correcting syntax to inspect functions and classes.",
        ]

    imports: list[str] = []
    classes: list[str] = []
    functions: list[str] = []
    branches = 0

    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names = ", ".join(alias.name for alias in node.names)
            imports.append(f"{mod} ({names})" if mod else names)
        elif isinstance(node, ast.ClassDef):
            methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            doc = ast.get_docstring(node)
            summary = f" — {doc.splitlines()[0]}" if doc else ""
            method_text = f" [methods: {', '.join(methods)}]" if methods else ""
            classes.append(f"- `class {node.name}`{method_text}{summary}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            kind = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            args = ", ".join(arg.arg for arg in node.args.args)
            doc = ast.get_docstring(node)
            summary = f" — {doc.splitlines()[0]}" if doc else ""
            functions.append(f"- `{kind} {node.name}({args})`{summary}")

    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp)):
            branches += 1

    parts = [
        "**Code Analysis Report (Local AST Analyzer)**",
        f"\n> Query: {query or 'Explain code'}",
    ]
    if context:
        parts.append(f"> Context: {context}")

    parts.append(
        f"\n**Summary**\n"
        f"- Lines of code: {len(lines)}\n"
        f"- Imports: {len(imports)}\n"
        f"- Classes: {len(classes)}\n"
        f"- Top-level functions: {len(functions)}\n"
        f"- Control-flow branches (approx. complexity): {branches}"
    )

    if imports:
        parts.append("\n**Imports**\n" + "\n".join(f"- `{imp}`" for imp in imports[:10]))
    if classes:
        parts.append("\n**Classes**\n" + "\n".join(classes[:10]))
    if functions:
        parts.append("\n**Functions**\n" + "\n".join(functions[:15]))
    if not classes and not functions:
        parts.append("\n**Structure**\n- Script-level statements (no top-level classes or functions detected).")

    suggestions = _build_python_suggestions(code, tree)
    return "\n".join(parts), suggestions


def _normalize_language(language: str) -> str:
    """Normalize language identifiers (e.g. c++ -> cpp)."""
    normalized = (language or "python").strip().lower()
    if normalized == "c++":
        return "cpp"
    return normalized


def _extract_java_symbols(code: str) -> tuple[list[str], list[str], list[str]]:
    """Extract imports, classes/interfaces/enums, and method names from Java code."""
    imports = re.findall(r"^\s*import\s+([\w.*]+)\s*;", code, flags=re.MULTILINE)
    classes = re.findall(r"\b(?:class|interface|record|enum)\s+(\w+)", code)
    raw_methods = re.findall(
        r"(?:public|private|protected|static|final|synchronized|abstract|\s)+"
        r"[\w<>\[\]]+\s+(\w+)\s*\([^;{}]*\)\s*(?:throws\s+[\w,\s]+)?\{",
        code,
    )
    control_keywords = {"if", "for", "while", "switch", "catch", "synchronized"}
    methods = [m for m in raw_methods if m not in control_keywords and m not in classes]
    return imports, classes, methods


def _extract_cpp_symbols(code: str) -> tuple[list[str], list[str], list[str]]:
    """Extract includes, classes/structs, and function names from C++ code."""
    includes = re.findall(r'^\s*#include\s+([<"][^>"]+[>"])', code, flags=re.MULTILINE)
    classes = re.findall(r"\b(?:class|struct)\s+(\w+)", code)
    raw_funcs = re.findall(
        r"^\s*(?:[\w:*&<>]+\s+)+(\w+)\s*\([^;{}]*\)\s*(?:const\s*)?(?:noexcept\s*)?\{",
        code,
        flags=re.MULTILINE,
    )
    control_keywords = {"if", "for", "while", "switch", "catch"}
    funcs = [f for f in raw_funcs if f not in control_keywords]
    return includes, classes, funcs


def _extract_go_symbols(code: str) -> tuple[list[str], list[str], list[str]]:
    """Extract imports, structs/interfaces, and function names from Go code."""
    single_imports = re.findall(r'^\s*import\s+"([^"]+)"', code, flags=re.MULTILINE)
    block_imports: list[str] = []
    for block in re.findall(r"import\s*\((.*?)\)", code, flags=re.DOTALL):
        block_imports.extend(re.findall(r'"([^"]+)"', block))
    imports = [*single_imports, *block_imports]
    types = re.findall(r"\btype\s+(\w+)\s+(?:struct|interface)\b", code)
    funcs = re.findall(r"\bfunc\s+(?:\([^)]+\)\s*)?(\w+)\s*\(", code)
    return imports, types, funcs


def _format_heuristic_report(
    language_label: str,
    query: str,
    context: str,
    line_count: int,
    import_count: int,
    types: list[str],
    funcs: list[str],
    extra_sections: list[str] | None = None,
) -> str:
    """Format a consistent markdown analysis report for heuristic analyzers."""
    parts = [
        f"**Code Analysis Report (Local {language_label} Analyzer)**",
        f"\n> Query: {query or 'Explain code'}",
    ]
    if context:
        parts.append(f"> Context: {context}")

    parts.append(
        f"\n**Summary**\n"
        f"- Lines of code: {line_count}\n"
        f"- Imports detected: {import_count}\n"
        f"- Classes/Types detected: {len(types)}\n"
        f"- Functions/Methods detected: {len(funcs)}"
    )
    if types:
        parts.append("\n**Classes / Types**\n" + "\n".join(f"- `{name}`" for name in types[:10]))
    if funcs:
        parts.append("\n**Functions / Methods**\n" + "\n".join(f"- `{name}()`" for name in funcs[:15]))
    if extra_sections:
        parts.extend(extra_sections)
    return "\n".join(parts)


def _explain_java_locally(code: str, query: str, context: str) -> tuple[str, list[str]]:
    """Heuristic explanation for Java code."""
    imports, classes, methods = _extract_java_symbols(code)
    suggestions: list[str] = []
    if "System.out.print" in code:
        suggestions.append("Replace `System.out.print` calls with a logger (e.g., SLF4J or `java.util.logging`).")
    if re.search(r'==\s*"|"\s*==', code):
        suggestions.append("Use `.equals()` instead of `==` when comparing `String` values.")
    if "catch (Exception" in code:
        suggestions.append("Catch specific exception types rather than broad `Exception`.")
    if not suggestions:
        suggestions.append("Add Javadoc comments for public classes/methods and JUnit tests for edge cases.")

    report = _format_heuristic_report(
        "Java", query, context, len(code.splitlines()), len(imports), classes, methods
    )
    return report, suggestions


def _explain_cpp_locally(code: str, query: str, context: str) -> tuple[str, list[str]]:
    """Heuristic explanation for C++ code."""
    includes, classes, funcs = _extract_cpp_symbols(code)
    suggestions: list[str] = []
    if re.search(r"using\s+namespace\s+std\s*;", code):
        suggestions.append("Avoid `using namespace std;` in headers or large scopes; qualify with `std::`.")
    if re.search(r"\bnew\s+\w+", code) and "delete" not in code:
        suggestions.append("Prefer smart pointers (`std::unique_ptr` / `std::make_unique`) over raw `new`.")
    if re.search(r"\b(gets|strcpy|strcat|sprintf)\s*\(", code):
        suggestions.append("Replace unsafe C string functions with `std::string` or bounded alternatives.")
    if not suggestions:
        suggestions.append("Consider `const`-correctness and GoogleTest unit tests covering boundary cases.")

    report = _format_heuristic_report(
        "C++", query, context, len(code.splitlines()), len(includes), classes, funcs
    )
    return report, suggestions


def _explain_go_locally(code: str, query: str, context: str) -> tuple[str, list[str]]:
    """Heuristic explanation for Go code."""
    imports, types, funcs = _extract_go_symbols(code)
    extra: list[str] = []
    if re.search(r"\bgo\s+\w+|\bchan\b|<-", code):
        extra.append("\n**Concurrency Patterns**\n- Goroutines or channels detected.")

    suggestions: list[str] = []
    if "fmt.Print" in code:
        suggestions.append("Consider using `log` or `log/slog` instead of `fmt.Print` for application logs.")
    if re.search(r"\bpanic\s*\(", code):
        suggestions.append("Return `error` values instead of calling `panic()` for recoverable failures.")
    if re.search(r"_\s*=", code):
        suggestions.append("Avoid discarding returned values with `_`; handle returned `error` values explicitly.")
    if not suggestions:
        suggestions.append("Add doc comments on exported symbols and table-driven `testing` unit tests.")

    report = _format_heuristic_report(
        "Go", query, context, len(code.splitlines()), len(imports), types, funcs, extra
    )
    return report, suggestions


def _explain_generic_locally(code: str, query: str, context: str, language: str) -> tuple[str, list[str]]:
    """Heuristic explanation for JavaScript, TypeScript, or other languages."""
    lines = code.splitlines()
    funcs = re.findall(r"(?:function\s+(\w+)|const\s+(\w+)\s*=\s*(?:async\s*)?\()", code)
    func_names = [f[0] or f[1] for f in funcs if f[0] or f[1]]
    classes = re.findall(r"\bclass\s+(\w+)", code)
    imports = re.findall(r"^\s*import\s+.+", code, flags=re.MULTILINE)

    extra: list[str] = []
    if "async " in code or "await " in code:
        extra.append("\n**Async Patterns**\n- Asynchronous code (`async`/`await`) detected.")

    report = _format_heuristic_report(
        language.title(), query, context, len(lines), len(imports), classes, func_names, extra
    )

    suggestions: list[str] = []
    if "console.log(" in code:
        suggestions.append("Remove leftover `console.log()` calls or replace with a structured logger.")
    if "var " in code:
        suggestions.append("Prefer `const` or `let` instead of `var` for block scoping.")
    if "try" not in code and ("fetch(" in code or "await " in code):
        suggestions.append("Wrap async/network calls in `try/catch` to handle runtime errors gracefully.")
    if not suggestions:
        suggestions.append("Consider adding unit tests and documenting edge cases for public functions.")

    return report, suggestions


def analyze_snippet(
    code: str,
    query: str,
    context: str,
    language: str = "python",
) -> tuple[str, list[str], dict[str, Any]]:
    """Analyze code using configured LLM provider or deterministic local analyzer."""
    prompt = (
        f"You are a senior {language} developer. Analyze this code snippet.\n\n"
        f"```{language}\n{code[:6000]}\n```\n\n"
        f"Query: {query or 'Explain this code'}\n"
        f"Context: {context or 'General code review'}\n\n"
        "Include: 1) Clear summary, 2) Key components/logic, 3) Practical suggestions."
    )

    ai_result, provider_error = _call_llm_provider(prompt)
    if ai_result:
        return (
            ai_result,
            ["Review AI suggestions before applying them to production code."],
            {"provider": "openai-compatible", "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini")},
        )

    language = _normalize_language(language)
    if language == "python":
        analysis, suggestions = _explain_python_locally(code, query, context)
    elif language == "java":
        analysis, suggestions = _explain_java_locally(code, query, context)
    elif language == "cpp":
        analysis, suggestions = _explain_cpp_locally(code, query, context)
    elif language == "go":
        analysis, suggestions = _explain_go_locally(code, query, context)
    else:
        analysis, suggestions = _explain_generic_locally(code, query, context, language)

    metadata: dict[str, Any] = {"provider": "local-analyzer"}
    if provider_error:
        metadata["provider_error"] = provider_error
        analysis += (
            "\n\n> Note: Configured LLM provider was unreachable; "
            "fell back to the local static analyzer."
        )

    return analysis, suggestions, metadata


def generate_test_cases(code: str, language: str, framework: str) -> tuple[list[str], dict[str, Any]]:
    """Generate unit test stubs using AST (Python) or regex patterns (JS/TS)."""
    prompt = (
        f"Generate concise, runnable {framework} unit tests (including edge cases) "
        f"for the following {language} code. Return only clean code blocks.\n\n"
        f"```{language}\n{code[:6000]}\n```"
    )
    ai_result, provider_error = _call_llm_provider(prompt)
    if ai_result:
        return [ai_result], {
            "provider": "openai-compatible",
            "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        }

    language = _normalize_language(language)
    tests: list[str] = []
    if language == "python":
        try:
            tree = ast.parse(code)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = [a.arg for a in node.args.args if a.arg != "self"]
                    arg_setup = ", ".join(f"{a}=None" for a in args)
                    call_args = ", ".join(args)
                    is_async = isinstance(node, ast.AsyncFunctionDef)
                    prefix = "async def" if is_async else "def"
                    await_kw = "await " if is_async else ""
                    tests.append(
                        f"def test_{node.name}_happy_path():\n"
                        f"    # Arrange\n"
                        f"    # TODO: Replace placeholder inputs ({arg_setup or 'no args'})\n"
                        f"    # Act\n"
                        f"    # result = {await_kw}{node.name}({call_args})\n"
                        f"    # Assert\n"
                        f"    assert True  # TODO: assert expected result\n\n"
                        f"{prefix} test_{node.name}_edge_case():\n"
                        f"    # TODO: Verify behavior on empty, boundary, or invalid inputs\n"
                        f"    assert True"
                    )
                elif isinstance(node, ast.ClassDef):
                    tests.append(
                        f"def test_{node.name.lower()}_initialization():\n"
                        f"    # TODO: Pass required constructor arguments\n"
                        f"    # instance = {node.name}()\n"
                        f"    # assert instance is not None\n"
                        f"    assert True"
                    )
        except SyntaxError as exc:
            tests.append(
                f"# Cannot parse Python code due to syntax error on line {exc.lineno}: {exc.msg}\n"
                "# Fix the syntax error and regenerate tests."
            )
    elif language == "java":
        _, classes, methods = _extract_java_symbols(code)
        class_name = classes[0] if classes else "Sample"
        for method in methods[:6]:
            tests.append(
                "import org.junit.jupiter.api.Test;\n"
                "import static org.junit.jupiter.api.Assertions.*;\n\n"
                f"class {class_name}Test {{\n"
                "    @Test\n"
                f"    void {method}_happyPath() {{\n"
                f"        // TODO: Initialize {class_name} and call {method}(...)\n"
                "        assertTrue(true);\n"
                "    }\n\n"
                "    @Test\n"
                f"    void {method}_edgeCase() {{\n"
                "        // TODO: Test null, empty, or boundary inputs\n"
                "        assertTrue(true);\n"
                "    }\n"
                "}"
            )
    elif language == "cpp":
        _, classes, funcs = _extract_cpp_symbols(code)
        targets = funcs or classes
        for name in targets[:6]:
            suite_name = f"{name[:1].upper()}{name[1:]}Test"
            tests.append(
                "#include <gtest/gtest.h>\n\n"
                f"TEST({suite_name}, HappyPath) {{\n"
                f"    // TODO: Call {name}(...) and assert expected result\n"
                "    EXPECT_TRUE(true);\n"
                "}\n\n"
                f"TEST({suite_name}, EdgeCase) {{\n"
                "    // TODO: Test boundary, empty, or invalid inputs\n"
                "    EXPECT_TRUE(true);\n"
                "}"
            )
    elif language == "go":
        _, types, funcs = _extract_go_symbols(code)
        targets = funcs or types
        for name in targets[:6]:
            exported = f"{name[:1].upper()}{name[1:]}"
            tests.append(
                "package main\n\n"
                'import "testing"\n\n'
                f"func Test{exported}(t *testing.T) {{\n"
                '\tt.Run("happy path", func(t *testing.T) {\n'
                f"\t\t// TODO: Call {name}(...) and verify expected output\n"
                "\t})\n\n"
                '\tt.Run("edge case", func(t *testing.T) {\n'
                "\t\t// TODO: Test zero values, empty inputs, or error paths\n"
                "\t})\n"
                "}"
            )
    else:
        funcs = re.findall(r"(?:function\s+(\w+)|const\s+(\w+)\s*=\s*(?:async\s*)?\()", code)
        names = [f[0] or f[1] for f in funcs if f[0] or f[1]]
        for name in names[:6]:
            tests.append(
                f"describe('{name}', () => {{\n"
                f"  it('handles expected input', () => {{\n"
                f"    // TODO: call {name}(...) and assert output\n"
                f"    expect(true).toBe(true);\n"
                f"  }});\n\n"
                f"  it('handles edge cases', () => {{\n"
                f"    // TODO: test empty, null, or invalid inputs\n"
                f"    expect(true).toBe(true);\n"
                f"  }});\n"
                f"}});"
            )

    if not tests:
        tests.append(
            "# No top-level functions or classes were detected to generate tests for.\n"
            "# Wrap reusable logic in named functions and try again."
        )

    metadata: dict[str, Any] = {"provider": "local-analyzer"}
    if provider_error:
        metadata["provider_error"] = provider_error
    return tests, metadata


def find_bugs(
    code: str,
    query: str,
    context: str,
    language: str = "python",
) -> tuple[list[DebugIssue], dict[str, Any]]:
    """Detect potential bugs, anti-patterns, and syntax errors."""
    language = _normalize_language(language)
    details: list[DebugIssue] = []

    if language == "python":
        try:
            tree = ast.parse(code)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if node.type is None:
                        details.append(
                            DebugIssue(
                                severity="warning",
                                message="Bare `except:` clause catches system exits and keyboard interrupts.",
                                line=node.lineno,
                                suggestion="Catch a specific exception type (e.g., `except ValueError:`).",
                            )
                        )
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        details.append(
                            DebugIssue(
                                severity="warning",
                                message="Exception handler silently ignores errors with `pass`.",
                                line=node.lineno,
                                suggestion="Log the error or handle it explicitly instead of swallowing it.",
                            )
                        )

                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for default in [*node.args.defaults, *node.args.kw_defaults]:
                        if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                            details.append(
                                DebugIssue(
                                    severity="warning",
                                    message=f"Mutable default argument in function `{node.name}`.",
                                    line=node.lineno,
                                    suggestion="Default to `None` and initialize the container inside the function body.",
                                )
                            )

                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in {"eval", "exec"}:
                        details.append(
                            DebugIssue(
                                severity="error",
                                message=f"Use of `{node.func.id}()` can execute arbitrary code.",
                                line=node.lineno,
                                suggestion="Replace with safe parsing (e.g., `ast.literal_eval()` or explicit mapping).",
                            )
                        )
                    elif node.func.id == "print" and "logging" not in code:
                        details.append(
                            DebugIssue(
                                severity="info",
                                message="Found `print()` call in source code.",
                                line=node.lineno,
                                suggestion="Consider using the `logging` module for configurable log levels.",
                            )
                        )

                if isinstance(node, ast.Compare):
                    for op, comparator in zip(node.ops, node.comparators):
                        if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(comparator, ast.Constant) and comparator.value is None:
                            details.append(
                                DebugIssue(
                                    severity="info",
                                    message="Comparing directly with `None` using `==` or `!=`.",
                                    line=node.lineno,
                                    suggestion="Use `is None` or `is not None` (PEP 8).",
                                )
                            )
        except SyntaxError as exc:
            details.append(
                DebugIssue(
                    severity="error",
                    message=f"SyntaxError: {exc.msg}",
                    line=exc.lineno,
                    suggestion="Check punctuation, matching brackets, colons, and indentation near this line.",
                )
            )
    elif language == "java":
        for idx, line in enumerate(code.splitlines(), start=1):
            if re.search(r'==\s*"|"\s*==|!=\s*"|"\s*!=', line):
                details.append(
                    DebugIssue(
                        severity="warning",
                        message="Comparing String with `==` or `!=` checks reference identity instead of value.",
                        line=idx,
                        suggestion="Use `.equals()` or `Objects.equals()` for String comparison.",
                    )
                )
            if re.search(r"\bcatch\s*\(\s*Exception\b", line):
                details.append(
                    DebugIssue(
                        severity="warning",
                        message="Catching broad `Exception` can hide specific failure modes.",
                        line=idx,
                        suggestion="Catch more specific exception types and handle or log them explicitly.",
                    )
                )
            if "System.out.print" in line:
                details.append(
                    DebugIssue(
                        severity="info",
                        message="Found `System.out.print` statement.",
                        line=idx,
                        suggestion="Use a structured logger (e.g., SLF4J or `java.util.logging`) in production.",
                    )
                )
            if ".printStackTrace(" in line:
                details.append(
                    DebugIssue(
                        severity="info",
                        message="Found `printStackTrace()` call.",
                        line=idx,
                        suggestion="Log exceptions through a logger instead of printing directly to stderr.",
                    )
                )
    elif language == "cpp":
        has_delete = "delete" in code
        for idx, line in enumerate(code.splitlines(), start=1):
            if re.search(r"\busing\s+namespace\s+std\s*;", line):
                details.append(
                    DebugIssue(
                        severity="warning",
                        message="`using namespace std;` pollutes the namespace and can cause symbol collisions.",
                        line=idx,
                        suggestion="Qualify standard library symbols with `std::`.",
                    )
                )
            if re.search(r"\bnew\s+\w+", line) and not has_delete:
                details.append(
                    DebugIssue(
                        severity="warning",
                        message="Raw `new` allocation without a matching `delete` risks memory leaks.",
                        line=idx,
                        suggestion="Prefer smart pointers (`std::unique_ptr` or `std::make_unique`).",
                    )
                )
            unsafe_match = re.search(r"\b(gets|strcpy|strcat|sprintf)\s*\(", line)
            if unsafe_match:
                details.append(
                    DebugIssue(
                        severity="error",
                        message=f"Unsafe C-style function `{unsafe_match.group(1)}()` can cause buffer overflows.",
                        line=idx,
                        suggestion="Use `std::string` or bounded alternatives like `snprintf`.",
                    )
                )
            if re.search(r"\b(std::cout|printf)\b", line):
                details.append(
                    DebugIssue(
                        severity="info",
                        message="Found console output statement.",
                        line=idx,
                        suggestion="Remove debug output or route through a logger in production.",
                    )
                )
    elif language == "go":
        for idx, line in enumerate(code.splitlines(), start=1):
            if re.search(r"(?:^|[,;\s])_\s*:?=", line):
                details.append(
                    DebugIssue(
                        severity="warning",
                        message="Blank identifier `_` discards a return value (possibly an `error`).",
                        line=idx,
                        suggestion="Capture and check returned errors with `if err != nil`.",
                    )
                )
            if re.search(r"\bpanic\s*\(", line):
                details.append(
                    DebugIssue(
                        severity="warning",
                        message="Using `panic()` terminates normal execution on recoverable errors.",
                        line=idx,
                        suggestion="Return an `error` value and let the caller handle it.",
                    )
                )
            if "fmt.Print" in line:
                details.append(
                    DebugIssue(
                        severity="info",
                        message="Found `fmt.Print` statement.",
                        line=idx,
                        suggestion="Use `log` or `log/slog` for structured logging.",
                    )
                )
    else:
        for idx, line in enumerate(code.splitlines(), start=1):
            if re.search(r"(?<![=!])==(?!=)", line):
                details.append(
                    DebugIssue(
                        severity="warning",
                        message="Loose equality `==` can cause unexpected type coercion.",
                        line=idx,
                        suggestion="Prefer strict equality `===`.",
                    )
                )
            if "eval(" in line:
                details.append(
                    DebugIssue(
                        severity="error",
                        message="Use of `eval()` introduces security risks.",
                        line=idx,
                        suggestion="Avoid dynamic code evaluation; use safe parsers or lookup tables.",
                    )
                )
            if "console.log(" in line:
                details.append(
                    DebugIssue(
                        severity="info",
                        message="Found `console.log()` statement.",
                        line=idx,
                        suggestion="Remove debug logging before committing or use a logger.",
                    )
                )

    metadata: dict[str, Any] = {"provider": "local-analyzer"}
    if not details:
        metadata["summary"] = "No obvious static issues detected."

    return details, metadata


# --- Entry Point ---
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app:app",
        host=API_HOST,
        port=API_PORT,
        reload=API_DEBUG,
    )
