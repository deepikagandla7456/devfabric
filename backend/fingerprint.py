"""Code fingerprinting and near-duplicate detection utilities.

Computes a normalized SHA-256 fingerprint for exact/reformatted duplicate
detection and token-shingle Jaccard similarity for near-duplicate detection.
"""

from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from typing import Optional
from uuid import uuid4

DEFAULT_MAX_ENTRIES = 500
DEFAULT_SIMILARITY_THRESHOLD = 0.8
_SHINGLE_SIZE = 3

_HASH_COMMENT_RE = re.compile(r"#[^\n]*")
_SLASH_COMMENT_RE = re.compile(r"//[^\n]*")
_BLOCK_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+|==|!=|<=|>=|&&|\|\||[^\s]")


def normalize_code(code: str, language: str = "python") -> str:
    """Strip comments and normalize whitespace for stable fingerprinting."""
    lang = language.strip().lower()
    cleaned = code
    if lang == "python":
        cleaned = _HASH_COMMENT_RE.sub("", cleaned)
    else:
        cleaned = _BLOCK_COMMENT_RE.sub("", cleaned)
        cleaned = _SLASH_COMMENT_RE.sub("", cleaned)
    lines = [" ".join(line.split()) for line in cleaned.splitlines()]
    return "\n".join(line for line in lines if line)


def compute_fingerprint(code: str, language: str = "python") -> str:
    """Return a SHA-256 hex digest computed from normalized code and language."""
    lang = language.strip().lower()
    normalized = normalize_code(code, lang)
    digest_input = f"{lang}:{normalized}".encode("utf-8")
    return hashlib.sha256(digest_input).hexdigest()


def extract_shingles(code: str, language: str = "python", size: int = _SHINGLE_SIZE) -> frozenset[str]:
    """Return token shingles from normalized code for similarity comparison."""
    normalized = normalize_code(code, language)
    tokens = _TOKEN_RE.findall(normalized)
    if not tokens:
        return frozenset()
    if len(tokens) < size:
        return frozenset({" ".join(tokens)})
    return frozenset(" ".join(tokens[idx : idx + size]) for idx in range(len(tokens) - size + 1))


def compute_similarity(shingles_a: frozenset[str], shingles_b: frozenset[str]) -> float:
    """Return Jaccard similarity in ``[0.0, 1.0]`` between two shingle sets."""
    if not shingles_a and not shingles_b:
        return 1.0
    if not shingles_a or not shingles_b:
        return 0.0
    union = len(shingles_a | shingles_b)
    return len(shingles_a & shingles_b) / union if union else 0.0


@dataclass(frozen=True)
class FingerprintEntry:
    """Stored metadata for a previously submitted snippet (no raw source stored)."""

    submission_id: str
    fingerprint: str
    language: str
    label: str
    shingles: frozenset[str]
    occurrences: int = 1


@dataclass(frozen=True)
class FingerprintResult:
    """Result returned when checking and registering a code snippet."""

    submission_id: str
    fingerprint: str
    language: str
    is_duplicate: bool
    is_near_duplicate: bool
    similarity: float
    matched_id: Optional[str]
    matched_label: str
    occurrences: int


class FingerprintRegistry:
    """Thread-safe bounded in-memory registry for duplicate detection."""

    def __init__(self, max_entries: int = DEFAULT_MAX_ENTRIES) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1.")
        self._max_entries = max_entries
        self._entries: OrderedDict[str, FingerprintEntry] = OrderedDict()
        self._lock = Lock()

    def check_and_register(
        self,
        code: str,
        language: str = "python",
        *,
        label: str = "",
        similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> FingerprintResult:
        """Check ``code`` against prior entries and record its fingerprint."""
        if not 0.0 < similarity_threshold <= 1.0:
            raise ValueError("similarity_threshold must be in (0.0, 1.0].")

        lang = language.strip().lower()
        fingerprint = compute_fingerprint(code, lang)
        shingles = extract_shingles(code, lang)

        with self._lock:
            existing = self._entries.get(fingerprint)
            if existing is not None:
                updated = FingerprintEntry(
                    submission_id=existing.submission_id,
                    fingerprint=existing.fingerprint,
                    language=existing.language,
                    label=existing.label or label,
                    shingles=existing.shingles,
                    occurrences=existing.occurrences + 1,
                )
                self._entries[fingerprint] = updated
                self._entries.move_to_end(fingerprint)
                return FingerprintResult(
                    submission_id=updated.submission_id,
                    fingerprint=fingerprint,
                    language=lang,
                    is_duplicate=True,
                    is_near_duplicate=True,
                    similarity=1.0,
                    matched_id=existing.submission_id,
                    matched_label=existing.label,
                    occurrences=updated.occurrences,
                )

            best_entry: Optional[FingerprintEntry] = None
            best_score = 0.0
            for entry in self._entries.values():
                if entry.language != lang:
                    continue
                score = compute_similarity(shingles, entry.shingles)
                if score > best_score:
                    best_score = score
                    best_entry = entry

            is_near = best_entry is not None and best_score >= similarity_threshold
            submission_id = uuid4().hex[:12]
            new_entry = FingerprintEntry(
                submission_id=submission_id,
                fingerprint=fingerprint,
                language=lang,
                label=label,
                shingles=shingles,
                occurrences=1,
            )
            self._entries[fingerprint] = new_entry
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

            return FingerprintResult(
                submission_id=submission_id,
                fingerprint=fingerprint,
                language=lang,
                is_duplicate=False,
                is_near_duplicate=is_near,
                similarity=round(best_score, 4),
                matched_id=best_entry.submission_id if is_near and best_entry else None,
                matched_label=best_entry.label if is_near and best_entry else "",
                occurrences=1,
            )

    def list_entries(self) -> list[dict[str, object]]:
        """Return metadata for tracked fingerprints without exposing raw source."""
        with self._lock:
            return [
                {
                    "submission_id": entry.submission_id,
                    "fingerprint": entry.fingerprint,
                    "language": entry.language,
                    "label": entry.label,
                    "occurrences": entry.occurrences,
                }
                for entry in self._entries.values()
            ]

    def clear(self) -> int:
        """Clear all stored fingerprints and return the number removed."""
        with self._lock:
            removed = len(self._entries)
            self._entries.clear()
            return removed
