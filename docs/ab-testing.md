# Analysis Rule A/B Testing

DevFabric includes a local-first A/B testing framework to compare analysis rule sets (built-in subsets and/or custom JSON rules) and measure their real effectiveness using acceptance, dismissal, and fix outcomes.

## Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/ab-tests` | Create an experiment comparing variant `A` and variant `B` |
| `GET` | `/api/ab-tests` | List active experiments |
| `GET` | `/api/ab-tests/{experiment_id}` | View metrics, `winner`, `lift_pct`, `z_score`, `confidence`, and recommendation |
| `DELETE` | `/api/ab-tests/{experiment_id}` | Delete an experiment |
| `POST` | `/api/ab-tests/{experiment_id}/assign` | Deterministically assign a `subject_key` to `A` or `B` and analyze submitted code |
| `POST` | `/api/ab-tests/{experiment_id}/compare` | Run both variants side-by-side over a batch of samples and diff findings |
| `POST` | `/api/ab-tests/{experiment_id}/outcome` | Record `accepted`, `dismissed`, or `fixed` outcomes for a variant |

## Statistical evaluation

- Traffic assignment uses deterministic SHA-256 bucketing on `{experiment_id}:{subject_key}`, so the same user/file/PR always maps to the same variant.
- When both variants have outcome data, DevFabric computes a two-proportion z-score and approximate two-sided confidence via `math.erf`.
- A winner (`A` or `B`) is declared when `confidence >= 0.80`; otherwise `winner` is `inconclusive`.
