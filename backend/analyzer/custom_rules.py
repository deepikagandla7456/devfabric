"""Custom analysis rules written in JSON.

A rule file says what to look for. This module checks it and turns every rule
into a normal ``AnalyzerRule``, so custom rules run in a ``RuleRegistry`` next
to the built-in ones. Rules are only data: nothing in them is executed, and text
is matched with ``*`` wildcards instead of regular expressions, so a rule can't
make the analyzer hang. See docs/custom-rules.md for the format.

Run a rule file on local files with::

    python -m backend.analyzer.custom_rules rules.json src/main.py
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

from backend.analyzer.registry import (
    VALID_SEVERITIES,
    AnalysisContext,
    AnalyzerRule,
    Finding,
    RuleRegistry,
)
from backend.analyzer.rules import BUILTIN_RULES
from backend.js_parser import Token, tokenize

FORMAT_VERSION = 1
MAX_RULES = 50
MAX_CONDITIONS = 200
MAX_DEPTH = 5
MAX_TEXT_LENGTH = 300
MAX_FINDINGS_PER_RULE = 100

LANGUAGES = ("python", "javascript", "typescript", "java", "cpp", "go")
# Calls and imports need a parser, and only these languages have one here.
PARSED_LANGUAGES = ("python", "javascript", "typescript")

_RULE_ID_RE = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")
_RULE_KEYS = ("id", "message", "match", "severity", "languages", "suggestion", "name", "description")
_CONDITION_KEYS = ("call", "import", "text", "function", "all", "any", "not")
_OPTION_KEYS: dict[str, tuple[str, ...]] = {
    "call": ("with_argument", "without_argument"),
    "text": ("ignore_case", "whole_word"),
}
_FUNCTION_KEYS = ("name", "max_lines", "max_arguments", "missing_docstring")


@dataclass(frozen=True)
class RuleProblem:
    """One mistake in a rule file and where it is, such as ``rules[0].match.call``."""

    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}" if self.path else self.message


class RuleFormatError(ValueError):
    """Raised with every mistake that was found, not only the first one."""

    def __init__(self, problems: Sequence[RuleProblem]) -> None:
        self.problems = tuple(problems)
        super().__init__("\n".join(str(problem) for problem in self.problems))


# --- What a source file contains ---


@dataclass(frozen=True)
class _Call:
    names: tuple[str, ...]  # As written, and with import aliases resolved.
    line: int
    arguments: frozenset[str] = frozenset()
    has_unpacking: bool = False  # ``**options`` may contain any argument.


@dataclass(frozen=True)
class _Function:
    name: str
    line: int
    line_count: int
    argument_count: int
    has_docstring: bool


@dataclass(frozen=True)
class _Facts:
    calls: tuple[_Call, ...] = ()
    imports: tuple[tuple[str, int], ...] = ()
    functions: tuple[_Function, ...] = ()


def _dotted_name(node: ast.AST) -> str:
    """Return ``a.b.c`` for a name or attribute, and ``().c`` for an attribute of anything else."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    parts.append(node.id if isinstance(node, ast.Name) else "()")
    return ".".join(reversed(parts))


def _python_facts(tree: ast.AST) -> _Facts:
    calls: list[tuple[str, ast.Call]] = []
    imports: list[tuple[str, int]] = []
    aliases: dict[str, str] = {}
    functions: list[_Function] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            calls.append((_dotted_name(node.func), node))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((alias.name, node.lineno))
                if alias.asname:
                    aliases[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom):
            module = "." * (node.level or 0) + (node.module or "")
            imports.append((module, node.lineno))
            for alias in node.names:
                full_name = f"{module}{'' if module.endswith('.') else '.'}{alias.name}"
                imports.append((full_name, node.lineno))
                aliases[alias.asname or alias.name] = full_name
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            named = [*args.posonlyargs, *args.args, *args.kwonlyargs]
            functions.append(
                _Function(
                    name=node.name,
                    line=node.lineno,
                    line_count=(node.end_lineno or node.lineno) - node.lineno + 1,
                    argument_count=len(named) - (bool(named) and named[0].arg in {"self", "cls"}),
                    has_docstring=ast.get_docstring(node) is not None,
                )
            )

    def call_facts(name: str, node: ast.Call) -> _Call:
        first, dot, rest = name.partition(".")
        resolved = f"{aliases[first]}{dot}{rest}" if first in aliases else name
        return _Call(
            names=tuple(dict.fromkeys((name, resolved))),
            line=node.lineno,
            arguments=frozenset(keyword.arg for keyword in node.keywords if keyword.arg),
            has_unpacking=any(keyword.arg is None for keyword in node.keywords),
        )

    return _Facts(
        calls=tuple(sorted((call_facts(name, node) for name, node in calls), key=lambda c: c.line)),
        imports=tuple(sorted(imports, key=lambda item: item[1])),
        functions=tuple(sorted(functions, key=lambda function: function.line)),
    )


