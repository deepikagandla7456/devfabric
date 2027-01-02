"""Composable analysis pipeline model, validation, execution, and storage."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Literal, Mapping, Optional, Sequence
from uuid import uuid4

from backend.analyzer.registry import (
    VALID_SEVERITIES,
    AnalysisContext,
    Finding,
    RuleRegistry,
)
from backend.analyzer.rules import default_registry

StepType = Literal[
    "select_rules",
    "filter_severity",
    "filter_rules",
    "filter_line_range",
    "deduplicate",
]

VALID_STEP_TYPES: frozenset[str] = frozenset(
    {
        "select_rules",
        "filter_severity",
        "filter_rules",
        "filter_line_range",
        "deduplicate",
    }
)

SEVERITY_RANK: dict[str, int] = {
    "info": 0,
    "warning": 1,
    "error": 2,
}

DEFAULT_STEP_NAMES: dict[str, str] = {
    "select_rules": "Select Rules",
    "filter_severity": "Filter by Severity",
    "filter_rules": "Filter by Rule ID",
    "filter_line_range": "Filter by Line Range",
    "deduplicate": "Deduplicate Findings",
}

MAX_PIPELINE_STEPS = 50
MAX_SAVED_PIPELINES = 200


class PipelineValidationError(ValueError):
    """Raised when a pipeline definition fails validation."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


class PipelineNotFoundError(KeyError):
    """Raised when a saved pipeline cannot be found by ID."""


