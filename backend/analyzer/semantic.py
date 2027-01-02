"""Semantic code understanding beyond syntax: intent, domain, and business logic.

Inspects Python (via ``ast``) and JavaScript/TypeScript (via
``backend.js_parser.analyze_structure``) to infer function intents, domain
classifications, business rules, side effects, domain entities, and
architectural/domain patterns locally with zero external API dependencies.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence

from backend.js_parser import analyze_structure

IntentKind = Literal[
    "create",
    "read",
    "update",
    "delete",
    "validate",
    "authenticate",
    "transform",
    "calculate",
    "dispatch",
    "orchestrate",
    "test",
    "unknown",
]
BusinessRuleType = Literal[
    "guard",
    "threshold",
    "state-transition",
    "calculation",
    "authorization",
    "retry-policy",
    "validation",
]
SideEffectKind = Literal[
    "database",
    "network",
    "filesystem",
    "logging",
    "env-config",
    "subprocess",
    "messaging",
    "caching",
]

_DOMAIN_LEXICON: dict[str, tuple[str, ...]] = {
    "authentication": ("auth", "login", "logout", "token", "jwt", "oauth", "password", "session", "credential", "permission", "role", "rbac"),
    "payments": ("payment", "charge", "refund", "invoice", "billing", "stripe", "checkout", "subscription", "currency", "price", "discount", "balance", "tax", "amount"),
    "persistence": ("sql", "sqlite", "postgres", "mongo", "cursor", "query", "select", "insert", "update", "delete", "commit", "rollback", "repository", "orm", "prisma", "session"),
    "http-api": ("request", "response", "router", "endpoint", "fastapi", "flask", "express", "http", "status_code", "header", "webhook", "fetch", "axios", "httpx"),
    "messaging": ("email", "smtp", "notify", "notification", "publish", "subscribe", "queue", "kafka", "rabbit", "webhook", "sms", "event", "emit"),
    "caching": ("cache", "redis", "memcached", "ttl", "invalidate", "memoize"),
    "filesystem": ("pathlib", "open", "read_text", "write_text", "unlink", "mkdir", "shutil", "upload", "download", "csv", "json_file"),
    "analytics": ("metric", "score", "aggregate", "histogram", "percentile", "mean", "median", "report", "telemetry", "forecast", "trend"),
    "validation": ("validate", "verify", "sanitize", "schema", "pydantic", "assert", "constraint", "regex", "email_valid"),
    "scheduling": ("cron", "schedule", "retry", "backoff", "timeout", "interval", "worker", "queue", "job", "async"),
}

_INTENT_PREFIXES: tuple[tuple[IntentKind, tuple[str, ...]], ...] = (
    ("test", ("test_", "spec_")),
    ("authenticate", ("auth", "login", "logout", "signin", "signout", "verify_token", "check_permission")),
    ("validate", ("validate", "verify", "check_", "is_", "has_", "assert_", "ensure_", "sanitize")),
    ("calculate", ("calc", "compute", "sum_", "total", "score", "estimate", "discount", "tax", "rate")),
    ("create", ("create", "build", "make", "new_", "init", "generate", "register", "add_", "insert")),
    ("read", ("get_", "fetch", "load", "read", "find", "list_", "search", "lookup", "query")),
    ("update", ("update", "set_", "modify", "patch", "edit", "save", "upsert", "apply", "transition")),
    ("delete", ("delete", "remove", "drop", "purge", "clear", "revoke", "cancel")),
    ("transform", ("parse", "format", "serialize", "deserialize", "convert", "normalize", "map_", "encode", "decode", "render", "to_")),
    ("dispatch", ("send", "emit", "publish", "notify", "broadcast", "dispatch", "post_", "trigger")),
    ("orchestrate", ("run", "execute", "handle", "process", "workflow", "pipeline", "sync", "orchestrate")),
)

_SIDE_EFFECT_PATTERNS: tuple[tuple[SideEffectKind, re.Pattern[str], str], ...] = (
    ("database", re.compile(r"\b(execute|executemany|commit|rollback|cursor|query|prisma|mongoose|insert_one|update_one)\b"), "Reads or mutates database state"),
    ("network", re.compile(r"\b(requests\.(?:get|post|put|delete|patch)|httpx\.|urllib|fetch|axios\.)\b"), "Performs external HTTP/network I/O"),
    ("filesystem", re.compile(r"\b(open|read_text|write_text|write_bytes|fs\.(?:read|write|unlink|mkdir)|shutil\.|os\.remove)\b"), "Reads or modifies local filesystem"),
    ("logging", re.compile(r"\b(logging\.(?:debug|info|warning|error|exception)|logger\.|print|console\.(?:log|warn|error))\b"), "Emits diagnostic log or console output"),
    ("env-config", re.compile(r"\b(os\.getenv|os\.environ|process\.env)\b"), "Reads environment configuration"),
    ("subprocess", re.compile(r"\b(subprocess\.(?:run|Popen|call)|os\.system|child_process)\b"), "Executes an external OS process"),
    ("messaging", re.compile(r"\b(publish|emit|broadcast|send_email|send_mail|notify|enqueue|dispatch)\b"), "Emits events or sends outbound messages"),
    ("caching", re.compile(r"\b(cache\.(?:get|set|delete|invalidate)|redis\.)\b"), "Interacts with a cache layer"),
)

_AUTH_RE = re.compile(r"\b(role|admin|owner|permission|scope|is_authenticated|is_admin|authorize|can_access|scopes)\b", re.IGNORECASE)
_RETRY_RE = re.compile(r"\b(retry|retries|backoff|attempt|max_attempts)\b", re.IGNORECASE)
_STATE_ATTR_RE = re.compile(r"\.(status|state|stage|phase)\s*=\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")
_NOISE_ENTITIES = frozenset(
    {
        "self", "cls", "args", "kwargs", "data", "item", "items", "value", "values",
        "result", "res", "ret", "err", "exc", "obj", "info", "temp", "tmp", "ctx",
        "str", "int", "float", "bool", "dict", "list", "set", "tuple", "any", "none",
        "true", "false", "string", "number", "boolean", "object", "array", "void",
        "error", "exception", "path", "name", "key", "code", "text", "line", "lines",
    }
)
_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class DomainTag:
    """Inferred business or technical domain with supporting signals."""

    domain: str
    confidence: float
    signals: tuple[str, ...]


@dataclass(frozen=True)
class BusinessRule:
    """A business constraint, threshold, guard, or state rule found in code."""

    rule_type: BusinessRuleType
    line: int
    expression: str
    description: str
    symbol: str = ""


@dataclass(frozen=True)
class SideEffect:
    """An observable I/O, state, or external interaction."""

    kind: SideEffectKind
    line: int
    target: str
    description: str


@dataclass(frozen=True)
class SymbolSemantics:
    """Semantic summary of a single function, method, or class."""

    name: str
    kind: Literal["function", "method", "class"]
    line: int
    intent: IntentKind
    summary: str
    inputs: tuple[str, ...]
    returns: str
    calls: tuple[str, ...]
    is_pure: bool


@dataclass(frozen=True)
class SemanticPattern:
    """Recognized architectural, domain, reliability, or security pattern."""

    pattern_id: str
    name: str
    category: Literal["architectural", "domain", "reliability", "security"]
    line: Optional[int]
    description: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class SemanticReport:
    """Complete semantic understanding report for a source snippet."""

    language: str
    primary_intent: IntentKind
    summary: str
    domains: tuple[DomainTag, ...]
    entities: tuple[str, ...]
    symbols: tuple[SymbolSemantics, ...]
    business_rules: tuple[BusinessRule, ...]
    side_effects: tuple[SideEffect, ...]
    patterns: tuple[SemanticPattern, ...]
    purity_ratio: float
    metadata: dict[str, object] = field(default_factory=dict)


def _split_identifier_words(ident: str) -> list[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", ident)
    return [w.lower() for w in spaced.split("_") if w]


def _infer_intent(name: str, body_text: str = "") -> IntentKind:
    lower = name.split(".")[-1].lower()
    for intent, prefixes in _INTENT_PREFIXES:
        if any(lower.startswith(p) or lower == p.rstrip("_") for p in prefixes):
            return intent
    # Fallback to body keywords if name is generic
    body_lower = body_text.lower()
    if "raise " in body_lower and "if " in body_lower and "return " in body_lower:
        return "validate"
    if re.search(r"\b(send|publish|emit)\b", body_lower):
        return "dispatch"
    if re.search(r"\b(sum|total|tax|discount|price)\b", body_lower):
        return "calculate"
    return "unknown"


def _detect_domains(code: str, extra_context: str = "") -> tuple[DomainTag, ...]:
    tokens = [w for ident in _WORD_RE.findall(f"{code}\n{extra_context}") for w in _split_identifier_words(ident)]
    token_counts = Counter(tokens)
    full_lower = f"{code}\n{extra_context}".lower()

    tags: list[DomainTag] = []
    for domain, keywords in _DOMAIN_LEXICON.items():
        matched: list[str] = []
        score = 0
        for kw in keywords:
            if "_" in kw:
                if kw in full_lower:
                    matched.append(kw)
                    score += 2
            elif token_counts.get(kw, 0) > 0:
                matched.append(kw)
                score += min(3, token_counts[kw])
        if matched and score >= 2:
            confidence = round(min(0.98, 0.25 + score * 0.14), 2)
            tags.append(DomainTag(domain=domain, confidence=confidence, signals=tuple(matched[:6])))

    tags.sort(key=lambda t: (-t.confidence, t.domain))
    return tuple(tags[:5])


def _extract_side_effects(code: str) -> list[SideEffect]:
    effects: list[SideEffect] = []
    seen: set[tuple[str, int, str]] = set()
    for line_no, line in enumerate(code.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//")):
            continue
        for kind, pattern, description in _SIDE_EFFECT_PATTERNS:
            for match in pattern.finditer(line):
                target = match.group(0)
                key = (kind, line_no, target)
                if key not in seen:
                    seen.add(key)
                    effects.append(
                        SideEffect(kind=kind, line=line_no, target=target, description=description)
                    )
    return effects


def _extract_business_rules_from_lines(code: str) -> list[BusinessRule]:
    rules: list[BusinessRule] = []
    for line_no, line in enumerate(code.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//")):
            continue

        state_match = _STATE_ATTR_RE.search(line)
        if state_match:
            rules.append(
                BusinessRule(
                    rule_type="state-transition",
                    line=line_no,
                    expression=stripped[:120],
                    description=f"Transitions `{state_match.group(1)}` to `{state_match.group(2)}`.",
                )
            )
            continue

        if _AUTH_RE.search(stripped) and re.search(r"\b(if|and|or|not|===|==|!==|!=|in)\b", stripped):
            rules.append(
                BusinessRule(
                    rule_type="authorization",
                    line=line_no,
                    expression=stripped[:120],
                    description="Enforces an authorization or role-based access check.",
                )
            )
            continue

        if _RETRY_RE.search(stripped) and re.search(r"[<>]=?|range\(|while\b|for\b", stripped):
            rules.append(
                BusinessRule(
                    rule_type="retry-policy",
                    line=line_no,
                    expression=stripped[:120],
                    description="Defines retry or backoff control logic.",
                )
            )
            continue

        if re.search(r"\b(?:if|elif)\b.*[<>]=?\s*\d+(?:\.\d+)?", stripped):
            rules.append(
                BusinessRule(
                    rule_type="threshold",
                    line=line_no,
                    expression=stripped[:120],
                    description="Applies a numeric threshold rule or limit check.",
                )
            )

        if re.search(r"\b(?:discount|tax|fee|rate|interest|subtotal|total|balance)\b.*[+\-*/]=", stripped, re.IGNORECASE) or (
            re.search(r"\b(?:return|total|price|amount|discount|tax|fee)\b.*\*", stripped, re.IGNORECASE)
        ):
            rules.append(
                BusinessRule(
                    rule_type="calculation",
                    line=line_no,
                    expression=stripped[:120],
                    description="Performs a domain/business value calculation.",
                )
            )

    return rules


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _call_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _analyze_python_ast(code: str) -> tuple[list[SymbolSemantics], list[BusinessRule], list[str]]:
    symbols: list[SymbolSemantics] = []
    extra_rules: list[BusinessRule] = []
    entity_candidates: list[str] = []

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return symbols, extra_rules, entity_candidates

    lines = code.splitlines()

    def _inspect_func(
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        qual_name: str,
        kind: Literal["function", "method"],
    ) -> None:
        end_line = getattr(node, "end_lineno", node.lineno)
        body_text = "\n".join(lines[node.lineno - 1 : end_line])
        inputs = tuple(arg.arg for arg in node.args.args if arg.arg not in ("self", "cls"))
        entity_candidates.extend(inputs)
        returns = ast.unparse(node.returns) if node.returns is not None else "unspecified"

        calls: list[str] = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                cname = _call_name(sub.func)
                if cname and cname not in calls:
                    calls.append(cname)
            elif isinstance(sub, ast.If):
                raises = any(isinstance(stmt, ast.Raise) for stmt in sub.body)
                if raises:
                    expr = ast.unparse(sub.test)[:100]
                    extra_rules.append(
                        BusinessRule(
                            rule_type="guard",
                            line=sub.lineno,
                            expression=f"if {expr}: raise ...",
                            description=f"Guards `{qual_name}` by rejecting invalid state or input.",
                            symbol=qual_name,
                        )
                    )

        has_effect = any(pat.search(body_text) for _, pat, _ in _SIDE_EFFECT_PATTERNS)
        intent = _infer_intent(qual_name, body_text)
        doc = ast.get_docstring(node) or ""
        if doc.strip():
            summary = doc.strip().splitlines()[0][:140]
        else:
            params_desc = f" using {', '.join(inputs)}" if inputs else ""
            summary = f"{intent.capitalize()} operation `{qual_name}`{params_desc}."

        symbols.append(
            SymbolSemantics(
                name=qual_name,
                kind=kind,
                line=node.lineno,
                intent=intent,
                summary=summary,
                inputs=inputs,
                returns=returns,
                calls=tuple(calls[:10]),
                is_pure=(not has_effect),
            )
        )

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _inspect_func(node, node.name, "function")
        elif isinstance(node, ast.ClassDef):
            entity_candidates.append(node.name)
            doc = ast.get_docstring(node) or ""
            summary = doc.strip().splitlines()[0][:140] if doc.strip() else f"Domain model or component `{node.name}`."
            symbols.append(
                SymbolSemantics(
                    name=node.name,
                    kind="class",
                    line=node.lineno,
                    intent="unknown",
                    summary=summary,
                    inputs=(),
                    returns=node.name,
                    calls=(),
                    is_pure=True,
                )
            )
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _inspect_func(item, f"{node.name}.{item.name}", "method")

    return symbols, extra_rules, entity_candidates


def _analyze_js_ts(code: str) -> tuple[list[SymbolSemantics], list[str]]:
    structure = analyze_structure(code)
    symbols: list[SymbolSemantics] = []
    entity_candidates: list[str] = []

    for cls in structure.classes:
        entity_candidates.append(cls.name)
        symbols.append(
            SymbolSemantics(
                name=cls.name,
                kind="class",
                line=cls.line,
                intent="unknown",
                summary=f"Domain class or component `{cls.name}`.",
                inputs=(),
                returns=cls.name,
                calls=(),
                is_pure=True,
            )
        )
        for m in cls.methods:
            qual = f"{cls.name}.{m}"
            intent = _infer_intent(m)
            symbols.append(
                SymbolSemantics(
                    name=qual,
                    kind="method",
                    line=cls.line,
                    intent=intent,
                    summary=f"{intent.capitalize()} method `{qual}`.",
                    inputs=(),
                    returns="unspecified",
                    calls=(),
                    is_pure=True,
                )
            )

    for func in structure.functions:
        intent = _infer_intent(func.name)
        symbols.append(
            SymbolSemantics(
                name=func.name,
                kind="function",
                line=func.line,
                intent=intent,
                summary=f"{intent.capitalize()} function `{func.name}`.",
                inputs=(),
                returns="Promise<unknown>" if func.is_async else "unspecified",
                calls=(),
                is_pure=not any(p.search(code) for _, p, _ in _SIDE_EFFECT_PATTERNS),
            )
        )

    return symbols, entity_candidates


def _detect_patterns(
    symbols: Sequence[SymbolSemantics],
    business_rules: Sequence[BusinessRule],
    side_effects: Sequence[SideEffect],
    domains: Sequence[DomainTag],
) -> list[SemanticPattern]:
    patterns: list[SemanticPattern] = []
    names = [s.name for s in symbols]
    domain_names = {d.domain for d in domains}

    # Repository / Data Access pattern
    crud_intents = {s.intent for s in symbols if s.intent in {"create", "read", "update", "delete"}}
    if len(crud_intents) >= 2 and ("persistence" in domain_names or any("repo" in n.lower() or "store" in n.lower() for n in names)):
        patterns.append(
            SemanticPattern(
                pattern_id="arch.repository",
                name="Repository / Data-Access Layer",
                category="architectural",
                line=None,
                description="Encapsulates CRUD persistence operations behind named methods.",
                evidence=tuple(sorted(crud_intents)),
            )
        )

    # Guard / Validation Gate pattern
    guard_rules = [r for r in business_rules if r.rule_type in ("guard", "authorization", "threshold")]
    if guard_rules:
        patterns.append(
            SemanticPattern(
                pattern_id="domain.validation-gate",
                name="Guard & Business Rule Gate",
                category="domain",
                line=guard_rules[0].line,
                description="Validates preconditions, limits, or access checks before executing core logic.",
                evidence=tuple(sorted({r.rule_type for r in guard_rules})),
            )
        )

    # Retry / Resilience pattern
    retry_rules = [r for r in business_rules if r.rule_type == "retry-policy"]
    if retry_rules:
        patterns.append(
            SemanticPattern(
                pattern_id="reliability.retry",
                name="Retry / Backoff Policy",
                category="reliability",
                line=retry_rules[0].line,
                description="Retries transient operations with bounded attempts or backoff.",
                evidence=(retry_rules[0].expression[:80],),
            )
        )

    # State-machine / Lifecycle transitions
    state_rules = [r for r in business_rules if r.rule_type == "state-transition"]
    if state_rules:
        patterns.append(
            SemanticPattern(
                pattern_id="domain.state-machine",
                name="Lifecycle State Transitions",
                category="domain",
                line=state_rules[0].line,
                description="Mutates domain entity status/state fields to model workflow progression.",
                evidence=tuple(r.expression[:60] for r in state_rules[:3]),
            )
        )

    # Authorization gate
    auth_rules = [r for r in business_rules if r.rule_type == "authorization"]
    if auth_rules:
        patterns.append(
            SemanticPattern(
                pattern_id="security.authorization-check",
                name="Explicit Authorization Enforcement",
                category="security",
                line=auth_rules[0].line,
                description="Checks caller roles, permissions, or ownership inline.",
                evidence=(auth_rules[0].expression[:80],),
            )
        )

    # Event-driven / Messaging dispatch
    msg_effects = [e for e in side_effects if e.kind == "messaging"]
    if msg_effects:
        patterns.append(
            SemanticPattern(
                pattern_id="arch.event-dispatch",
                name="Event / Notification Dispatch",
                category="architectural",
                line=msg_effects[0].line,
                description="Publishes events or notifications to decouple downstream actions.",
                evidence=tuple(sorted({e.target for e in msg_effects})[:4]),
            )
        )

    return patterns


def _extract_entities(raw_candidates: Sequence[str], code: str) -> tuple[str, ...]:
    cleaned: list[str] = []
    for cand in raw_candidates:
        c = cand.strip()
        if not c or len(c) < 3 or c.lower() in _NOISE_ENTITIES:
            continue
        if c not in cleaned:
            cleaned.append(c)

    if len(cleaned) < 5:
        for match in re.findall(r"\b[A-Z][a-zA-Z0-9]{2,}\b", code):
            if match.lower() not in _NOISE_ENTITIES and match not in cleaned:
                cleaned.append(match)
            if len(cleaned) >= 12:
                break

    return tuple(cleaned[:12])


def analyze_semantics(
    code: str,
    language: str = "python",
    *,
    context: str = "",
) -> SemanticReport:
    """Analyze code intent, domains, business rules, side effects, and patterns."""
    norm_lang = language.strip().lower() or "python"
    domains = _detect_domains(code, context)
    side_effects = _extract_side_effects(code)
    line_rules = _extract_business_rules_from_lines(code)

    if norm_lang == "python":
        symbols, ast_rules, entity_candidates = _analyze_python_ast(code)
        business_rules = line_rules + ast_rules
    elif norm_lang in {"javascript", "typescript"}:
        symbols, entity_candidates = _analyze_js_ts(code)
        business_rules = line_rules
    else:
        symbols, entity_candidates = [], []
        business_rules = line_rules

    business_rules.sort(key=lambda r: (r.line, r.rule_type))
    entities = _extract_entities(entity_candidates, code)
    patterns = _detect_patterns(symbols, business_rules, side_effects, domains)

    func_symbols = [s for s in symbols if s.kind in ("function", "method")]
    if func_symbols:
        pure_count = sum(1 for s in func_symbols if s.is_pure)
        purity_ratio = round(pure_count / len(func_symbols), 2)
        intent_counts = Counter(s.intent for s in func_symbols if s.intent != "unknown")
        primary_intent: IntentKind = intent_counts.most_common(1)[0][0] if intent_counts else "unknown"
    else:
        purity_ratio = 1.0 if not side_effects else 0.0
        primary_intent = "unknown"

    domain_str = ", ".join(d.domain for d in domains[:3]) if domains else "general-purpose"
    summary = (
        f"Semantic analysis ({norm_lang}): primary intent '{primary_intent}' in {domain_str} domain(s), "
        f"{len(symbols)} symbol(s), {len(business_rules)} business rule(s), "
        f"{len(side_effects)} side effect(s), purity ratio {purity_ratio:.0%}."
    )

    return SemanticReport(
        language=norm_lang,
        primary_intent=primary_intent,
        summary=summary,
        domains=domains,
        entities=entities,
        symbols=tuple(symbols),
        business_rules=tuple(business_rules),
        side_effects=tuple(side_effects),
        patterns=tuple(patterns),
        purity_ratio=purity_ratio,
        metadata={
            "provider": "local-semantic-analyzer",
            "domain_count": len(domains),
            "symbol_count": len(symbols),
            "business_rule_count": len(business_rules),
            "side_effect_count": len(side_effects),
            "pattern_count": len(patterns),
        },
    )
