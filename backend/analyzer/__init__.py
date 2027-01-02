"""Extensible analyzer rule registry package."""

from backend.analyzer.cache import (
    AnalysisCache,
    CacheEntry,
    CacheStats,
    compute_content_hash,
)
from backend.analyzer.explainability import (
    CodeEvidence,
    ExplainedFinding,
    FindingExplanation,
    analyze_with_explanations,
    explain_finding,
    explain_findings,
    extract_code_evidence,
    list_rule_explanations,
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
    "CodeEvidence",
    "ExplainedFinding",
    "Finding",
    "FindingExplanation",
    "RuleCheck",
    "RuleRegistry",
    "Severity",
    "analyze_with_explanations",
    "compute_content_hash",
    "create_default_registry",
    "default_registry",
    "explain_finding",
    "explain_findings",
    "extract_code_evidence",
    "list_rule_explanations",
]