_JS_MEMBER_MODIFIERS = frozenset(
    {"public", "private", "protected", "static", "async", "readonly", "abstract", "override", "get", "set"}
)


def _js_closing_parentheses(tokens: list[Token]) -> dict[int, int]:
    pairs: dict[int, int] = {}
    open_positions: list[int] = []
    for idx, token in enumerate(tokens):
        if token.kind != "punctuator":
            continue
        if token.value == "(":
            open_positions.append(idx)
        elif token.value == ")" and open_positions:
            pairs[open_positions.pop()] = idx
    return pairs


def _js_facts(code: str) -> _Facts:
    tokens = [token for token in tokenize(code) if token.kind != "comment"]
    closing = _js_closing_parentheses(tokens)
    calls: list[_Call] = []
    imports: list[tuple[str, int]] = []

    def value_at(idx: int) -> str:
        return tokens[idx].value if 0 <= idx < len(tokens) else ""

    for idx, token in enumerate(tokens):
        if token.kind == "string" and (
            value_at(idx - 1) in {"from", "import"}
            or (value_at(idx - 1) == "(" and value_at(idx - 2) in {"require", "import"})
        ):
            imports.append((token.value.strip("'\""), token.line))

        if not (token.kind == "punctuator" and token.value == "(") or idx == 0:
            continue
        # Read the name in front of the parenthesis from right to left.
        start = idx - 1
        if tokens[start].kind != "identifier" and value_at(start - 1) not in {".", "?."}:
            continue  # A keyword, as in ``if (``, or a call on a result, as in ``f()(``.
        if tokens[start].kind not in {"identifier", "keyword"}:
            continue
        parts = [tokens[start].value]
        while value_at(start - 1) in {".", "?."}:
            owner = tokens[start - 2] if start >= 2 else None
            if owner is None or not (
                owner.kind == "identifier" or owner.value in {"this", "super"}
            ):
                parts.append("()")
                break
            parts.append(owner.value)
            start -= 2

        before, after = value_at(start - 1), value_at(closing.get(idx, len(tokens)) + 1)
        if before == "function" or (before == "*" and value_at(start - 2) == "function"):
            continue
        if len(parts) == 1:
            starts_member = before in {"", "{", "}", ";", ",", "*", "#"} or before in _JS_MEMBER_MODIFIERS
            if after == "{" or (after == ":" and starts_member):
                continue  # A method definition, not a call.
        calls.append(_Call(names=(".".join(reversed(parts)),), line=token.line))
    return _Facts(calls=tuple(calls), imports=tuple(imports))


class _FactsReader:
    """Reads the facts of a file once, although many rules ask for them."""

    def __init__(self) -> None:
        self._last: Optional[tuple[AnalysisContext, _Facts]] = None

    def read(self, ctx: AnalysisContext) -> _Facts:
        last = self._last
        if last is not None and last[0] is ctx:
            return last[1]
        if ctx.language == "python":
            facts = _python_facts(ctx.tree) if ctx.tree is not None else _Facts()
        else:
            facts = _js_facts(ctx.code)
        self._last = (ctx, facts)
        return facts


# --- Matching ---


def _find_in_order(text: str, parts: Sequence[str]) -> bool:
    position = 0
    for part in parts:
        found = text.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    return True


