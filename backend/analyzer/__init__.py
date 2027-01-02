"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.multimodal import (
    CommitRecord,
    CrossModalInsight,
    MultiModalAnalysisReport,
    MultiModalScores,
    analyze_multimodal,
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
    "CommitRecord",
    "CrossModalInsight",
    "Finding",
    "MultiModalAnalysisReport",
    "MultiModalScores",
    "RuleCheck",
    "RuleRegistry",
    "Severity",
    "analyze_multimodal",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
]
