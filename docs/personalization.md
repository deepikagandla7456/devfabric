# Analysis Result Personalization

DevFabric can learn from per-user feedback and inferred coding-style patterns to rank, filter, suppress, and adapt analyzer suggestions locally without requiring an external LLM provider.

## Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/ai/personalization/feedback` | Record feedback (`accept`, `dismiss`, `helpful`, `not_helpful`, `suppress`, `restore`) for a rule |
| `PUT` | `/api/ai/personalization/preferences` | Update explicit preferences (`preferred_verbosity`, `min_severity`, `quote_style`, `prefer_type_hints`, `prefer_docstrings`, `max_suggestions`, `muted_rules`, `boosted_rules`) |
| `GET` | `/api/ai/personalization/profile/{user_id}` | Inspect learned rule weights, preferences, and detected coding style |
| `DELETE` | `/api/ai/personalization/profile/{user_id}` | Reset/delete a user's profile |
| `POST` | `/api/ai/personalization/analyze` | Run built-in analysis rules and return personalized, ranked findings |

## How personalization works

1. **Feedback weighting** — Each rule tracks `accepted`, `dismissed`, `helpful`, and `not_helpful` counts:
   - Positive actions (`accept`, `helpful`) boost the rule's relevance multiplier (up to `1.6x`).
   - Negative actions (`dismiss`, `not_helpful`) demote the multiplier (down to `0.2x`).
   - `suppress` immediately hides a rule; `restore` clears suppression and negative counters.
   - **Auto-suppression:** After `3` negative actions with `0` positive actions, a rule is automatically suppressed.
2. **Coding style detection** — When `learn_style` is `true` (default), DevFabric infers quote style (`single`/`double`), indentation (`spaces`/`tabs` and width), Python type-hint/docstring ratios, JS/TS semicolon ratio, and average line length.
3. **Preference adaptation** — Applies `min_severity`, `muted_rules`, `boosted_rules`, `max_suggestions`, and `preferred_verbosity`:
   - `concise`: keeps only the first sentence of each suggestion.
   - `balanced`: returns the original suggestion.
   - `detailed`: appends observed coding-style context when available.

## Quick example

```bash
# Record feedback
curl -X POST http://127.0.0.1:8000/api/ai/personalization/feedback \
  -H "Content-Type: application/json" \
  -d '{"user_id":"alice","rule_id":"python.print-call","action":"suppress"}'

# Analyze with personalization
curl -X POST http://127.0.0.1:8000/api/ai/personalization/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "alice",
    "code": "def f(x):\n    print(x)\n    return eval(x)\n",
    "language": "python",
    "include_suppressed": true
  }'
```