def _matches_name(pattern: str, name: str) -> bool:
    """Match a whole name. ``*`` stands for any characters, also dots."""
    first, *rest = pattern.split("*")
    if not rest:
        return name == pattern
    *middle, last = rest
    if len(name) < len(first) + len(last) or not (name.startswith(first) and name.endswith(last)):
        return False
    return _find_in_order(name[len(first) : len(name) - len(last)], middle)


def _word_finder(word: str) -> Callable[[str], Optional[re.Match[str]]]:
    """Find ``word`` where it isn't part of a longer word. The text itself is escaped."""
    before = r"(?<!\w)" if re.match(r"\w", word) else ""
    after = r"(?!\w)" if re.search(r"\w\Z", word) else ""
    return re.compile(f"{before}{re.escape(word)}{after}").search


@dataclass(frozen=True)
class _Hit:
    line: int
    text: str


@dataclass(frozen=True)
class _Result:
    """Whether a condition is true for the file, and the lines that made it true."""

    matched: bool
    hits: tuple[_Hit, ...] = ()


_Condition = Callable[[AnalysisContext], _Result]


def _from_hits(hits: Iterable[_Hit]) -> _Result:
    found = tuple(hits)
    return _Result(bool(found), found)


def _all_of(conditions: Sequence[_Condition]) -> _Condition:
    def evaluate(ctx: AnalysisContext) -> _Result:
        hits: tuple[_Hit, ...] = ()
        for condition in conditions:
            result = condition(ctx)
            if not result.matched:
                return _Result(False)
            hits = hits or result.hits
        return _Result(True, hits)

    return evaluate


def _any_of(conditions: Sequence[_Condition]) -> _Condition:
    def evaluate(ctx: AnalysisContext) -> _Result:
        results = [result for result in (condition(ctx) for condition in conditions) if result.matched]
        hits = {hit: None for result in results for hit in result.hits}
        return _Result(bool(results), tuple(sorted(hits, key=lambda hit: hit.line)))

    return evaluate


def _none_of(condition: _Condition) -> _Condition:
    return lambda ctx: _Result(not condition(ctx).matched)


# --- Reading a rule file ---


