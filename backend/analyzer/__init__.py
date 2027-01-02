"""Extensible analyzer rule registry package."""

from backend.analyzer.ab_testing import (
    ComparisonSummary,
    Experiment,
    ExperimentStore,
    ExperimentSummary,
    RuleVariantSpec,
    SampleInput,
    VariantMetrics,
    assign_variant,
    summarize_experiment,
)
from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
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
    "ComparisonSummary",
    "Experiment",
    "ExperimentStore",
    "ExperimentSummary",
    "Finding",
    "RuleCheck",
    "RuleRegistry",
    "RuleVariantSpec",
    "SampleInput",
    "Severity",
    "VariantMetrics",
    "assign_variant",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
    "summarize_experiment",
]
