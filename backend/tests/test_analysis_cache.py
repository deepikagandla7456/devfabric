"""Tests for content-hash analysis caching and dependency-aware invalidation."""

import pytest

from backend.analyzer import AnalysisCache, compute_content_hash


def test_cache_hit_miss_and_content_hash_invalidation():
    cache = AnalysisCache()
    source_v1 = "def add(a, b):\n    return a + b\n"
    source_v2 = "def add(a, b):\n    return a - b\n"

    calls = 0

    def analyze():
        nonlocal calls
        calls += 1
        return {"findings": [], "version": calls}

    first, hit1 = cache.get_or_compute("math.py", analyze, content=source_v1)
    second, hit2 = cache.get_or_compute("math.py", analyze, content=source_v1)
    third, hit3 = cache.get_or_compute("math.py", analyze, content=source_v2)

    assert hit1 is False
    assert hit2 is True
    assert hit3 is False
    assert first == second
    assert third["version"] == 2
    assert calls == 2

    stats = cache.stats()
    assert stats.hits == 1
    assert stats.misses == 2
    assert stats.hit_rate == pytest.approx(1 / 3, abs=0.001)


def test_transitive_dependency_invalidation_when_leaf_changes():
    cache = AnalysisCache()
    cache.set("c.py", "res-c", content="c = 1\n")
    cache.set("b.py", "res-b", content="import c\n", dependencies=["c.py"])
    cache.set("a.py", "res-a", content="import b\n", dependencies=["b.py"])
    cache.set("unrelated.py", "res-u", content="u = 1\n")

    assert cache.dependents_of("c.py", transitive=False) == {"b.py"}
    assert cache.dependents_of("c.py", transitive=True) == {"a.py", "b.py"}

    invalidated = cache.update_content("c.py", "c = 2\n")
    assert set(invalidated) == {"a.py", "b.py", "c.py"}
    assert "a.py" not in cache
    assert "b.py" not in cache
    assert "c.py" not in cache
    assert cache.get("unrelated.py") == "res-u"

    # Unchanged content does not trigger invalidation.
    assert cache.update_content("c.py", "c = 2\n") == []


def test_cyclic_dependencies_invalidate_without_infinite_loop():
    cache = AnalysisCache()
    cache.set("x.py", "res-x", content="import y\n", dependencies=["y.py"])
    cache.set("y.py", "res-y", content="import x\n", dependencies=["x.py"])

    invalidated = cache.invalidate("x.py")
    assert set(invalidated) == {"x.py", "y.py"}
    assert len(cache) == 0


def test_external_dependency_hash_drift_invalidates_entry():
    cache = AnalysisCache()
    dep_v1 = compute_content_hash("helper v1")
    dep_v2 = compute_content_hash("helper v2")

    cache.set(
        "app.py",
        "ok",
        content="from helper import run\n",
        dependencies=["helper.py"],
        dependency_hashes={"helper.py": dep_v1},
    )

    assert cache.get("app.py", dependency_hashes={"helper.py": dep_v1}) == "ok"
    assert cache.get("app.py", dependency_hashes={"helper.py": dep_v2}) is None
    assert "app.py" not in cache


def test_lru_eviction_and_ttl_expiration():
    now = 100.0

    def fake_clock() -> float:
        return now

    cache = AnalysisCache(max_entries=2, ttl_seconds=10.0, clock=fake_clock)
    cache.set("first.py", 1, content="1")
    cache.set("second.py", 2, content="2")
    # Promote first.py as most recently used.
    assert cache.get("first.py") == 1
    cache.set("third.py", 3, content="3")

    assert "second.py" not in cache
    assert "first.py" in cache
    assert "third.py" in cache
    assert cache.stats().evictions == 1

    now = 111.0
    assert cache.get("first.py") is None
    assert "third.py" not in cache
    assert cache.stats().expirations == 2


def test_cached_none_value_is_treated_as_hit():
    cache = AnalysisCache()
    calls = 0

    def compute():
        nonlocal calls
        calls += 1
        return None

    val1, hit1 = cache.get_or_compute("empty.py", compute, content="")
    val2, hit2 = cache.get_or_compute("empty.py", compute, content="")
    assert val1 is None and hit1 is False
    assert val2 is None and hit2 is True
    assert calls == 1


def test_updating_dependencies_detaches_old_edges():
    cache = AnalysisCache()
    cache.set("old_dep.py", "old", content="v1")
    cache.set("new_dep.py", "new", content="v1")
    cache.set("main.py", "m1", content="main", dependencies=["old_dep.py"])
    cache.set("main.py", "m2", content="main", dependencies=["new_dep.py"])

    cache.update_content("old_dep.py", "v2")
    assert cache.get("main.py") == "m2"

    cache.update_content("new_dep.py", "v2")
    assert "main.py" not in cache


def test_validation_and_clear():
    with pytest.raises(ValueError, match="max_entries"):
        AnalysisCache(max_entries=0)
    with pytest.raises(ValueError, match="ttl_seconds"):
        AnalysisCache(ttl_seconds=-5.0)

    cache = AnalysisCache()
    cache.set("a.py", 1, content="1")
    cache.clear()
    assert len(cache) == 0
    assert cache.dependents_of("a.py") == set()
