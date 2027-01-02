# Git Version Control Integration

DevFabric integrates with Git in read-only mode to track analysis results across commits, branches, and tags with `git blame` attribution, per-commit deltas, and ref-to-ref comparisons.

## Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/vcs/refs` | List local branches and tags with commit SHAs and dates |
| `POST` | `/api/vcs/analyze-ref` | Analyze a repository-relative file at any commit, branch, or tag with optional `git blame` info |
| `POST` | `/api/vcs/history` | Track analysis findings across a file's Git commit history with per-commit deltas and trend |
| `POST` | `/api/vcs/compare` | Compare findings between two Git refs (`base_ref` vs `head_ref`), listing introduced and resolved items |

## Safety guarantees

- All `git` invocations run with `shell=False` and a 15-second timeout.
- Paths must be repository-relative with no `..`, empty, `.`, absolute, or null-byte segments.
- Git refs reject leading `-`, `..`, and unsafe characters to prevent option injection.
- Read-only operations only (`for-each-ref`, `show`, `blame --porcelain`, `log`).

## Example

```bash
# Track a file's analysis history
curl -X POST http://127.0.0.1:8000/api/vcs/history \
  -H "Content-Type: application/json" \
  -d '{"file_path": "backend/analyzer/rules.py", "ref": "HEAD", "max_commits": 10}'

# Compare findings between two refs
curl -X POST http://127.0.0.1:8000/api/vcs/compare \
  -H "Content-Type: application/json" \
  -d '{"file_path": "backend/analyzer/rules.py", "base_ref": "main", "head_ref": "HEAD"}'
```
