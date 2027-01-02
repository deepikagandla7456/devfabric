# Code Quality Scoring

`POST /api/ai/quality-score` computes a deterministic 0–100 score and letter grade (`A`–`F`) across five weighted dimensions:

| Dimension | Weight | Inputs |
| --- | --- | --- |
| `reliability` | 30% | Error and warning findings |
| `security` | 25% | Security-related findings |
| `maintainability` | 20% | Branching density and inline markers (`TODO`/`FIXME`/`HACK`/`BUG`/`SECURITY`) |
| `documentation` | 15% | Docstring / JSDoc symbol coverage |
| `style` | 10% | Lines >120 chars and info-level findings |

## Example

```bash
curl -X POST http://127.0.0.1:8000/api/ai/quality-score \
  -H "Content-Type: application/json" \
  -d '{"code":"def add(a: int, b: int) -> int:\n    \"\"\"Add two ints.\"\"\"\n    return a + b\n","language":"python"}'
```
