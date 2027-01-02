"""HTTP API exposing DevFabric's TTL-aware ``AnalysisCache``."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException, Response
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.cache import AnalysisCache, compute_content_hash
from backend.analyzer.rules import default_registry

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]

DEFAULT_TTL_SECONDS = 300.0


class CachedAnalyzeRequest(BaseModel):
    code: str = Field(..., description="Source code to analyze")
    language: Language = Field("python", description="Source language")
    ttl_seconds: Optional[float] = Field(
        None,
        gt=0,
        le=86400,
        description="Optional per-entry TTL override in seconds (max 24h)",
    )
    force_refresh: bool = Field(False, description="Bypass cache and recompute fresh results")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


def _serialize_stats(cache: AnalysisCache) -> dict[str, Any]:
    stats = cache.stats()
    return {
        "hits": stats.hits,
        "misses": stats.misses,
        "hit_rate": stats.hit_rate,
        "invalidations": stats.invalidations,
        "evictions": stats.evictions,
        "expirations": stats.expirations,
        "entries": stats.entries,
        "max_entries": cache.max_entries,
        "default_ttl_seconds": cache.ttl_seconds,
    }


def create_cache_router(
    *,
    max_code_length: int,
    cache: Optional[AnalysisCache] = None,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build cache management and TTL-cached analysis endpoints."""
    router = APIRouter(dependencies=list(dependencies))
    backing = cache if cache is not None else AnalysisCache(max_entries=512, ttl_seconds=DEFAULT_TTL_SECONDS)

    @router.post("/api/ai/analyze-cached")
    def analyze_cached(request: CachedAnalyzeRequest, response: Response) -> dict[str, Any]:
        if not request.code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code exceeds maximum length of {max_code_length} characters.",
            )

        content_hash = compute_content_hash(f"{request.language}:{request.code}")
        key = f"analysis:{request.language}:{content_hash[:24]}"

        if request.force_refresh:
            backing.invalidate(key, cascade=False)
            cached = None
        else:
            cached = backing.get(key, content_hash=content_hash)

        if cached is not None:
            response.headers["X-Cache"] = "HIT"
            return {
                "cache_status": "hit",
                "cache_key": key,
                "ttl_seconds": request.ttl_seconds or backing.ttl_seconds,
                "language": request.language,
                "count": len(cached),
                "findings": cached,
            }

        findings = [
            {
                "rule_id": f.rule_id,
                "severity": f.severity,
                "message": f.message,
                "line": f.line,
                "suggestion": f.suggestion,
            }
            for f in default_registry.run(request.code, language=request.language)
        ]
        backing.set(
            key,
            findings,
            content_hash=content_hash,
            ttl_seconds=request.ttl_seconds,
        )
        response.headers["X-Cache"] = "MISS"
        return {
            "cache_status": "miss",
            "cache_key": key,
            "ttl_seconds": request.ttl_seconds or backing.ttl_seconds,
            "language": request.language,
            "count": len(findings),
            "findings": findings,
        }

    @router.get("/api/cache/stats")
    def get_cache_stats() -> dict[str, Any]:
        return _serialize_stats(backing)

    @router.delete("/api/cache/entries/{key}")
    def invalidate_entry(key: str) -> dict[str, Any]:
        removed = backing.invalidate(key, cascade=True)
        return {"invalidated": removed, "count": len(removed)}

    @router.post("/api/cache/clear")
    def clear_cache() -> dict[str, Any]:
        backing.clear()
        return {"cleared": True, **_serialize_stats(backing)}

    return router
