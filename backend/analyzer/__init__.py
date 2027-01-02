"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.refactoring import (
    ApplyResult,
    ConflictRecord,
    RefactoringPatch,
    RollbackResult,
    RollbackSnapshot,
    SnapshotStore,
    apply_refactorings,
    detect_and_resolve_conflicts,
    propose_refactorings,
    rollback_refactoring,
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
    "ApplyResult",
    "BUILTIN_RULES",
    "CacheEntry",
    "CacheStats",
    "ConflictRecord",
    "Finding",
    "RefactoringPatch",
    "RollbackResult",
    "RollbackSnapshot",
    "RuleCheck",
    "RuleRegistry",
    "Severity",
    "SnapshotStore",
    "apply_refactorings",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
    "detect_and_resolve_conflicts",
    "propose_refactorings",
    "rollback_refactoring",
]
