"""Parser-backed TypeScript static analyzer using tree-sitter.

Provides AST-based code explanation, test stub generation, and bug/syntax
detection for TypeScript (and TSX) without relying on JavaScript-oriented
regular expressions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import tree_sitter_typescript as tstypescript
from tree_sitter import Language, Node, Parser, Tree

_TS_LANGUAGE = Language(tstypescript.language_typescript())
_TSX_LANGUAGE = Language(tstypescript.language_tsx())

_BRANCH_NODE_TYPES = frozenset(
    {
        "if_statement",
        "for_statement",
        "for_in_statement",
        "while_statement",
        "do_statement",
        "switch_case",
        "catch_clause",
        "ternary_expression",
    }
)


@dataclass
class ParseErrorInfo:
    """Syntax error location and description extracted from a parse tree."""

    line: int
    column: int
    message: str


@dataclass
class FunctionInfo:
    """Extracted TypeScript function or arrow-function declaration."""

    name: str
    params: list[str]
    type_params: str = ""
    return_type: str = ""
    is_async: bool = False
    is_exported: bool = False


@dataclass
class MethodInfo:
    """Extracted TypeScript class method with visibility/async/static modifiers."""

    name: str
    is_async: bool = False
    is_static: bool = False
    is_abstract: bool = False
    accessibility: str = ""  # "public", "private", "protected", or "" (implicit public)


@dataclass
class ClassInfo:
    """Extracted TypeScript class declaration."""

    name: str
    type_params: str = ""
    methods: list[str] = field(default_factory=list)
    is_abstract: bool = False
    is_exported: bool = False
    method_details: list[MethodInfo] = field(default_factory=list)


@dataclass
class TypeDeclInfo:
    """Extracted interface, type alias, or enum declaration."""

    kind: str  # "interface", "type", or "enum"
    name: str
    type_params: str = ""
    is_exported: bool = False


@dataclass
class TypeScriptSummary:
    """Structured summary of constructs found in a TypeScript module."""

    imports: list[str] = field(default_factory=list)
    interfaces: list[TypeDeclInfo] = field(default_factory=list)
    type_aliases: list[TypeDeclInfo] = field(default_factory=list)
    enums: list[TypeDeclInfo] = field(default_factory=list)
    classes: list[ClassInfo] = field(default_factory=list)
    functions: list[FunctionInfo] = field(default_factory=list)
    exports: list[str] = field(default_factory=list)
    branches: int = 0
    has_async: bool = False
    has_try: bool = False
    has_var: bool = False
    has_fetch: bool = False
    any_lines: list[int] = field(default_factory=list)
    console_log_lines: list[int] = field(default_factory=list)
    eval_lines: list[int] = field(default_factory=list)
    loose_eq_issues: list[tuple[int, str]] = field(default_factory=list)
    empty_catch_lines: list[int] = field(default_factory=list)
    parse_errors: list[ParseErrorInfo] = field(default_factory=list)


def _node_text(node: Node | None) -> str:
    """Decode a tree-sitter node's source text safely."""
    if node is None or node.text is None:
        return ""
    return node.text.decode("utf-8", errors="replace")


def _parse_typescript(code: str, language: str = "typescript") -> Tree:
    """Parse TypeScript or TSX source code into a tree-sitter Tree."""
    lang = _TSX_LANGUAGE if language == "tsx" else _TS_LANGUAGE
    parser = Parser(lang)
    return parser.parse(code.encode("utf-8"))


def _walk(node: Node):
    """Yield every node in the tree in depth-first pre-order."""
    yield node
    for child in node.children:
        yield from _walk(child)


def _collect_parse_errors(root: Node, limit: int = 10) -> list[ParseErrorInfo]:
    """Collect syntax errors and missing tokens from a tree-sitter root node."""
    if not root.has_error:
        return []

    errors: list[ParseErrorInfo] = []
    seen: set[tuple[int, int, str]] = set()

    for node in _walk(root):
        if len(errors) >= limit:
            break
        if node.type != "ERROR" and not node.is_missing:
            continue

        line = node.start_point[0] + 1
        column = node.start_point[1] + 1
        if node.is_missing:
            msg = f"Missing expected `{node.type}` at line {line}, column {column}."
        else:
            snippet = _node_text(node).strip().splitlines()[0] if _node_text(node).strip() else ""
            snippet = snippet[:40]
            if snippet:
                msg = f"Syntax error near `{snippet}` at line {line}, column {column}."
            else:
                msg = f"Syntax error at line {line}, column {column}."

        key = (line, column, msg)
        if key not in seen:
            seen.add(key)
            errors.append(ParseErrorInfo(line=line, column=column, message=msg))

    return errors


