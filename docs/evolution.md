# Code evolution tracking

Record a file's analysis results over time and see whether its technical debt is growing.
Only counts and a content hash are stored, not the source code.

| Endpoint | Purpose |
| --- | --- |
| `POST /api/evolution/snapshots` | Body: `project_id`, `path`, `code`, `language` (`python`, `javascript`, `typescript`) |
| `GET /api/evolution?project_id=...&path=...` | Snapshot history and trend |

**Debt score:** error = 5, warning = 3, info = 1. The trend compares the score per 100 lines
of the oldest and newest stored snapshot.

**Storage:** SQLite, at `DEVFABRIC_EVOLUTION_DB` (default: the system temp folder).
Each file keeps its latest 100 snapshots. Temp storage isn't durable on serverless hosts.

**Limitations:** history is shared by everyone who can call the API, and detection depends
on the local analyzer rules available for each language.
