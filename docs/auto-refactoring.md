# Automatic Refactoring with One-Click Apply & Rollback

DevFabric supports safe, deterministic local refactoring with conflict resolution, unified diff previews, automatic rollback on validation failure, and explicit snapshot rollback.

## Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/ai/refactor/propose` | Inspect code and return line-anchored `RefactoringPatch` proposals and detected conflicts |
| `POST` | `/api/ai/refactor/apply` | Apply selected or safe patches with conflict resolution, post-apply validation, and automatic rollback |
| `POST` | `/api/ai/refactor/rollback` | Restore original source code using a `snapshot_id` returned by `apply` |
| `GET` | `/api/ai/refactor/snapshots/{snapshot_id}` | Inspect metadata for a stored rollback snapshot |

## Built-in safe refactorings

- **Python**
  - `python.bare-except` (`safe`, `high` confidence): `except:` → `except Exception:`
  - `python.none-is-comparison` (`safe`, `high` confidence): `== None` / `!= None` → `is None` / `is not None`
  - `python.bool-literal-comparison` (`review`, `medium` confidence): `x == True` / `x == False` → `x` / `not x`
  - `python.mutable-default-arg` (`review`, `medium` confidence): `def f(items=[]):` → `def f(items=None):`
  - `python.trailing-whitespace` (`safe`, `high` confidence): trims trailing spaces/tabs
- **JavaScript / TypeScript** (token-aware via `backend.js_parser`, ignoring strings and comments)
  - `*.var-to-let` (`safe`, `high` confidence): `var` → `let`
  - `*.strict-equality` (`safe`, `high` confidence): `==` / `!=` → `===` / `!==` (leaves idiomatic `== null` / `!= null` untouched)
  - `*.trailing-whitespace` (`safe`, `high` confidence): trims trailing spaces/tabs

## Conflict resolution strategies

When two or more patches overlap on the same line range, `conflict_strategy` controls how they are resolved:

- `highest_confidence` (default): keeps the patch with highest confidence (`high` > `medium` > `low`), then `safe` > `review`.
- `first_wins`: keeps the earliest patch in request order.
- `last_wins`: keeps the latest patch in request order.
- `skip_conflicts`: skips every patch participating in the overlap.
- `fail_on_conflict`: aborts without modifying code, sets `rolled_back: true`, and records `manual_required`.

## Automatic & manual rollback

Before applying patches, DevFabric:

1. Verifies each patch's `original_text` matches the current lines (skipping stale or out-of-bounds patches).
2. Captures a `RollbackSnapshot` (original code, SHA-256 hashes, applied patch IDs, timestamp) in a bounded thread-safe store.
3. Validates the refactored output (`ast.parse` for Python, bracket-balance check via `analyze_structure` for JS/TS).
4. **Automatically rolls back** to the original code if validation fails (`applied: false`, `rolled_back: true`, `validation_error` populated).

To undo a previously applied refactoring, call `POST /api/ai/refactor/rollback` with `{ "snapshot_id": "..." }`.

## Quick example

```bash
curl -X POST http://127.0.0.1:8000/api/ai/refactor/apply \
  -H "Content-Type: application/json" \
  -d '{
    "code": "if x == None:\n    pass\n",
    "language": "python",
    "conflict_strategy": "highest_confidence"
  }'
```
