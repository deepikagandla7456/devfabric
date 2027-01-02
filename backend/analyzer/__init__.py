"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.prioritization import (
    DEFAULT_PATH_BOOSTS,
    DEFAULT_RULE_PROFILES,
    DEFAULT_SEVERITY_PROFILES,
    FindingPrioritizer,
    PrioritizedFinding,
    PriorityTier,
    PriorityWeights,
    RuleProfile,
    default_prioritizer,
    prioritize_findings,
    score_finding,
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
    "DEFAULT_PATH_BOOSTS",
    "DEFAULT_RULE_PROFILES",
    "DEFAULT_SEVERITY_PROFILES",
    "Finding",
    "FindingPrioritizer",
    "PrioritizedFinding",
    "PriorityTier",
    "PriorityWeights",
    "RuleCheck",
    "RuleProfile",
    "RuleRegistry",
    "Severity",
    "compute_content_hash",
    "create_default_registry",
    "default_prioritizer",
    "default_registry",
    "prioritize_findings",
    "score_finding",
]
