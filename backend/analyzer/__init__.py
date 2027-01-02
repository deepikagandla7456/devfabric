"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.pipeline import (
    AnalysisPipeline,
    PipelineCapacityError,
    PipelineNotFoundError,
    PipelineRunResult,
    PipelineStep,
    PipelineStore,
    PipelineValidationError,
    StepExecutionResult,
    run_pipeline,
    validate_pipeline,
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
    "AnalysisPipeline",
    "AnalyzerRule",
    "BUILTIN_RULES",
    "CacheEntry",
    "CacheStats",
    "Finding",
    "PipelineCapacityError",
    "PipelineNotFoundError",
    "PipelineRunResult",
    "PipelineStep",
    "PipelineStore",
    "PipelineValidationError",
    "RuleCheck",
    "RuleRegistry",
    "Severity",
    "StepExecutionResult",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
    "run_pipeline",
    "validate_pipeline",
]