def _extract_param_names(params_node: Node | None) -> list[str]:
    """Extract parameter names from a formal_parameters node."""
    if params_node is None:
        return []

    names: list[str] = []
    for child in params_node.named_children:
        if child.type in ("required_parameter", "optional_parameter"):
            pattern = child.child_by_field_name("pattern")
            if pattern is not None:
                names.append(_node_text(pattern))
        elif child.type == "rest_pattern":
            names.append(_node_text(child))
        elif child.type == "identifier":
            names.append(_node_text(child))
    return names


def _is_async_node(node: Node) -> bool:
    """Return True if a function/arrow/method node has an `async` modifier."""
    return any(child.type == "async" for child in node.children)


def _extract_function_details(
    node: Node,
    name: str,
    is_exported: bool,
) -> FunctionInfo:
    """Build a FunctionInfo from a function_declaration, arrow_function, or function_expression."""
    type_params = _node_text(node.child_by_field_name("type_parameters"))
    params = _extract_param_names(node.child_by_field_name("parameters"))
    return_node = node.child_by_field_name("return_type")
    return_type = _node_text(return_node).lstrip(":").strip() if return_node else ""
    return FunctionInfo(
        name=name,
        params=params,
        type_params=type_params,
        return_type=return_type,
        is_async=_is_async_node(node),
        is_exported=is_exported,
    )


def _extract_class_details(node: Node, is_exported: bool) -> ClassInfo | None:
    """Build a ClassInfo from a class_declaration or abstract_class_declaration."""
    name_node = node.child_by_field_name("name")
    if name_node is None:
        return None

    name = _node_text(name_node)
    type_params = _node_text(node.child_by_field_name("type_parameters"))
    is_abstract = node.type == "abstract_class_declaration" or any(
        c.type == "abstract" for c in node.children
    )
    methods: list[str] = []
    method_details: list[MethodInfo] = []
    body = node.child_by_field_name("body")
    if body is not None:
        for member in body.named_children:
            if member.type == "method_definition":
                m_name = member.child_by_field_name("name")
                if m_name is not None:
                    method_name = _node_text(m_name)
                    methods.append(method_name)
                    modifier_types = {child.type for child in member.children}
                    accessibility = next(
                        (m for m in ("public", "private", "protected") if m in modifier_types), ""
                    )
                    if not accessibility:
                        for child in member.children:
                            if child.type == "accessibility_modifier":
                                accessibility = _node_text(child).strip()
                                break
                    method_details.append(
                        MethodInfo(
                            name=method_name,
                            is_async="async" in modifier_types,
                            is_static="static" in modifier_types,
                            is_abstract="abstract" in modifier_types,
                            accessibility=accessibility,
                        )
                    )

    return ClassInfo(
        name=name,
        type_params=type_params,
        methods=methods,
        is_abstract=is_abstract,
        is_exported=is_exported,
        method_details=method_details,
    )


