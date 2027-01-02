# Context-Aware Code Completion Suggestions

`POST /api/ai/complete` suggests complete, indentation-matched code blocks based on the code before and after the cursor plus optional cross-file project context.

- When an OpenAI-compatible provider is configured (`OPENAI_API_KEY`) and `use_provider` is `true`, DevFabric sends a structured fill-in-the-middle prompt via `backend.providers.get_model_provider()`.
- When no API key is configured—or if the provider fails or returns invalid JSON—DevFabric automatically falls back to a deterministic, project-aware local completion engine (`fallback_used: true`).

## Request fields

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `prefix` | `string` | *(required)* | Code before the cursor |
| `suffix` | `string` | `""` | Optional code after the cursor |
| `language` | `string` | `"python"` | `python`, `javascript`, `typescript`, `java`, `cpp`, or `go` |
| `file_path` | `string` | `""` | Optional project-relative file path |
| `context_files` | `array` | `[]` | Up to 10 `{path, content}` snippets for cross-file context |
| `max_suggestions` | `int` | `3` | Number of suggestions (`1`–`5`) |
| `use_provider` | `bool` | `true` | Allow configured LLM provider before local fallback |

## Example

```bash
curl -X POST http://127.0.0.1:8000/api/ai/complete \
  -H "Content-Type: application/json" \
  -d '{
    "prefix": "import pytest\n\ndef test_parse_token():\n",
    "language": "python",
    "max_suggestions": 2
  }'
```
