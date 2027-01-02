"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.forecasting import (
    ForecastReport,
    HistoricalSnapshot,
    PeriodProjection,
    PredictedIssue,
    TeamVelocity,
    TrendSummary,
    forecast_issues,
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
    "Finding",
    "ForecastReport",
    "HistoricalSnapshot",
    "PeriodProjection",
    "PredictedIssue",
    "RuleCheck",
    "RuleRegistry",
    "Severity",
    "TeamVelocity",
    "TrendSummary",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
    "forecast_issues",
]
