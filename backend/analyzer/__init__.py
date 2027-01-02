"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.vcs import (
    AnnotatedFinding,
    BlameInfo,
    CommitAnalysisPoint,
    FileHistoryReport,
    GitRefInfo,
    RefComparisonReport,
    VcsError,
    analyze_file_at_ref,
    analyze_file_history,
    compare_refs,
    get_file_blame,
    list_refs,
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
    "AnnotatedFinding",
    "BUILTIN_RULES",
    "BlameInfo",
    "CacheEntry",
    "CacheStats",
    "CommitAnalysisPoint",
    "FileHistoryReport",
    "Finding",
    "GitRefInfo",
    "RefComparisonReport",
    "RuleCheck",
    "RuleRegistry",
    "Severity",
    "VcsError",
    "analyze_file_at_ref",
    "analyze_file_history",
    "compare_refs",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
    "get_file_blame",
    "list_refs",
]