def _inspect_top_level_declaration(
    node: Node,
    summary: TypeScriptSummary,
    is_exported: bool = False,
) -> None:
    """Extract top-level TypeScript declarations, unwrapping export statements."""
    if node.type == "export_statement":
        exported_any = False
        for child in node.named_children:
            if child.type in (
                "interface_declaration",
                "type_alias_declaration",
                "enum_declaration",
                "class_declaration",
                "abstract_class_declaration",
                "function_declaration",
                "generator_function_declaration",
                "lexical_declaration",
                "variable_declaration",
            ):
                _inspect_top_level_declaration(child, summary, is_exported=True)
                exported_any = True
        if not exported_any:
            export_text = _node_text(node).strip().splitlines()[0]
            summary.exports.append(export_text[:80])
        return

    if node.type == "import_statement":
        summary.imports.append(_node_text(node).strip())
        return

    if node.type == "interface_declaration":
        name = _node_text(node.child_by_field_name("name"))
        if name:
            type_params = _node_text(node.child_by_field_name("type_parameters"))
            summary.interfaces.append(
                TypeDeclInfo(kind="interface", name=name, type_params=type_params, is_exported=is_exported)
            )
            if is_exported:
                summary.exports.append(f"interface {name}{type_params}")
        return

    if node.type == "type_alias_declaration":
        name = _node_text(node.child_by_field_name("name"))
        if name:
            type_params = _node_text(node.child_by_field_name("type_parameters"))
            summary.type_aliases.append(
                TypeDeclInfo(kind="type", name=name, type_params=type_params, is_exported=is_exported)
            )
            if is_exported:
                summary.exports.append(f"type {name}{type_params}")
        return

    if node.type == "enum_declaration":
        name = _node_text(node.child_by_field_name("name"))
        if name:
            summary.enums.append(TypeDeclInfo(kind="enum", name=name, is_exported=is_exported))
            if is_exported:
                summary.exports.append(f"enum {name}")
        return

    if node.type in ("class_declaration", "abstract_class_declaration"):
        cls_info = _extract_class_details(node, is_exported=is_exported)
        if cls_info is not None:
            summary.classes.append(cls_info)
            if is_exported:
                summary.exports.append(f"class {cls_info.name}{cls_info.type_params}")
        return

    if node.type in ("function_declaration", "generator_function_declaration"):
        name = _node_text(node.child_by_field_name("name"))
        if name:
            fn_info = _extract_function_details(node, name, is_exported=is_exported)
            summary.functions.append(fn_info)
            if is_exported:
                summary.exports.append(f"function {name}{fn_info.type_params}")
        return

    if node.type in ("lexical_declaration", "variable_declaration"):
        for declarator in node.named_children:
            if declarator.type != "variable_declarator":
                continue
            name_node = declarator.child_by_field_name("name")
            value_node = declarator.child_by_field_name("value")
            if name_node is None:
                continue
            name = _node_text(name_node)
            if value_node is not None and value_node.type in ("arrow_function", "function_expression"):
                fn_info = _extract_function_details(value_node, name, is_exported=is_exported)
                summary.functions.append(fn_info)
                if is_exported:
                    summary.exports.append(f"const {name}{fn_info.type_params}")
            elif is_exported:
                summary.exports.append(f"const {name}")


def _collect_diagnostics(root: Node, summary: TypeScriptSummary) -> None:
    """Walk the AST to collect complexity metrics and potential runtime/type issues."""
    for node in _walk(root):
        ntype = node.type
        line = node.start_point[0] + 1

        if ntype in _BRANCH_NODE_TYPES:
            summary.branches += 1

        if ntype == "try_statement":
            summary.has_try = True
        elif ntype == "variable_declaration":
            summary.has_var = True
        elif ntype == "await_expression":
            summary.has_async = True
        elif ntype in ("function_declaration", "arrow_function", "function_expression", "method_definition"):
            if _is_async_node(node):
                summary.has_async = True
        elif ntype == "predefined_type" and _node_text(node) == "any":
            summary.any_lines.append(line)
        elif ntype == "binary_expression":
            for child in node.children:
                if child.type in ("==", "!="):
                    summary.loose_eq_issues.append((line, child.type))
                    break
        elif ntype == "call_expression":
            fn_node = node.child_by_field_name("function")
            fn_name = _node_text(fn_node)
            if fn_name == "console.log":
                summary.console_log_lines.append(line)
            elif fn_name == "eval":
                summary.eval_lines.append(line)
            elif fn_name == "fetch":
                summary.has_fetch = True
        elif ntype == "catch_clause":
            body = node.child_by_field_name("body")
            if body is not None and len(body.named_children) == 0:
                summary.empty_catch_lines.append(line)


def analyze_typescript_ast(code: str, language: str = "typescript") -> TypeScriptSummary:
    """Parse TypeScript code and return a structured TypeScriptSummary."""
    tree = _parse_typescript(code, language=language)
    summary = TypeScriptSummary()
    summary.parse_errors = _collect_parse_errors(tree.root_node)

    for child in tree.root_node.named_children:
        _inspect_top_level_declaration(child, summary)

    _collect_diagnostics(tree.root_node, summary)
    return summary


