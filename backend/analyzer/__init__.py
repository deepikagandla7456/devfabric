"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.completion import (
    CompletionReport,
    CompletionSuggestion,
    ContextFileSnippet,
    ContextSummary,
    extract_completion_context,
    generate_completions,
)
from backend.analyzer.registry import (
    AnalysisContext,
    AnalyzerRule,
    Finding,
    RuleCheck,
    RuleRegistry,
    Severity,
)
from backend.analyzer.rules import (
    BUILTIN_RULES,
    create_default_registry,
    default_registry,
)

__all__ = [
    "AnalysisCache",
    "AnalysisContext",
    "AnalyzerRule",
    "BUILTIN_RULES",
    "CacheEntry",
    "CacheStats",
    "CompletionReport",
    "CompletionSuggestion",
    "ContextFileSnippet",
    "ContextSummary",
    "Finding",
    "RuleCheck",
    "RuleRegistry",
    "Severity",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
    "extract_completion_context",
    "generate_completions",
]
