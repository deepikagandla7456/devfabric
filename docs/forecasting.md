# Analysis Result Forecasting

`POST /api/ai/forecast` predicts future analysis findings and proactive recommendations by combining:

1. **Current code state** — built-in static analyzer findings (`RuleRegistry`), branching density, inline markers (`TODO`/`FIXME`/`HACK`/`BUG`/`SECURITY`), and a 0–100 `risk_score`.
2. **Historical patterns** — ordinary least-squares (OLS) linear trend fitted across supplied `history` snapshots (plus the current snapshot), reporting `direction` (`improving` | `stable` | `degrading`), `slope_per_period`, `r_squared`, and `confidence`.
3. **Team velocity** — optional delivery metrics (`commits_per_period`, `avg_files_changed_per_commit`, `fix_rate_per_period`, `review_coverage`, `contributors`) producing a `velocity_factor` multiplier and offsetting fix relief.

It runs completely locally with zero external API keys required.

## Request example

```bash
curl -X POST http://127.0.0.1:8000/api/ai/forecast \
  -H "Content-Type: application/json" \
  -d '{
    "code": "def run(x):\n    # FIXME: sanitize input\n    return eval(x)\n",
    "language": "python",
    "history": [
      {"period": "W1", "findings_total": 2, "errors": 0, "warnings": 2},
      {"period": "W2", "findings_total": 4, "errors": 1, "warnings": 3, "rule_counts": {"python.dangerous-eval-exec": 2}},
      {"period": "W3", "findings_total": 6, "errors": 1, "warnings": 5, "rule_counts": {"python.dangerous-eval-exec": 2}}
    ],
    "velocity": {
      "commits_per_period": 18,
      "avg_files_changed_per_commit": 3.5,
      "fix_rate_per_period": 0.5,
      "review_coverage": 0.45,
      "contributors": 4
    },
    "horizon_periods": 4
  }'
```

## Response highlights

- `projections`: `T+1` … `T+N` with `predicted_findings`, `predicted_errors`, `predicted_warnings`, `lower_bound`, `upper_bound`, and `risk_level` (`low` | `moderate` | `high` | `critical`).
- `predicted_issues`: likelihood-ranked risks (`backlog-growth`, `recurring-hotspot`, `review-gap-regression`, `latent-marker-debt`, `complexity-defect-risk`) with evidence and recommendations.
- `recommendations`: deduplicated proactive actions prioritized by likelihood.

## Limits

- `code`: non-empty, up to `DEVFABRIC_MAX_CODE_LENGTH` characters.
- `history`: up to `100` snapshots per request.
- `horizon_periods`: `1`–`24`.
