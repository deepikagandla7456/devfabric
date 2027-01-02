"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.personalization import (
    CodingStyleProfile,
    PersonalizedAnalysisResult,
    PersonalizedFinding,
    ProfileStore,
    StylePreferences,
    UserProfile,
    analyze_with_personalization,
    personalize_findings,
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
    "CodingStyleProfile",
    "Finding",
    "PersonalizedAnalysisResult",
    "PersonalizedFinding",
    "ProfileStore",
    "RuleCheck",
    "RuleRegistry",
    "Severity",
    "StylePreferences",
    "UserProfile",
    "analyze_with_personalization",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
    "personalize_findings",
]