def explain_typescript(
    code: str,
    query: str,
    context: str,
    language: str = "typescript",
) -> tuple[str, list[str]]:
    """Produce a structured AST-based explanation for TypeScript code."""
    lines = code.splitlines()
    summary = analyze_typescript_ast(code, language=language)

    parts = [
        "**Code Analysis Report (Local TypeScript AST Analyzer)**",
        f"\n> Query: {query or 'Explain code'}",
    ]
    if context:
        parts.append(f"> Context: {context}")

    if summary.parse_errors:
        error_lines = "\n".join(f"- Line {err.line}: {err.message}" for err in summary.parse_errors)
        parts.append(f"\n**Syntax Error Detected**\n{error_lines}")
        suggestions = [
            f"Fix syntax error on line {summary.parse_errors[0].line}: {summary.parse_errors[0].message}",
            "Re-run analysis after correcting syntax to inspect all declarations.",
        ]
        return "\n".join(parts), suggestions

    parts.append(
        f"\n**Summary**\n"
        f"- Lines of code: {len(lines)}\n"
        f"- Imports: {len(summary.imports)}\n"
        f"- Interfaces: {len(summary.interfaces)}\n"
        f"- Type aliases: {len(summary.type_aliases)}\n"
        f"- Enums: {len(summary.enums)}\n"
        f"- Classes: {len(summary.classes)}\n"
        f"- Functions: {len(summary.functions)}\n"
        f"- Exported declarations: {len(summary.exports)}\n"
        f"- Control-flow branches (approx. complexity): {summary.branches}"
    )

    if summary.imports:
        parts.append("\n**Imports**\n" + "\n".join(f"- `{imp}`" for imp in summary.imports[:10]))

    type_decls = [*summary.interfaces, *summary.type_aliases, *summary.enums]
    if type_decls:
        formatted_types = []
        for decl in type_decls[:15]:
            export_prefix = "export " if decl.is_exported else ""
            formatted_types.append(f"- `{export_prefix}{decl.kind} {decl.name}{decl.type_params}`")
        parts.append("\n**Interfaces & Types**\n" + "\n".join(formatted_types))

    if summary.classes:
        formatted_classes = []
        for cls in summary.classes[:10]:
            export_prefix = "export " if cls.is_exported else ""
            abstract_prefix = "abstract " if cls.is_abstract else ""
            method_text = f" [methods: {', '.join(cls.methods)}]" if cls.methods else ""
            formatted_classes.append(
                f"- `{export_prefix}{abstract_prefix}class {cls.name}{cls.type_params}`{method_text}"
            )
        parts.append("\n**Classes**\n" + "\n".join(formatted_classes))

    if summary.functions:
        formatted_fns = []
        for fn in summary.functions[:15]:
            export_prefix = "export " if fn.is_exported else ""
            async_prefix = "async " if fn.is_async else ""
            ret = f": {fn.return_type}" if fn.return_type else ""
            formatted_fns.append(
                f"- `{export_prefix}{async_prefix}{fn.name}{fn.type_params}({', '.join(fn.params)}){ret}`"
            )
        parts.append("\n**Functions**\n" + "\n".join(formatted_fns))

    if summary.exports:
        parts.append("\n**Exports**\n" + "\n".join(f"- `{exp}`" for exp in summary.exports[:15]))

    if summary.has_async:
        parts.append("\n**Async Patterns**\n- Asynchronous code (`async`/`await`) detected.")

    if not type_decls and not summary.classes and not summary.functions:
        parts.append("\n**Structure**\n- Script-level statements (no top-level declarations detected).")

    suggestions: list[str] = []
    if summary.any_lines:
        suggestions.append("Replace explicit `any` types with `unknown` or concrete interfaces for stronger type safety.")
    if summary.console_log_lines:
        suggestions.append("Remove leftover `console.log()` calls or replace with a structured logger.")
    if summary.has_var:
        suggestions.append("Prefer `const` or `let` instead of `var` for block scoping.")
    if not summary.has_try and (summary.has_fetch or summary.has_async):
        suggestions.append("Wrap async/network calls in `try/catch` to handle runtime errors gracefully.")
    if not suggestions:
        suggestions.append("TypeScript structure looks clean! Consider adding unit tests covering edge cases.")

    return "\n".join(parts), suggestions


