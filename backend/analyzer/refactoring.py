"""Safe automatic refactoring with conflict resolution and automatic rollback.

Runs locally with zero external dependencies beyond the Python standard library
and ``backend.js_parser``. Patches are validated before and after application,
and any post-apply syntax/structure error automatically rolls back to the
captured snapshot.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal, Optional, Sequence
from uuid import uuid4

from backend.js_parser import analyze_structure, tokenize as js_tokenize

Confidence = Literal["high", "medium", "low"]
Safety = Literal["safe", "review"]
ConflictStrategy = Literal[
    "highest_confidence",
    "first_wins",
    "last_wins",
    "skip_conflicts",
    "fail_on_conflict",
]
ConflictResolution = Literal[
    "kept_highest_confidence",
    "kept_first",
    "kept_last",
    "skipped_all",
    "manual_required",
]

_CONFIDENCE_RANK: dict[str, int] = {"high": 3, "medium": 2, "low": 1}
_SAFETY_RANK: dict[str, int] = {"safe": 2, "review": 1}

_PY_BARE_EXCEPT_RE = re.compile(r"^(\s*)except\s*:\s*(#.*)?$")
_PY_NONE_EQ_RE = re.compile(r"(?<![=!<>])==\s*None\b")
_PY_NONE_NE_RE = re.compile(r"!=\s*None\b")
_PY_MUTABLE_DEFAULT_RE = re.compile(
    r"^(\s*(?:async\s+)?def\s+\w+\s*\()([^)]*?)(\b\w+\s*=\s*(?:\[\]|\{\}))([^)]*\)\s*(?:->[^:]+)?:)(.*)$"
)
_PY_BOOL_EQ_TRUE_RE = re.compile(r"\b(\w+)\s*==\s*True\b")
_PY_BOOL_EQ_FALSE_RE = re.compile(r"\b(\w+)\s*==\s*False\b")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class RefactoringPatch:
    """A concrete, line-range refactoring transformation."""

    patch_id: str
    rule_id: str
    title: str
    description: str
    language: str
    start_line: int  # 1-indexed, inclusive
    end_line: int  # 1-indexed, inclusive
    original_text: str
    replacement_text: str
    confidence: Confidence = "high"
    safety: Safety = "safe"


@dataclass(frozen=True)
class ConflictRecord:
    """Describes overlapping patches and how the conflict was resolved."""

    patch_ids: tuple[str, ...]
    start_line: int
    end_line: int
    resolution: ConflictResolution
    selected_patch_id: Optional[str]
    reason: str


@dataclass(frozen=True)
class SkippedPatch:
    """A patch that was not applied, along with the reason."""

    patch_id: str
    rule_id: str
    reason: str


@dataclass(frozen=True)
class RollbackSnapshot:
    """Immutable snapshot captured before applying refactorings."""

    snapshot_id: str
    language: str
    original_code: str
    original_hash: str
    applied_patch_ids: tuple[str, ...]
    result_hash: str
    created_at: str


@dataclass(frozen=True)
class ApplyResult:
    """Result of applying refactoring patches with safety checks."""

    applied: bool
    rolled_back: bool
    rollback_reason: Optional[str]
    code: str
    diff: str
    applied_patches: tuple[RefactoringPatch, ...]
    skipped_patches: tuple[SkippedPatch, ...]
    conflicts: tuple[ConflictRecord, ...]
    snapshot: RollbackSnapshot
    validation_error: Optional[str] = None
    dry_run: bool = False


@dataclass(frozen=True)
class RollbackResult:
    """Result of restoring code from a rollback snapshot."""

    restored: bool
    snapshot_id: str
    code: str
    restored_hash: str
    language: str


class SnapshotStore:
    """Thread-safe, bounded in-memory store for rollback snapshots."""

    def __init__(self, max_entries: int = 200) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be a positive integer.")
        self._max_entries = max_entries
        self._entries: OrderedDict[str, RollbackSnapshot] = OrderedDict()
        self._lock = threading.Lock()

    def save(self, snapshot: RollbackSnapshot) -> RollbackSnapshot:
        with self._lock:
            self._entries[snapshot.snapshot_id] = snapshot
            self._entries.move_to_end(snapshot.snapshot_id)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
        return snapshot

    def get(self, snapshot_id: str) -> Optional[RollbackSnapshot]:
        with self._lock:
            return self._entries.get(snapshot_id)

    def delete(self, snapshot_id: str) -> bool:
        with self._lock:
            return self._entries.pop(snapshot_id, None) is not None

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


default_snapshot_store = SnapshotStore()


def _split_code_and_comment_python(line: str) -> tuple[str, str]:
    """Split a Python line into code prefix and trailing comment outside strings."""
    in_quote: Optional[str] = None
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_quote:
            if ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
            continue
        if ch in ("'", '"'):
            in_quote = ch
        elif ch == "#":
            return line[:idx], line[idx:]
    return line, ""


def _make_patch_id(rule_id: str, start_line: int, end_line: int, index: int) -> str:
    slug = rule_id.replace(".", "-")
    return f"{slug}-L{start_line}-{end_line}-{index}"


def _propose_python_refactorings(code: str) -> list[RefactoringPatch]:
    lines = code.splitlines()
    patches: list[RefactoringPatch] = []
    counter = 0

    for line_no, line in enumerate(lines, start=1):
        # 1. Bare except -> except Exception:
        bare_match = _PY_BARE_EXCEPT_RE.match(line)
        if bare_match:
            indent, comment = bare_match.group(1), bare_match.group(2) or ""
            suffix = f"  {comment}" if comment else ""
            replacement = f"{indent}except Exception:{suffix}"
            counter += 1
            patches.append(
                RefactoringPatch(
                    patch_id=_make_patch_id("python.bare-except", line_no, line_no, counter),
                    rule_id="python.bare-except",
                    title="Replace bare except with except Exception",
                    description="Avoid catching BaseException subclasses like KeyboardInterrupt or SystemExit.",
                    language="python",
                    start_line=line_no,
                    end_line=line_no,
                    original_text=line,
                    replacement_text=replacement,
                    confidence="high",
                    safety="safe",
                )
            )
            continue

        code_part, comment_part = _split_code_and_comment_python(line)

        # 2. == None / != None -> is None / is not None
        updated_none = _PY_NONE_NE_RE.sub("is not None", _PY_NONE_EQ_RE.sub("is None", code_part))
        if updated_none != code_part:
            counter += 1
            patches.append(
                RefactoringPatch(
                    patch_id=_make_patch_id("python.none-is-comparison", line_no, line_no, counter),
                    rule_id="python.none-is-comparison",
                    title="Use identity comparison for None",
                    description="PEP 8 recommends `is None` / `is not None` instead of `== None` / `!= None`.",
                    language="python",
                    start_line=line_no,
                    end_line=line_no,
                    original_text=line,
                    replacement_text=updated_none + comment_part,
                    confidence="high",
                    safety="safe",
                )
            )

        # 3. == True / == False simplification
        updated_bool = _PY_BOOL_EQ_FALSE_RE.sub(
            r"not \1",
            _PY_BOOL_EQ_TRUE_RE.sub(r"\1", code_part),
        )
        if updated_bool != code_part and updated_bool != updated_none:
            counter += 1
            patches.append(
                RefactoringPatch(
                    patch_id=_make_patch_id("python.bool-literal-comparison", line_no, line_no, counter),
                    rule_id="python.bool-literal-comparison",
                    title="Simplify comparison to boolean literal",
                    description="Prefer direct truthiness checks over `== True` / `== False`.",
                    language="python",
                    start_line=line_no,
                    end_line=line_no,
                    original_text=line,
                    replacement_text=updated_bool + comment_part,
                    confidence="medium",
                    safety="review",
                )
            )

        # 4. Mutable default argument (list/dict literal)
        mut_match = _PY_MUTABLE_DEFAULT_RE.match(code_part)
        if mut_match:
            prefix, before, arg_def, after, rest = mut_match.groups()
            arg_name = arg_def.split("=", 1)[0].strip()
            replacement_sig = f"{prefix}{before}{arg_name}=None{after}{rest}{comment_part}"
            counter += 1
            patches.append(
                RefactoringPatch(
                    patch_id=_make_patch_id("python.mutable-default-arg", line_no, line_no, counter),
                    rule_id="python.mutable-default-arg",
                    title="Replace mutable default argument with None",
                    description=(
                        f"Parameter `{arg_name}` uses a mutable default literal; replace with `None` "
                        "and initialize inside the function body."
                    ),
                    language="python",
                    start_line=line_no,
                    end_line=line_no,
                    original_text=line,
                    replacement_text=replacement_sig,
                    confidence="medium",
                    safety="review",
                )
            )

        # 5. Trailing whitespace cleanup
        stripped_end = line.rstrip(" \t")
        if stripped_end != line:
            counter += 1
            patches.append(
                RefactoringPatch(
                    patch_id=_make_patch_id("python.trailing-whitespace", line_no, line_no, counter),
                    rule_id="python.trailing-whitespace",
                    title="Remove trailing whitespace",
                    description="Trim trailing spaces or tabs at the end of the line.",
                    language="python",
                    start_line=line_no,
                    end_line=line_no,
                    original_text=line,
                    replacement_text=stripped_end,
                    confidence="high",
                    safety="safe",
                )
            )

    return patches


def _propose_js_ts_refactorings(code: str, language: str) -> list[RefactoringPatch]:
    lines = code.splitlines()
    tokens = js_tokenize(code)
    patches: list[RefactoringPatch] = []
    counter = 0

    line_offsets: list[int] = []
    offset = 0
    for line in code.splitlines(keepends=True):
        line_offsets.append(offset)
        offset += len(line)

    # Group token-level replacements by line so strings/comments are never touched.
    per_line_var: dict[int, list[tuple[int, int, str]]] = {}
    per_line_eq: dict[int, list[tuple[int, int, str]]] = {}

    for idx, tok in enumerate(tokens):
        if tok.kind == "keyword" and tok.value == "var":
            col_start = tok.start - line_offsets[tok.line - 1]
            col_end = tok.end - line_offsets[tok.line - 1]
            per_line_var.setdefault(tok.line, []).append((col_start, col_end, "let"))
        elif tok.kind == "punctuator" and tok.value in ("==", "!="):
            # Keep idiomatic `== null` / `!= null` checks untouched.
            next_tok = tokens[idx + 1] if idx + 1 < len(tokens) else None
            if next_tok is not None and next_tok.value == "null":
                continue
            col_start = tok.start - line_offsets[tok.line - 1]
            col_end = tok.end - line_offsets[tok.line - 1]
            per_line_eq.setdefault(tok.line, []).append((col_start, col_end, tok.value + "="))

    def _apply_col_edits(original: str, edits: list[tuple[int, int, str]]) -> str:
        result = original
        for start, end, repl in sorted(edits, key=lambda e: e[0], reverse=True):
            result = result[:start] + repl + result[end:]
        return result

    for line_no, line in enumerate(lines, start=1):
        if line_no in per_line_var:
            counter += 1
            patches.append(
                RefactoringPatch(
                    patch_id=_make_patch_id(f"{language}.var-to-let", line_no, line_no, counter),
                    rule_id=f"{language}.var-to-let",
                    title="Replace var with let",
                    description="Use block-scoped `let` instead of function-scoped `var`.",
                    language=language,
                    start_line=line_no,
                    end_line=line_no,
                    original_text=line,
                    replacement_text=_apply_col_edits(line, per_line_var[line_no]),
                    confidence="high",
                    safety="safe",
                )
            )
        if line_no in per_line_eq:
            counter += 1
            patches.append(
                RefactoringPatch(
                    patch_id=_make_patch_id(f"{language}.strict-equality", line_no, line_no, counter),
                    rule_id=f"{language}.strict-equality",
                    title="Use strict equality operator",
                    description="Prefer `===` / `!==` over loose equality `==` / `!=` to avoid type coercion.",
                    language=language,
                    start_line=line_no,
                    end_line=line_no,
                    original_text=line,
                    replacement_text=_apply_col_edits(line, per_line_eq[line_no]),
                    confidence="high",
                    safety="safe",
                )
            )
        stripped_end = line.rstrip(" \t")
        if stripped_end != line:
            counter += 1
            patches.append(
                RefactoringPatch(
                    patch_id=_make_patch_id(f"{language}.trailing-whitespace", line_no, line_no, counter),
                    rule_id=f"{language}.trailing-whitespace",
                    title="Remove trailing whitespace",
                    description="Trim trailing spaces or tabs at the end of the line.",
                    language=language,
                    start_line=line_no,
                    end_line=line_no,
                    original_text=line,
                    replacement_text=stripped_end,
                    confidence="high",
                    safety="safe",
                )
            )

    return patches


def propose_refactorings(
    code: str,
    language: str = "python",
    *,
    safe_only: bool = False,
) -> list[RefactoringPatch]:
    """Propose deterministic, line-anchored refactoring patches for ``code``."""
    normalized_lang = language.strip().lower() or "python"
    if normalized_lang == "python":
        patches = _propose_python_refactorings(code)
    elif normalized_lang in {"javascript", "typescript"}:
        patches = _propose_js_ts_refactorings(code, normalized_lang)
    else:
        patches = []
        counter = 0
        for line_no, line in enumerate(code.splitlines(), start=1):
            stripped_end = line.rstrip(" \t")
            if stripped_end != line:
                counter += 1
                patches.append(
                    RefactoringPatch(
                        patch_id=_make_patch_id(f"{normalized_lang}.trailing-whitespace", line_no, line_no, counter),
                        rule_id=f"{normalized_lang}.trailing-whitespace",
                        title="Remove trailing whitespace",
                        description="Trim trailing spaces or tabs at the end of the line.",
                        language=normalized_lang,
                        start_line=line_no,
                        end_line=line_no,
                        original_text=line,
                        replacement_text=stripped_end,
                        confidence="high",
                        safety="safe",
                    )
                )

    if safe_only:
        patches = [p for p in patches if p.safety == "safe"]
    return patches


def _patches_overlap(a: RefactoringPatch, b: RefactoringPatch) -> bool:
    return a.start_line <= b.end_line and b.start_line <= a.end_line


def _cluster_conflicts(patches: Sequence[RefactoringPatch]) -> list[list[tuple[int, RefactoringPatch]]]:
    """Group patches into connected overlapping line-range clusters."""
    indexed = sorted(enumerate(patches), key=lambda pair: (pair[1].start_line, pair[1].end_line, pair[0]))
    clusters: list[list[tuple[int, RefactoringPatch]]] = []

    for item in indexed:
        _, patch = item
        if not clusters:
            clusters.append([item])
            continue
        last_cluster = clusters[-1]
        if any(_patches_overlap(existing, patch) for _, existing in last_cluster):
            last_cluster.append(item)
        else:
            clusters.append([item])

    return clusters


def detect_and_resolve_conflicts(
    patches: Sequence[RefactoringPatch],
    strategy: ConflictStrategy = "highest_confidence",
) -> tuple[list[RefactoringPatch], list[SkippedPatch], list[ConflictRecord], bool]:
    """Resolve overlapping patches according to ``strategy``.

    Returns ``(selected, skipped, conflicts, requires_manual_resolution)``.
    """
    selected: list[RefactoringPatch] = []
    skipped: list[SkippedPatch] = []
    conflicts: list[ConflictRecord] = []
    requires_manual = False

    for cluster in _cluster_conflicts(patches):
        if len(cluster) == 1:
            selected.append(cluster[0][1])
            continue

        start = min(p.start_line for _, p in cluster)
        end = max(p.end_line for _, p in cluster)
        patch_ids = tuple(p.patch_id for _, p in cluster)

        if strategy == "fail_on_conflict":
            requires_manual = True
            conflicts.append(
                ConflictRecord(
                    patch_ids=patch_ids,
                    start_line=start,
                    end_line=end,
                    resolution="manual_required",
                    selected_patch_id=None,
                    reason="Overlapping patches require manual resolution under 'fail_on_conflict'.",
                )
            )
            for _, p in cluster:
                skipped.append(
                    SkippedPatch(patch_id=p.patch_id, rule_id=p.rule_id, reason="Conflict requires manual resolution.")
                )
            continue

        if strategy == "skip_conflicts":
            conflicts.append(
                ConflictRecord(
                    patch_ids=patch_ids,
                    start_line=start,
                    end_line=end,
                    resolution="skipped_all",
                    selected_patch_id=None,
                    reason="All overlapping patches were skipped under 'skip_conflicts'.",
                )
            )
            for _, p in cluster:
                skipped.append(
                    SkippedPatch(patch_id=p.patch_id, rule_id=p.rule_id, reason="Skipped due to line-range conflict.")
                )
            continue

        if strategy == "first_wins":
            winner = min(cluster, key=lambda pair: pair[0])[1]
            resolution: ConflictResolution = "kept_first"
            reason = f"Kept earliest patch `{winner.patch_id}` under 'first_wins'."
        elif strategy == "last_wins":
            winner = max(cluster, key=lambda pair: pair[0])[1]
            resolution = "kept_last"
            reason = f"Kept latest patch `{winner.patch_id}` under 'last_wins'."
        else:
            winner = max(
                cluster,
                key=lambda pair: (
                    _CONFIDENCE_RANK.get(pair[1].confidence, 0),
                    _SAFETY_RANK.get(pair[1].safety, 0),
                    -pair[0],
                ),
            )[1]
            resolution = "kept_highest_confidence"
            reason = f"Kept `{winner.patch_id}` ({winner.confidence} confidence, {winner.safety})."

        selected.append(winner)
        conflicts.append(
            ConflictRecord(
                patch_ids=patch_ids,
                start_line=start,
                end_line=end,
                resolution=resolution,
                selected_patch_id=winner.patch_id,
                reason=reason,
            )
        )
        for _, p in cluster:
            if p.patch_id != winner.patch_id:
                skipped.append(
                    SkippedPatch(
                        patch_id=p.patch_id,
                        rule_id=p.rule_id,
                        reason=f"Conflicted with `{winner.patch_id}` on line(s) {start}-{end}.",
                    )
                )

    return selected, skipped, conflicts, requires_manual


def validate_code(code: str, language: str) -> Optional[str]:
    """Return an error description if ``code`` fails syntax/structure checks."""
    normalized_lang = language.strip().lower()
    if normalized_lang == "python":
        try:
            ast.parse(code)
        except SyntaxError as exc:
            return f"Python syntax error on line {exc.lineno}: {exc.msg}"
    elif normalized_lang in {"javascript", "typescript"}:
        structure = analyze_structure(code)
        if not structure.ok and structure.errors:
            return "; ".join(f"Line {err.line}: {err.message}" for err in structure.errors)
    return None


def _build_unified_diff(original: str, updated: str) -> str:
    diff_lines = difflib.unified_diff(
        original.splitlines(keepends=True),
        updated.splitlines(keepends=True),
        fromfile="before",
        tofile="after",
    )
    return "".join(diff_lines)


def _apply_patches_to_text(code: str, patches: Sequence[RefactoringPatch]) -> str:
    """Apply verified, non-overlapping patches from bottom to top."""
    has_trailing_newline = code.endswith("\n")
    lines = code.splitlines()

    for patch in sorted(patches, key=lambda p: (p.start_line, p.end_line), reverse=True):
        replacement_lines = patch.replacement_text.splitlines() if patch.replacement_text != "" else [""]
        lines[patch.start_line - 1 : patch.end_line] = replacement_lines

    result = "\n".join(lines)
    if has_trailing_newline:
        result += "\n"
    return result


def apply_refactorings(
    code: str,
    patches: Sequence[RefactoringPatch],
    *,
    language: str = "python",
    conflict_strategy: ConflictStrategy = "highest_confidence",
    dry_run: bool = False,
    snapshot_store: Optional[SnapshotStore] = default_snapshot_store,
) -> ApplyResult:
    """Apply ``patches`` to ``code`` with conflict resolution and automatic rollback.

    If a patch targets stale text (does not match the current lines), it is
    skipped safely. If post-apply validation fails, the original code is
    restored automatically and ``rolled_back`` is set to ``True``.
    """
    normalized_lang = language.strip().lower() or "python"
    original_hash = _sha256_text(code)
    lines = code.splitlines()
    snapshot_id = uuid4().hex[:12]

    # 1. Verify patch bounds and original_text to guard against stale patches.
    valid_patches: list[RefactoringPatch] = []
    skipped: list[SkippedPatch] = []
    for patch in patches:
        if patch.start_line < 1 or patch.end_line < patch.start_line or patch.end_line > len(lines):
            skipped.append(
                SkippedPatch(
                    patch_id=patch.patch_id,
                    rule_id=patch.rule_id,
                    reason=f"Line range {patch.start_line}-{patch.end_line} is out of bounds.",
                )
            )
            continue
        actual_text = "\n".join(lines[patch.start_line - 1 : patch.end_line])
        if actual_text != patch.original_text:
            skipped.append(
                SkippedPatch(
                    patch_id=patch.patch_id,
                    rule_id=patch.rule_id,
                    reason="Target lines no longer match patch original_text (stale patch).",
                )
            )
            continue
        valid_patches.append(patch)

    # 2. Resolve overlapping line-range conflicts.
    selected, conflict_skipped, conflicts, requires_manual = detect_and_resolve_conflicts(
        valid_patches, strategy=conflict_strategy
    )
    skipped.extend(conflict_skipped)

    if requires_manual:
        snapshot = RollbackSnapshot(
            snapshot_id=snapshot_id,
            language=normalized_lang,
            original_code=code,
            original_hash=original_hash,
            applied_patch_ids=(),
            result_hash=original_hash,
            created_at=_utc_now_iso(),
        )
        if snapshot_store is not None and not dry_run:
            snapshot_store.save(snapshot)
        return ApplyResult(
            applied=False,
            rolled_back=True,
            rollback_reason="Unresolved conflicts aborted apply under 'fail_on_conflict'.",
            code=code,
            diff="",
            applied_patches=(),
            skipped_patches=tuple(skipped),
            conflicts=tuple(conflicts),
            snapshot=snapshot,
            dry_run=dry_run,
        )

    if not selected:
        snapshot = RollbackSnapshot(
            snapshot_id=snapshot_id,
            language=normalized_lang,
            original_code=code,
            original_hash=original_hash,
            applied_patch_ids=(),
            result_hash=original_hash,
            created_at=_utc_now_iso(),
        )
        if snapshot_store is not None and not dry_run:
            snapshot_store.save(snapshot)
        return ApplyResult(
            applied=False,
            rolled_back=False,
            rollback_reason=None,
            code=code,
            diff="",
            applied_patches=(),
            skipped_patches=tuple(skipped),
            conflicts=tuple(conflicts),
            snapshot=snapshot,
            dry_run=dry_run,
        )

    # 3. Apply patches bottom-up and validate result.
    candidate_code = _apply_patches_to_text(code, selected)
    validation_error = validate_code(candidate_code, normalized_lang)

    if validation_error is not None:
        # Automatic rollback: restore original code intact.
        snapshot = RollbackSnapshot(
            snapshot_id=snapshot_id,
            language=normalized_lang,
            original_code=code,
            original_hash=original_hash,
            applied_patch_ids=(),
            result_hash=original_hash,
            created_at=_utc_now_iso(),
        )
        if snapshot_store is not None and not dry_run:
            snapshot_store.save(snapshot)
        return ApplyResult(
            applied=False,
            rolled_back=True,
            rollback_reason=f"Post-apply validation failed; automatically rolled back: {validation_error}",
            code=code,
            diff="",
            applied_patches=(),
            skipped_patches=tuple(skipped),
            conflicts=tuple(conflicts),
            snapshot=snapshot,
            validation_error=validation_error,
            dry_run=dry_run,
        )

    result_hash = _sha256_text(candidate_code)
    diff = _build_unified_diff(code, candidate_code)
    ordered_applied = tuple(sorted(selected, key=lambda p: (p.start_line, p.end_line)))
    snapshot = RollbackSnapshot(
        snapshot_id=snapshot_id,
        language=normalized_lang,
        original_code=code,
        original_hash=original_hash,
        applied_patch_ids=tuple(p.patch_id for p in ordered_applied),
        result_hash=result_hash,
        created_at=_utc_now_iso(),
    )
    if snapshot_store is not None and not dry_run:
        snapshot_store.save(snapshot)

    return ApplyResult(
        applied=True,
        rolled_back=False,
        rollback_reason=None,
        code=candidate_code,
        diff=diff,
        applied_patches=ordered_applied,
        skipped_patches=tuple(skipped),
        conflicts=tuple(conflicts),
        snapshot=snapshot,
        dry_run=dry_run,
    )


def rollback_refactoring(
    snapshot_id: str,
    *,
    snapshot_store: SnapshotStore = default_snapshot_store,
) -> Optional[RollbackResult]:
    """Restore original source code captured in ``snapshot_id``."""
    snapshot = snapshot_store.get(snapshot_id)
    if snapshot is None:
        return None
    return RollbackResult(
        restored=True,
        snapshot_id=snapshot.snapshot_id,
        code=snapshot.original_code,
        restored_hash=snapshot.original_hash,
        language=snapshot.language,
    )
