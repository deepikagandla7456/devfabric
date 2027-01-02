"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.semantic import (
    BusinessRule,
    DomainTag,
    SemanticPattern,
    SemanticReport,
    SideEffect,
    SymbolSemantics,
    analyze_semantics,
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
    "BusinessRule",
    "CacheEntry",
    "CacheStats",
    "DomainTag",
    "Finding",
    "RuleCheck",
    "RuleRegistry",
    "SemanticPattern",
    "SemanticReport",
    "Severity",
    "SideEffect",
    "SymbolSemantics",
    "analyze_semantics",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
]
