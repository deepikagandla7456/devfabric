# Multi-Modal Code Analysis

`POST /api/ai/analyze-multimodal` analyzes **source code**, **inline/block comments**, **documentation** (in-code docstrings/JSDoc plus optional external docs), and **commit history** together to produce unified, evidence-linked insights. It runs completely locally with no external API key required.

## Modalities analyzed

| Modality | Source | What is extracted |
| --- | --- | --- |
| `code` | `code` | Functions, classes, methods, imports, line counts, syntax errors, and built-in static analyzer findings |
| `comments` | `code` | Line and block comments (via Python `tokenize` and `backend.js_parser`), comment ratio, and markers (`TODO`, `FIXME`, `BUG`, `HACK`, `XXX`, `DEPRECATED`, `SECURITY`, `WARNING`, `NOTE`) |
| `documentation` | Docstrings/JSDoc + `documentation` | Headings, documented vs. undocumented public symbols, backticked identifier references, unmatched references, and coverage ratio |
| `commit_history` | `commit_messages` | Conventional Commits parsing (with heuristic fallback), breaking changes, fix/security/doc counts, issue references (`#123`), mentioned symbols, and themes |

## Request

```json
{
  "code": "def verify_token(token):\n    # SECURITY: FIXME handle expired tokens\n    return eval(token)\n",
  "language": "python",
  "documentation": "# Auth API\nUses `verify_token` and `legacy_logout`.\n",
  "commit_messages": [
    {
      "sha": "a1b2c3d",
      "author": "alice",
      "message": "fix(auth): patch verify_token crash on empty input (#42)"
    },
    "fix(auth): security regression in verify_token parsing"
  ],
  "include_rule_findings": true
}
```

`commit_messages` accepts plain strings, structured objects (`message`, optional `sha`, `author`, `date`), or a mix of both.

## Cross-modal insights

The analyzer correlates signals across modalities and sorts insights by severity (`error`, `warning`, `info`):

- **Documentation drift** (`code`, `documentation`): external docs reference identifiers missing from the submitted code.
- **Undocumented changed symbols** (`code`, `documentation`, `commit_history`): commit messages reference public symbols that lack docstrings or doc coverage.
- **Comment–finding overlap** (`code`, `comments`): action comments (`TODO`, `FIXME`, `BUG`, `HACK`, `SECURITY`, etc.) appear within 5 lines of static analyzer findings.
- **Workaround / deprecation alignment** (`comments`, `commit_history`): both comments and commits mention deprecation or temporary workarounds.
- **Commit–doc gap** (`code`, `documentation`, `commit_history`): feature or breaking commits appear with no docs commits and low documentation coverage.
- **Recurring fix hotspots** (`code`, `commit_history`): multiple fix commits target the same symbol.
- **Security correlation** (`code`, `comments`, `commit_history`): security indicators appear together across two or more modalities.

## Scoring

Each report returns 0–100 scores for `code_health`, `comment_health`, `documentation_coverage`, `history_stability`, and a weighted `overall_score` computed over the modalities present in the request. `alignment_status` is one of `aligned`, `needs_attention`, or `at_risk`.

## Limits

- `code`: non-empty, up to `DEVFABRIC_MAX_CODE_LENGTH` characters (default `50000`).
- `documentation`: up to `50000` characters.
- `commit_messages`: up to `100` entries per request.

## Example

```bash
curl -X POST http://127.0.0.1:8000/api/ai/analyze-multimodal \
  -H "Content-Type: application/json" \
  -d '{
    "code": "def add(a: int, b: int) -> int:\n    \"\"\"Return the sum of two integers.\"\"\"\n    return a + b\n",
    "language": "python",
    "documentation": "# Math\nProvides `add`.\n",
    "commit_messages": ["feat: add helper function `add`", "docs: document add"]
  }'
```