class _Parser:
    def __init__(self) -> None:
        self.problems: list[RuleProblem] = []
        self.condition_count = 0
        self.facts = _FactsReader()

    def problem(self, path: str, message: str) -> None:
        self.problems.append(RuleProblem(path, message))

    def check_keys(self, value: dict[Any, Any], allowed: Sequence[str], path: str) -> None:
        for key in value:
            if key not in allowed:
                close = get_close_matches(str(key)[:MAX_TEXT_LENGTH], allowed, n=1)
                hint = f"Did you mean {close[0]!r}?" if close else f"Use one of: {', '.join(allowed)}."
                self.problem(f"{path}.{str(key)[:50]}".lstrip("."), f"Unknown key. {hint}")

    def text(self, value: Any, path: str) -> str:
        if not isinstance(value, str) or not value.strip():
            self.problem(path, "Must be a text that isn't empty.")
            return ""
        if len(value) > MAX_TEXT_LENGTH:
            self.problem(path, f"Must have at most {MAX_TEXT_LENGTH} characters.")
            return ""
        if "\n" in value or "\r" in value:
            self.problem(path, "Must be a single line.")
            return ""
        return value

    def flag(self, value: Any, path: str) -> bool:
        if not isinstance(value, bool):
            self.problem(path, "Must be true or false.")
            return False
        return value

    def parse(self, data: Any, reserved_ids: Iterable[str]) -> list[AnalyzerRule]:
        if not isinstance(data, dict):
            self.problem("", "A rule file must be a JSON object with the keys 'version' and 'rules'.")
            return []
        self.check_keys(data, ("version", "rules"), "")
        if data.get("version") != FORMAT_VERSION or isinstance(data.get("version"), bool):
            self.problem("version", f"Must be {FORMAT_VERSION}.")
        rules = data.get("rules")
        if not isinstance(rules, list) or not rules:
            self.problem("rules", "Must be a list with at least one rule.")
            return []
        if len(rules) > MAX_RULES:
            self.problem("rules", f"Must have at most {MAX_RULES} rules.")
            return []
        seen = set(reserved_ids)
        parsed: list[AnalyzerRule] = []
        for idx, item in enumerate(rules):
            rule = self.rule(item, f"rules[{idx}]", seen)
            if rule is not None:
                parsed.append(rule)
        return parsed

    def rule(self, data: Any, path: str, seen: set[str]) -> Optional[AnalyzerRule]:
        if not isinstance(data, dict):
            self.problem(path, "Must be an object.")
            return None
        before = len(self.problems)
        self.check_keys(data, _RULE_KEYS, path)

        rule_id = self.text(data.get("id"), f"{path}.id")
        if rule_id and not _RULE_ID_RE.fullmatch(rule_id):
            self.problem(f"{path}.id", "Use lowercase letters, digits, dots and dashes, as in 'team.no-pickle'.")
        elif rule_id in seen:
            self.problem(f"{path}.id", f"{rule_id!r} is already used by another rule.")
        seen.add(rule_id)

        message = self.text(data.get("message"), f"{path}.message")
        optional = {
            key: self.text(data[key], f"{path}.{key}") if key in data else ""
            for key in ("name", "description", "suggestion")
        }
        severity = data.get("severity", "warning")
        if not isinstance(severity, str) or severity not in VALID_SEVERITIES:
            self.problem(f"{path}.severity", "Must be 'info', 'warning' or 'error'.")
        languages = self.languages(data.get("languages"), f"{path}.languages")
        if "match" in data:
            condition, needs_parser = self.condition(data["match"], f"{path}.match", languages, 1)
        else:
            self.problem(f"{path}.match", "Is missing. It says what the rule looks for.")
        if len(self.problems) > before:
            return None
        return AnalyzerRule(
            rule_id=rule_id,
            name=optional["name"] or rule_id,
            description=optional["description"] or message,
            languages=frozenset(languages),
            severity=severity,
            default_suggestion=optional["suggestion"],
            check=_build_check(condition, message, needs_parser),
        )

    def languages(self, value: Any, path: str) -> list[str]:
        if not isinstance(value, list) or not value:
            self.problem(path, f"Must be a list with at least one of: {', '.join(LANGUAGES)}.")
            return []
        for idx, language in enumerate(value):
            if language not in LANGUAGES:
                self.problem(f"{path}[{idx}]", f"Must be one of: {', '.join(LANGUAGES)}.")
        return [language for language in value if language in LANGUAGES]

    def condition(
        self, data: Any, path: str, languages: list[str], depth: int
    ) -> tuple[_Condition, bool]:
        """Return the condition, and whether it needs parsed source code."""
        nothing: tuple[_Condition, bool] = (lambda _ctx: _Result(False), False)
        self.condition_count += 1
        if self.condition_count > MAX_CONDITIONS:
            if self.condition_count == MAX_CONDITIONS + 1:
                self.problem(path, f"A rule file must have at most {MAX_CONDITIONS} conditions.")
            return nothing
        if depth > MAX_DEPTH:
            self.problem(path, f"Conditions must be nested at most {MAX_DEPTH} levels deep.")
            return nothing
        if not isinstance(data, dict):
            self.problem(path, "Must be an object, such as {\"call\": \"eval\"}.")
            return nothing
        kinds = [key for key in _CONDITION_KEYS if key in data]
        if len(kinds) != 1:
            if kinds:
                self.problem(path, f"Has {' and '.join(kinds)}. Combine them with 'all' or 'any'.")
            else:
                self.check_keys(data, _CONDITION_KEYS, path)
                self.problem(path, f"Must have one of: {', '.join(_CONDITION_KEYS)}.")
            return nothing
        kind = kinds[0]
        self.check_keys(data, (kind, *_OPTION_KEYS.get(kind, ())), path)
        here = f"{path}.{kind}"

        if kind in {"all", "any"}:
            items = data[kind]
            if not isinstance(items, list) or not items:
                self.problem(here, "Must be a list with at least one condition.")
                return nothing
            parsed = [
                self.condition(item, f"{here}[{idx}]", languages, depth + 1)
                for idx, item in enumerate(items[: MAX_CONDITIONS + 1])
            ]
            combine = _all_of if kind == "all" else _any_of
            return combine([condition for condition, _ in parsed]), any(needs for _, needs in parsed)
        if kind == "not":
            condition, needs_parser = self.condition(data["not"], here, languages, depth + 1)
            return _none_of(condition), needs_parser
        if kind == "text":
            return self.text_condition(data, path), False

        supported = ("python",) if kind == "function" else PARSED_LANGUAGES
        unsupported = [language for language in languages if language not in supported]
        if unsupported:
            self.problem(here, f"Works for {', '.join(supported)}, but not for {', '.join(unsupported)}.")
        if kind == "call":
            return self.call_condition(data, path, languages), True
        if kind == "import":
            return self.import_condition(data[kind], here), True
        return self.function_condition(data[kind], here), True

    def text_condition(self, data: dict[str, Any], path: str) -> _Condition:
        pattern = self.text(data["text"], f"{path}.text")
        ignore_case = self.flag(data.get("ignore_case", False), f"{path}.ignore_case")
        whole_word = self.flag(data.get("whole_word", False), f"{path}.whole_word")
        if whole_word and "*" in pattern:
            self.problem(f"{path}.whole_word", "Can't be combined with '*' in the text.")
        parts = [part for part in pattern.split("*") if part]
        if pattern and not parts:
            self.problem(f"{path}.text", "Must have more than '*'.")
        if ignore_case:
            parts = [part.lower() for part in parts]

        find_word = _word_finder(parts[0]) if whole_word and parts else None

        def evaluate(ctx: AnalysisContext) -> _Result:
            hits = []
            for number, original in enumerate(ctx.lines, start=1):
                line = original.lower() if ignore_case else original
                if find_word(line) if find_word else _find_in_order(line, parts):
                    hits.append(_Hit(number, pattern))
            return _from_hits(hits)

        return evaluate

    def call_condition(self, data: dict[str, Any], path: str, languages: list[str]) -> _Condition:
        pattern = self.text(data["call"], f"{path}.call")
        options = {
            key: self.text(data[key], f"{path}.{key}") for key in _OPTION_KEYS["call"] if key in data
        }
        for key in options:
            if languages != ["python"] * len(languages):
                self.problem(f"{path}.{key}", "Works only in rules for python, which has named arguments.")
        required, forbidden = options.get("with_argument"), options.get("without_argument")

        def matches(call: _Call) -> bool:
            if not any(_matches_name(pattern, name) for name in call.names):
                return False
            if required and required not in call.arguments:
                return False
            return not (forbidden and (forbidden in call.arguments or call.has_unpacking))

        return lambda ctx: _from_hits(
            _Hit(call.line, call.names[0]) for call in self.facts.read(ctx).calls if matches(call)
        )

    def import_condition(self, value: Any, path: str) -> _Condition:
        pattern = self.text(value, path)

        def matches(module: str) -> bool:
            # "os" also finds "os.path", and "lodash" also finds "lodash/fp".
            return _matches_name(pattern, module) or module.startswith((f"{pattern}.", f"{pattern}/"))

        def evaluate(ctx: AnalysisContext) -> _Result:
            by_line: dict[int, _Hit] = {}
            for module, line in self.facts.read(ctx).imports:
                if matches(module):
                    by_line.setdefault(line, _Hit(line, module))
            return _from_hits(by_line.values())

        return evaluate

    def function_condition(self, value: Any, path: str) -> _Condition:
        if not isinstance(value, dict) or not value:
            self.problem(path, f"Must be an object with at least one of: {', '.join(_FUNCTION_KEYS)}.")
            return lambda _ctx: _Result(False)
        self.check_keys(value, _FUNCTION_KEYS, path)
        name = self.text(value["name"], f"{path}.name") if "name" in value else "*"
        limits: dict[str, Optional[int]] = {}
        for key in ("max_lines", "max_arguments"):
            limit = value.get(key)
            if key in value and (not isinstance(limit, int) or isinstance(limit, bool) or limit < 0):
                self.problem(f"{path}.{key}", "Must be a whole number that isn't negative.")
                limit = None
            limits[key] = limit
        missing_docstring = self.flag(value.get("missing_docstring", True), f"{path}.missing_docstring")
        if not missing_docstring:
            self.problem(f"{path}.missing_docstring", "Leave it out instead of setting it to false.")
        wants_docstring = "missing_docstring" in value

        def matches(function: _Function) -> bool:
            if not _matches_name(name, function.name):
                return False
            max_lines, max_arguments = limits["max_lines"], limits["max_arguments"]
            if max_lines is None and max_arguments is None and not wants_docstring:
                return True
            return (
                (max_lines is not None and function.line_count > max_lines)
                or (max_arguments is not None and function.argument_count > max_arguments)
                or (wants_docstring and not function.has_docstring)
            )

        return lambda ctx: _from_hits(
            _Hit(function.line, function.name)
            for function in self.facts.read(ctx).functions
            if matches(function)
        )


