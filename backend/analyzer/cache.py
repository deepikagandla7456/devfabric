"""Content-hash analysis result cache with dependency-aware invalidation."""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass
import hashlib
import threading
import time
from typing import Any, Callable, Iterable, Mapping, Optional


def compute_content_hash(content: str | bytes) -> str:
    """Return a deterministic SHA-256 hex digest for source content."""
    data = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class CacheStats:
    """Point-in-time metrics describing cache efficiency and invalidations."""

    hits: int
    misses: int
    invalidations: int
    evictions: int
    expirations: int
    entries: int

    @property
    def hit_rate(self) -> float:
        """Fraction of lookups served from cache (0.0 when no lookups occurred)."""
        total = self.hits + self.misses
        return round(self.hits / total, 4) if total else 0.0


@dataclass(frozen=True)
class CacheEntry:
    """Stored analysis result with content and dependency fingerprints."""

    key: str
    value: Any
    content_hash: Optional[str]
    dependencies: frozenset[str]
    dependency_hashes: dict[str, str]
    created_at: float
    expires_at: Optional[float]


class AnalysisCache:
    """Thread-safe LRU cache that invalidates entries when dependencies change.

    Each cached entry may record:
    - a ``content_hash`` (computed from raw source via :func:`compute_content_hash`)
    - a set of ``dependencies`` (keys of imported/referenced modules)
    - optional ``dependency_hashes`` for external or uncached dependencies

    When a key is invalidated or its content hash changes, all transitive
    dependents are invalidated automatically (cycle-safe).
    """

    def __init__(
        self,
        *,
        max_entries: int = 512,
        ttl_seconds: Optional[float] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries must be greater than zero.")
        if ttl_seconds is not None and ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be greater than zero when provided.")

        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()

        self._entries: OrderedDict[str, CacheEntry] = OrderedDict()
        self._content_hashes: dict[str, str] = {}
        self._deps: dict[str, set[str]] = {}
        self._reverse_deps: dict[str, set[str]] = {}

        self._hits = 0
        self._misses = 0
        self._invalidations = 0
        self._evictions = 0
        self._expirations = 0

    def _is_expired(self, entry: CacheEntry, now: float) -> bool:
        return entry.expires_at is not None and now >= entry.expires_at

    def _detach_dependencies(self, key: str) -> None:
        old_deps = self._deps.pop(key, None)
        if not old_deps:
            return
        for dep in old_deps:
            rev = self._reverse_deps.get(dep)
            if rev is not None:
                rev.discard(key)
                if not rev:
                    del self._reverse_deps[dep]

    def _attach_dependencies(self, key: str, dependencies: Iterable[str]) -> frozenset[str]:
        self._detach_dependencies(key)
        dep_set = {dep for dep in dependencies if dep and dep != key}
        if dep_set:
            self._deps[key] = dep_set
            for dep in dep_set:
                self._reverse_deps.setdefault(dep, set()).add(key)
        return frozenset(dep_set)

    def _collect_dependents(self, key: str, *, transitive: bool) -> set[str]:
        if not transitive:
            return set(self._reverse_deps.get(key, ()))
        visited: set[str] = set()
        queue: deque[str] = deque(self._reverse_deps.get(key, ()))
        while queue:
            current = queue.popleft()
            if current == key or current in visited:
                continue
            visited.add(current)
            for nxt in self._reverse_deps.get(current, ()):
                if nxt != key and nxt not in visited:
                    queue.append(nxt)
        return visited

    def _remove_entry(self, key: str) -> bool:
        removed = self._entries.pop(key, None) is not None
        self._detach_dependencies(key)
        return removed

    def _is_stale(
        self,
        entry: CacheEntry,
        *,
        content_hash: Optional[str],
        dependency_hashes: Optional[Mapping[str, str]],
    ) -> bool:
        if content_hash is not None and entry.content_hash != content_hash:
            return True
        if dependency_hashes is not None:
            for dep, recorded_hash in entry.dependency_hashes.items():
                if dep in dependency_hashes and dependency_hashes[dep] != recorded_hash:
                    return True
        for dep, recorded_hash in entry.dependency_hashes.items():
            current = self._content_hashes.get(dep)
            if current is not None and current != recorded_hash:
                return True
        return False

    def get(
        self,
        key: str,
        *,
        content: Optional[str | bytes] = None,
        content_hash: Optional[str] = None,
        dependency_hashes: Optional[Mapping[str, str]] = None,
    ) -> Optional[Any]:
        """Look up a cached value, auto-invalidating on expiry or hash drift."""
        effective_hash = (
            compute_content_hash(content) if content is not None else content_hash
        )
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
                return None

            now = self._clock()
            if self._is_expired(entry, now):
                self._remove_entry(key)
                self._expirations += 1
                self._misses += 1
                return None

            if self._is_stale(
                entry,
                content_hash=effective_hash,
                dependency_hashes=dependency_hashes,
            ):
                if effective_hash is not None:
                    self._content_hashes[key] = effective_hash
                self.invalidate(key, cascade=True)
                self._misses += 1
                return None

            self._entries.move_to_end(key)
            self._hits += 1
            return entry.value

    def set(
        self,
        key: str,
        value: Any,
        *,
        content: Optional[str | bytes] = None,
        content_hash: Optional[str] = None,
        dependencies: Iterable[str] = (),
        dependency_hashes: Optional[Mapping[str, str]] = None,
    ) -> CacheEntry:
        """Store a value with optional content fingerprint and dependency edges."""
        effective_hash = (
            compute_content_hash(content) if content is not None else content_hash
        )
        with self._lock:
            now = self._clock()
            expires_at = (
                now + self.ttl_seconds if self.ttl_seconds is not None else None
            )
            previous_hash = self._content_hashes.get(key)
            if effective_hash is not None:
                if previous_hash is not None and previous_hash != effective_hash:
                    self.invalidate(key, cascade=True)
                self._content_hashes[key] = effective_hash

            dep_set = self._attach_dependencies(key, dependencies)
            recorded_dep_hashes: dict[str, str] = {}
            for dep in dep_set:
                if dependency_hashes is not None and dep in dependency_hashes:
                    recorded_dep_hashes[dep] = dependency_hashes[dep]
                elif dep in self._content_hashes:
                    recorded_dep_hashes[dep] = self._content_hashes[dep]
            if dependency_hashes is not None:
                for dep, dep_hash in dependency_hashes.items():
                    recorded_dep_hashes.setdefault(dep, dep_hash)

            entry = CacheEntry(
                key=key,
                value=value,
                content_hash=effective_hash,
                dependencies=dep_set,
                dependency_hashes=recorded_dep_hashes,
                created_at=now,
                expires_at=expires_at,
            )

            self._entries[key] = entry
            self._entries.move_to_end(key)

            while len(self._entries) > self.max_entries:
                evicted_key, _ = self._entries.popitem(last=False)
                self._detach_dependencies(evicted_key)
                self._evictions += 1

            return entry

    def get_or_compute(
        self,
        key: str,
        compute: Callable[[], Any],
        *,
        content: Optional[str | bytes] = None,
        content_hash: Optional[str] = None,
        dependencies: Iterable[str] = (),
        dependency_hashes: Optional[Mapping[str, str]] = None,
    ) -> tuple[Any, bool]:
        """Return ``(value, cache_hit)``, computing and caching on miss."""
        effective_hash = (
            compute_content_hash(content) if content is not None else content_hash
        )
        with self._lock:
            cached = self.get(
                key,
                content_hash=effective_hash,
                dependency_hashes=dependency_hashes,
            )
            if cached is not None:
                return cached, True
            if key in self._entries:
                entry = self._entries[key]
                if entry.value is None:
                    return None, True

        value = compute()
        self.set(
            key,
            value,
            content_hash=effective_hash,
            dependencies=dependencies,
            dependency_hashes=dependency_hashes,
        )
        return value, False

    def update_content(self, key: str, content: str | bytes) -> list[str]:
        """Update the recorded content hash for ``key`` and cascade if changed."""
        new_hash = compute_content_hash(content)
        with self._lock:
            previous_hash = self._content_hashes.get(key)
            self._content_hashes[key] = new_hash
            if previous_hash == new_hash:
                return []
            return self.invalidate(key, cascade=True)

    def invalidate(self, key: str, *, cascade: bool = True) -> list[str]:
        """Invalidate ``key`` and optionally all transitive dependents."""
        with self._lock:
            targets = [key]
            if cascade:
                targets.extend(sorted(self._collect_dependents(key, transitive=True)))

            invalidated: list[str] = []
            for target in targets:
                if self._remove_entry(target):
                    invalidated.append(target)
                    self._invalidations += 1
            return invalidated

    def dependents_of(self, key: str, *, transitive: bool = True) -> set[str]:
        """Return direct or transitive dependent keys registered against ``key``."""
        with self._lock:
            return self._collect_dependents(key, transitive=transitive)

    def clear(self) -> None:
        """Remove all cached entries, hashes, and dependency edges."""
        with self._lock:
            self._entries.clear()
            self._content_hashes.clear()
            self._deps.clear()
            self._reverse_deps.clear()

    def stats(self) -> CacheStats:
        """Return a snapshot of cache counters and entry count."""
        with self._lock:
            return CacheStats(
                hits=self._hits,
                misses=self._misses,
                invalidations=self._invalidations,
                evictions=self._evictions,
                expirations=self._expirations,
                entries=len(self._entries),
            )

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False
            if self._is_expired(entry, self._clock()):
                self._remove_entry(key)
                self._expirations += 1
                return False
            return True
