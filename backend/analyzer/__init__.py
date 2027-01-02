"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.ml_feedback import (
    FeedbackExample,
    MLFeedbackLoop,
    ModelMetrics,
    OnlineLogisticModel,
    ScoredFinding,
    TrainingRun,
    extract_finding_features,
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
    "FeedbackExample",
    "Finding",
    "MLFeedbackLoop",
    "ModelMetrics",
    "OnlineLogisticModel",
    "RuleCheck",
    "RuleRegistry",
    "ScoredFinding",
    "Severity",
    "TrainingRun",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
    "extract_finding_features",
]
