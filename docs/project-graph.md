# Multi-File Project Dependency Graph

Complements `POST /api/ai/analyze-project` by adding `POST /api/ai/project-graph` for:

- Resolving relative imports across Python, JavaScript, and TypeScript files.
- Detecting circular dependency cycles (`cycles`).
- Computing per-file `fan_in` / `fan_out` coupling metrics.
- Identifying `entrypoints` and coupling `hotspots`.
