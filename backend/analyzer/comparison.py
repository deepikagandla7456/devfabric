"""Compare two DevFabric analysis results to highlight regressions and fixes."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Literal, Optional, Sequence

from backend.analyzer.registry import Finding
from backend.analyzer.rules import default_registry

ComparisonStatus = Literal["improved", "regressed", "unchanged"]


@dataclass(frozen=True)
class ComparisonResult:
    """Structured diff between baseline and target analysis runs."""

    status: ComparisonStatus
    baseline_count: int
    target_count: int
    net_delta: int
    unchanged_count: int
    added: tuple[Finding, ...]
    resolved: tuple[Finding, ...]
    severity_deltas: dict[str, int]
    summary: str


def _key(finding: Finding) -> tuple[str, str]:
    return (finding.rule_id, finding.message)


def compare_findings(
    baseline: Sequence[Finding],
    target: Sequence[Finding],
) -> ComparisonResult:
    """Diff two sequences of ``Finding`` objects (multiset-aware)."""
    base_counter = Counter(_key(f) for f in baseline)
    target_counter = Counter(_key(f) for f in target)
    unchanged_count = sum((base_counter & target_counter).values())

    rem_base = Counter(base_counter)
    added: list[Finding] = []
    for f in target:
        k = _key(f)
        if rem_base[k] > 0:
            rem_base[k] -= 1
        else:
            added.append(f)

    rem_target = Counter(target_counter)
    resolved: list[Finding] = []
    for f in baseline:
        k = _key(f)
        if rem_target[k] > 0:
            rem_target[k] -= 1
        else:
            resolved.append(f)

    base_sev = Counter(f.severity for f in baseline)
    target_sev = Counter(f.severity for f in target)
    sev_deltas = {
        sev: target_sev.get(sev, 0) - base_sev.get(sev, 0)
        for sev in ("error", "warning", "info")
    }

    net_delta = len(target) - len(baseline)
    if net_delta < 0:
        status: ComparisonStatus = "improved"
    elif net_delta > 0:
        status = "regressed"
    else:
        status = "unchanged"

    summary = (
        f"Comparison status: {status} ({len(baseline)} -> {len(target)}, "
        f"delta {net_delta:+d}; +{len(added)} added, -{len(resolved)} resolved, "
        f"{unchanged_count} unchanged)."
    )
    return ComparisonResult(
        status=status,
        baseline_count=len(baseline),
        target_count=len(target),
        net_delta=net_delta,
        unchanged_count=unchanged_count,
        added=tuple(added),
        resolved=tuple(resolved),
        severity_deltas=sev_deltas,
        summary=summary,
    )


def compare_code_snapshots(
    baseline_code: str,
    target_code: str,
    language: str = "python",
    *,
    exclude_rule_ids: Optional[Sequence[str]] = None,
) -> ComparisonResult:
    """Analyze two code snapshots and compare their findings."""
    norm_lang = language.strip().lower() or "python"
    base_findings = default_registry.run(
        baseline_code, language=norm_lang, exclude_rule_ids=exclude_rule_ids
    )
    target_findings = default_registry.run(
        target_code, language=norm_lang, exclude_rule_ids=exclude_rule_ids
    )
    return compare_findings(base_findings, target_findings)