def generate_typescript_tests(
    code: str,
    framework: str = "jest",
    language: str = "typescript",
) -> list[str]:
    """Generate unit test stubs from parsed TypeScript functions and classes."""
    summary = analyze_typescript_ast(code, language=language)

    if summary.parse_errors:
        first_err = summary.parse_errors[0]
        return [
            f"// Cannot parse TypeScript code due to syntax error on line {first_err.line}: {first_err.message}\n"
            "// Fix the syntax error and regenerate tests."
        ]

    tests: list[str] = []
    for fn in summary.functions[:6]:
        async_kw = "async " if fn.is_async else ""
        await_kw = "await " if fn.is_async else ""
        arg_list = ", ".join(fn.params)
        tests.append(
            f"describe('{fn.name}', () => {{\n"
            f"  it('handles expected input', {async_kw}() => {{\n"
            f"    // TODO: call {await_kw}{fn.name}({arg_list}) and assert output\n"
            f"    expect(true).toBe(true);\n"
            f"  }});\n\n"
            f"  it('handles edge cases', {async_kw}() => {{\n"
            f"    // TODO: test empty, null, or invalid inputs\n"
            f"    expect(true).toBe(true);\n"
            f"  }});\n"
            f"}});"
        )

    for cls in summary.classes[:4]:
        public_methods = [
            method
            for method in cls.method_details
            if method.name != "constructor"
            and not method.name.startswith("#")
            and not method.is_abstract
            and method.accessibility not in ("private", "protected")
        ]
        if public_methods:
            for method in public_methods[:6]:
                async_kw = "async " if method.is_async else ""
                await_kw = "await " if method.is_async else ""
                target = (
                    f"{cls.name}.{method.name}"
                    if method.is_static
                    else f"instance.{method.name}"
                )
                tests.append(
                    f"describe('{cls.name}.{method.name}', () => {{\n"
                    f"  it('handles expected input', {async_kw}() => {{\n"
                    f"    // TODO: call {await_kw}{target}(...) and assert output\n"
                    f"    expect(true).toBe(true);\n"
                    f"  }});\n\n"
                    f"  it('handles edge cases', {async_kw}() => {{\n"
                    f"    // TODO: test empty, null, or invalid inputs\n"
                    f"    expect(true).toBe(true);\n"
                    f"  }});\n"
                    f"}});"
                )
            continue
        if cls.is_abstract:
            continue
        tests.append(
            f"describe('{cls.name}', () => {{\n"
            f"  it('initializes cleanly', () => {{\n"
            f"    // TODO: pass required constructor arguments\n"
            f"    // const instance = new {cls.name}();\n"
            f"    // expect(instance).toBeDefined();\n"
            f"    expect(true).toBe(true);\n"
            f"  }});\n"
            f"}});"
        )

    if not tests:
        tests.append(
            "// No runtime functions or concrete classes were detected to generate tests for.\n"
            "// Interfaces and type aliases are compile-time constructs; wrap runtime logic in named functions or classes."
        )

    return tests


def debug_typescript(code: str, language: str = "typescript") -> list[dict[str, Any]]:
    """Detect syntax errors and AST-backed anti-patterns in TypeScript code."""
    summary = analyze_typescript_ast(code, language=language)
    issues: list[dict[str, Any]] = []

    for err in summary.parse_errors:
        issues.append(
            {
                "severity": "error",
                "message": err.message,
                "line": err.line,
                "suggestion": "Check brackets, colons, type annotations, and statement terminators near this line.",
            }
        )

    for line, op in summary.loose_eq_issues:
        strict_op = "===" if op == "==" else "!=="
        issues.append(
            {
                "severity": "warning",
                "message": f"Loose equality `{op}` can cause unexpected type coercion.",
                "line": line,
                "suggestion": f"Prefer strict equality `{strict_op}`.",
            }
        )

    for line in summary.eval_lines:
        issues.append(
            {
                "severity": "error",
                "message": "Use of `eval()` introduces security risks.",
                "line": line,
                "suggestion": "Avoid dynamic code evaluation; use safe parsers or lookup tables.",
            }
        )

    for line in summary.any_lines:
        issues.append(
            {
                "severity": "warning",
                "message": "Explicit `any` type weakens TypeScript static type checking.",
                "line": line,
                "suggestion": "Use `unknown`, a generic type parameter, or a concrete interface instead.",
            }
        )

    for line in summary.empty_catch_lines:
        issues.append(
            {
                "severity": "warning",
                "message": "Empty `catch` block silently swallows runtime errors.",
                "line": line,
                "suggestion": "Log the error, rethrow it, or handle the failure explicitly.",
            }
        )

    for line in summary.console_log_lines:
        issues.append(
            {
                "severity": "info",
                "message": "Found `console.log()` statement.",
                "line": line,
                "suggestion": "Remove debug logging before committing or use a logger.",
            }
        )

    return issues