class PipelineCapacityError(RuntimeError):
    """Raised when the pipeline store reaches its configured capacity."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_string_list(value: Any, field_name: str, errors: list[str]) -> Optional[list[str]]:
    if value is None:
        return None
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        errors.append(f"{field_name} must be a list of non-empty strings.")
        return None
    return [item.strip() for item in value]


@dataclass(frozen=True)
class PipelineStep:
    """Single ordered step in an analysis pipeline."""

    type: StepType
    id: str = field(default_factory=lambda: f"step-{uuid4().hex[:8]}")
    name: str = ""
    enabled: bool = True
    config: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        step_id = self.id.strip() if isinstance(self.id, str) else ""
        if not step_id:
            step_id = f"step-{uuid4().hex[:8]}"
        object.__setattr__(self, "id", step_id)

        step_name = self.name.strip() if isinstance(self.name, str) else ""
        if not step_name:
            step_name = DEFAULT_STEP_NAMES.get(self.type, str(self.type))
        object.__setattr__(self, "name", step_name)
        object.__setattr__(self, "config", dict(self.config or {}))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "name": self.name,
            "enabled": self.enabled,
            "config": dict(self.config),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PipelineStep:
        return cls(
            id=str(data.get("id") or ""),
            type=data.get("type", ""),  # type: ignore[arg-type]
            name=str(data.get("name") or ""),
            enabled=bool(data.get("enabled", True)),
            config=dict(data.get("config") or {}) if isinstance(data.get("config"), Mapping) else {},
        )


@dataclass(frozen=True)
class AnalysisPipeline:
    """Named, ordered sequence of analysis and filter steps."""

    name: str
    steps: tuple[PipelineStep, ...]
    id: str = field(default_factory=lambda: f"pipe-{uuid4().hex[:10]}")
    description: str = ""
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        pipe_id = self.id.strip() if isinstance(self.id, str) else ""
        if not pipe_id:
            pipe_id = f"pipe-{uuid4().hex[:10]}"
        object.__setattr__(self, "id", pipe_id)
        object.__setattr__(self, "name", self.name.strip() if isinstance(self.name, str) else "")
        object.__setattr__(
            self,
            "description",
            self.description.strip() if isinstance(self.description, str) else "",
        )
        object.__setattr__(self, "steps", tuple(self.steps))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "steps": [step.to_dict() for step in self.steps],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AnalysisPipeline:
        raw_steps = data.get("steps")
        steps = (
            tuple(
                step if isinstance(step, PipelineStep) else PipelineStep.from_dict(step)
                for step in raw_steps
            )
            if isinstance(raw_steps, Sequence) and not isinstance(raw_steps, (str, bytes))
            else ()
        )
        now = _utc_now_iso()
        return cls(
            id=str(data.get("id") or ""),
            name=str(data.get("name") or ""),
            description=str(data.get("description") or ""),
            steps=steps,
            created_at=str(data.get("created_at") or now),
            updated_at=str(data.get("updated_at") or now),
        )


@dataclass(frozen=True)
class StepExecutionResult:
    """Execution summary and findings snapshot after running one pipeline step."""

    step_id: str
    step_type: str
    step_name: str
    enabled: bool
    input_count: int
    output_count: int
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class PipelineRunResult:
    """Output of executing an AnalysisPipeline over an AnalysisContext."""

    findings: tuple[Finding, ...]
    step_results: tuple[StepExecutionResult, ...]
    rules_checked: int
    language: str


def validate_pipeline(
    pipeline: AnalysisPipeline,
    registry: RuleRegistry = default_registry,
) -> None:
    """Validate a pipeline definition against registry, raising PipelineValidationError."""
    errors: list[str] = []

    if not pipeline.name:
        errors.append("Pipeline name must be a non-empty string.")
    if not pipeline.steps:
        errors.append("Pipeline must contain at least one step.")
    elif len(pipeline.steps) > MAX_PIPELINE_STEPS:
        errors.append(f"Pipeline cannot exceed {MAX_PIPELINE_STEPS} steps.")

    seen_ids: set[str] = set()
    has_enabled_select = False

    for index, step in enumerate(pipeline.steps):
        prefix = f"steps[{index}]"
        if step.id in seen_ids:
            errors.append(f"{prefix}: duplicate step id {step.id!r}.")
        seen_ids.add(step.id)

        if step.type not in VALID_STEP_TYPES:
            errors.append(
                f"{prefix}: unsupported step type {step.type!r}; "
                f"expected one of {sorted(VALID_STEP_TYPES)}."
            )
            continue

        cfg = step.config
        if step.type == "select_rules":
            if step.enabled:
                has_enabled_select = True
            rule_ids = _normalize_string_list(cfg.get("rule_ids"), f"{prefix}.config.rule_ids", errors)
            if rule_ids is not None:
                unknown = sorted(rid for rid in rule_ids if rid not in registry)
                if unknown:
                    errors.append(f"{prefix}: unknown rule_id(s): {', '.join(unknown)}.")

            exclude_ids = _normalize_string_list(
                cfg.get("exclude_rule_ids"), f"{prefix}.config.exclude_rule_ids", errors
            )
            if exclude_ids is not None:
                unknown_ex = sorted(rid for rid in exclude_ids if rid not in registry)
                if unknown_ex:
                    errors.append(f"{prefix}: unknown exclude_rule_id(s): {', '.join(unknown_ex)}.")

            language = cfg.get("language")
            if language is not None and (not isinstance(language, str) or not language.strip()):
                errors.append(f"{prefix}.config.language must be a non-empty string when provided.")

            mode = cfg.get("mode", "append")
            if mode not in ("append", "replace"):
                errors.append(f"{prefix}.config.mode must be 'append' or 'replace'.")

        elif step.type == "filter_severity":
            min_sev = cfg.get("min_severity")
            severities = cfg.get("severities")
            if min_sev is None and severities is None:
                errors.append(f"{prefix}: filter_severity requires 'min_severity' or 'severities'.")
            if min_sev is not None:
                if not isinstance(min_sev, str) or min_sev.strip().lower() not in VALID_SEVERITIES:
                    errors.append(
                        f"{prefix}.config.min_severity must be one of {sorted(VALID_SEVERITIES)}."
                    )
            if severities is not None:
                sev_list = _normalize_string_list(severities, f"{prefix}.config.severities", errors)
                if sev_list is not None:
                    if not sev_list:
                        errors.append(f"{prefix}.config.severities must not be empty.")
                    invalid = sorted(s for s in sev_list if s.lower() not in VALID_SEVERITIES)
                    if invalid:
                        errors.append(
                            f"{prefix}.config.severities contains invalid value(s): {', '.join(invalid)}."
                        )

        elif step.type == "filter_rules":
            inc = _normalize_string_list(
                cfg.get("include_rule_ids"), f"{prefix}.config.include_rule_ids", errors
            )
            exc = _normalize_string_list(
                cfg.get("exclude_rule_ids"), f"{prefix}.config.exclude_rule_ids", errors
            )
            if not inc and not exc:
                errors.append(
                    f"{prefix}: filter_rules requires at least one of 'include_rule_ids' or 'exclude_rule_ids'."
                )

        elif step.type == "filter_line_range":
            start_line = cfg.get("start_line")
            end_line = cfg.get("end_line")
            if start_line is None and end_line is None:
                errors.append(f"{prefix}: filter_line_range requires 'start_line' and/or 'end_line'.")
            if start_line is not None and (
                isinstance(start_line, bool) or not isinstance(start_line, int) or start_line < 1
            ):
                errors.append(f"{prefix}.config.start_line must be an integer >= 1.")
            if end_line is not None and (
                isinstance(end_line, bool) or not isinstance(end_line, int) or end_line < 1
            ):
                errors.append(f"{prefix}.config.end_line must be an integer >= 1.")
            if (
                isinstance(start_line, int)
                and not isinstance(start_line, bool)
                and isinstance(end_line, int)
                and not isinstance(end_line, bool)
                and start_line > end_line
            ):
                errors.append(f"{prefix}: start_line ({start_line}) cannot exceed end_line ({end_line}).")

    if pipeline.steps and not has_enabled_select:
        errors.append("Pipeline must include at least one enabled 'select_rules' step.")

    if errors:
        raise PipelineValidationError(errors)


def _execute_select_rules(
    step: PipelineStep,
    ctx: AnalysisContext,
    current: list[Finding],
    registry: RuleRegistry,
) -> tuple[list[Finding], set[str]]:
    cfg = step.config
    target_lang = cfg.get("language")
    if isinstance(target_lang, str) and target_lang.strip():
        if target_lang.strip().lower() != ctx.language:
            mode = cfg.get("mode", "append")
            return ([] if mode == "replace" else list(current)), set()

    rule_ids = cfg.get("rule_ids")
    exclude_rule_ids = cfg.get("exclude_rule_ids")
    include_disabled = bool(cfg.get("include_disabled", False))

    composed = registry.compose(
        rule_ids=rule_ids if rule_ids is not None else None,
        exclude_rule_ids=exclude_rule_ids if exclude_rule_ids is not None else None,
        language=ctx.language,
        include_disabled=include_disabled or (rule_ids is not None),
    )

    rules_to_run = composed.list_rules(
        language=ctx.language,
        include_disabled=include_disabled or (rule_ids is not None),
    )
    produced: list[Finding] = []
    checked_ids: set[str] = set()
    for rule in rules_to_run:
        checked_ids.add(rule.rule_id)
        produced.extend(rule.check(ctx, rule))

    mode = cfg.get("mode", "append")
    if mode == "replace":
        return produced, checked_ids
    return [*current, *produced], checked_ids


def _execute_filter_severity(step: PipelineStep, current: list[Finding]) -> list[Finding]:
    cfg = step.config
    result = list(current)
    min_sev = cfg.get("min_severity")
    if isinstance(min_sev, str):
        min_rank = SEVERITY_RANK[min_sev.strip().lower()]
        result = [f for f in result if SEVERITY_RANK.get(f.severity, 0) >= min_rank]
    severities = cfg.get("severities")
    if isinstance(severities, list):
        allowed = {s.strip().lower() for s in severities}
        result = [f for f in result if f.severity.lower() in allowed]
    return result


def _execute_filter_rules(step: PipelineStep, current: list[Finding]) -> list[Finding]:
    cfg = step.config
    result = list(current)
    inc = cfg.get("include_rule_ids")
    if isinstance(inc, list) and inc:
        inc_set = {s.strip() for s in inc}
        result = [f for f in result if f.rule_id in inc_set]
    exc = cfg.get("exclude_rule_ids")
    if isinstance(exc, list) and exc:
        exc_set = {s.strip() for s in exc}
        result = [f for f in result if f.rule_id not in exc_set]
    return result


def _execute_filter_line_range(step: PipelineStep, current: list[Finding]) -> list[Finding]:
    cfg = step.config
    start_line: Optional[int] = cfg.get("start_line")
    end_line: Optional[int] = cfg.get("end_line")
    include_file_level = bool(cfg.get("include_file_level", False))

    result: list[Finding] = []
    for finding in current:
        if finding.line is None:
            if include_file_level:
                result.append(finding)
            continue
        if start_line is not None and finding.line < start_line:
            continue
        if end_line is not None and finding.line > end_line:
            continue
        result.append(finding)
    return result


def _execute_deduplicate(current: list[Finding]) -> list[Finding]:
    seen: set[tuple[str, Optional[int], str, str]] = set()
    unique: list[Finding] = []
    for finding in current:
        key = (finding.rule_id, finding.line, finding.message, finding.severity)
        if key not in seen:
            seen.add(key)
            unique.append(finding)
    return unique


def run_pipeline(
    pipeline: AnalysisPipeline,
    ctx: AnalysisContext,
    registry: RuleRegistry = default_registry,
) -> PipelineRunResult:
    """Validate and execute pipeline over ctx, returning findings and per-step trace."""
    validate_pipeline(pipeline, registry=registry)

    current: list[Finding] = []
    step_results: list[StepExecutionResult] = []
    checked_rule_ids: set[str] = set()

    for step in pipeline.steps:
        input_count = len(current)
        if not step.enabled:
            step_results.append(
                StepExecutionResult(
                    step_id=step.id,
                    step_type=step.type,
                    step_name=step.name,
                    enabled=False,
                    input_count=input_count,
                    output_count=input_count,
                    findings=tuple(current),
                )
            )
            continue

        if step.type == "select_rules":
            current, step_checked = _execute_select_rules(step, ctx, current, registry)
            checked_rule_ids.update(step_checked)
        elif step.type == "filter_severity":
            current = _execute_filter_severity(step, current)
        elif step.type == "filter_rules":
            current = _execute_filter_rules(step, current)
        elif step.type == "filter_line_range":
            current = _execute_filter_line_range(step, current)
        elif step.type == "deduplicate":
            current = _execute_deduplicate(current)

        step_results.append(
            StepExecutionResult(
                step_id=step.id,
                step_type=step.type,
                step_name=step.name,
                enabled=True,
                input_count=input_count,
                output_count=len(current),
                findings=tuple(current),
            )
        )

    return PipelineRunResult(
        findings=tuple(current),
        step_results=tuple(step_results),
        rules_checked=len(checked_rule_ids),
        language=ctx.language,
    )


class PipelineStore:
    """Thread-safe in-memory store for saved analysis pipelines."""

    def __init__(self, *, max_pipelines: int = MAX_SAVED_PIPELINES) -> None:
        self._max_pipelines = max_pipelines
        self._pipelines: dict[str, AnalysisPipeline] = {}
        self._lock = Lock()

    def save(
        self,
        pipeline: AnalysisPipeline,
        *,
        registry: RuleRegistry = default_registry,
    ) -> AnalysisPipeline:
        validate_pipeline(pipeline, registry=registry)
        now = _utc_now_iso()
        with self._lock:
            existing = self._pipelines.get(pipeline.id)
            if existing is None and len(self._pipelines) >= self._max_pipelines:
                raise PipelineCapacityError(
                    f"Pipeline store limit ({self._max_pipelines}) reached."
                )
            stored = AnalysisPipeline(
                id=pipeline.id,
                name=pipeline.name,
                description=pipeline.description,
                steps=pipeline.steps,
                created_at=existing.created_at if existing else now,
                updated_at=now,
            )
            self._pipelines[stored.id] = stored
            return stored

    def list(self) -> list[AnalysisPipeline]:
        with self._lock:
            return list(self._pipelines.values())

    def get(self, pipeline_id: str) -> AnalysisPipeline:
        with self._lock:
            pipeline = self._pipelines.get(pipeline_id)
            if pipeline is None:
                raise PipelineNotFoundError(f"Pipeline {pipeline_id!r} not found.")
            return pipeline

    def delete(self, pipeline_id: str) -> bool:
        with self._lock:
            return self._pipelines.pop(pipeline_id, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._pipelines.clear()
