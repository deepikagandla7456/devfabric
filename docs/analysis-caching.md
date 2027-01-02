# Analysis Result Caching with TTL

Exposes DevFabric's content-hash, TTL-aware `AnalysisCache` over HTTP for faster repeat analyses and cache observability.

## Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/ai/analyze-cached` | Analyze code using content-hash cache with optional `ttl_seconds` override and `force_refresh` (`X-Cache: HIT` / `MISS`) |
| `GET` | `/api/cache/stats` | Inspect `hits`, `misses`, `hit_rate`, `invalidations`, `evictions`, `expirations`, and `entries` |
| `DELETE` | `/api/cache/entries/{key}` | Invalidate a cache entry (cascading to dependents) |
| `POST` | `/api/cache/clear` | Clear all cached entries |