def _build_check(
    condition: _Condition, message: str, needs_parser: bool
) -> Callable[[AnalysisContext, AnalyzerRule], list[Finding]]:
    def check(ctx: AnalysisContext, rule: AnalyzerRule) -> list[Finding]:
        # Without this, {"not": {"import": ...}} would be true for any broken file.
        if needs_parser and ctx.syntax_error is not None:
            return []
        result = condition(ctx)
        if not result.matched:
            return []
        if not result.hits:
            return [rule.finding(message.replace("{match}", "this file"))]
        return [
            rule.finding(message.replace("{match}", hit.text), line=hit.line)
            for hit in result.hits[:MAX_FINDINGS_PER_RULE]
        ]

    return check


def parse_rules(
    data: Any, *, reserved_ids: Iterable[str] = tuple(rule.rule_id for rule in BUILTIN_RULES)
) -> list[AnalyzerRule]:
    """Turn the content of a rule file into rules, or raise ``RuleFormatError``."""
    parser = _Parser()
    rules = parser.parse(data, reserved_ids)
    if parser.problems:
        raise RuleFormatError(parser.problems)
    return rules


def load_rules(path: str | Path) -> list[AnalyzerRule]:
    """Read a rule file. Mistakes in it raise ``RuleFormatError``."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise RuleFormatError(
            [RuleProblem("", f"Not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno}).")]
        ) from exc
    except UnicodeDecodeError as exc:
        raise RuleFormatError([RuleProblem("", "The file isn't saved as UTF-8.")]) from exc
    except RecursionError as exc:
        raise RuleFormatError([RuleProblem("", "The file is nested too deeply.")]) from exc
    return parse_rules(data)


_SUFFIX_LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".h": "cpp",
    ".hpp": "cpp",
    ".go": "go",
}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Check local files. Returns 1 for findings of severity error and 2 for bad input."""
    parser = argparse.ArgumentParser(description="Check source files with custom analysis rules.")
    parser.add_argument("rules", type=Path, help="JSON file with the rules")
    parser.add_argument("files", type=Path, nargs="*", help="source files; without any, only the rules are checked")
    args = parser.parse_args(argv)

    try:
        registry = RuleRegistry(load_rules(args.rules))
    except (OSError, RuleFormatError) as exc:
        print(f"{args.rules}:\n{exc}", file=sys.stderr)
        return 2
    if not args.files:
        print(f"{args.rules}: {len(registry)} valid rule{'' if len(registry) == 1 else 's'}")
        return 0

    exit_code = 0
    for path in args.files:
        language = _SUFFIX_LANGUAGES.get(path.suffix.lower())
        if language is None:
            print(f"{path}: skipped, unknown file type", file=sys.stderr)
            continue
        try:
            findings = registry.run(path.read_text(encoding="utf-8-sig"), language)
        except (OSError, UnicodeDecodeError) as exc:
            print(f"{path}: can't be read: {exc}", file=sys.stderr)
            exit_code = 2
            continue
        for finding in findings:
            position = f"{path}:{finding.line}" if finding.line else str(path)
            suggestion = f" {finding.suggestion}" if finding.suggestion else ""
            print(f"{position}: {finding.severity} [{finding.rule_id}] {finding.message}{suggestion}")
            if finding.severity == "error":
                exit_code = max(exit_code, 1)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
