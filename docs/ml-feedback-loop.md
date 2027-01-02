# Machine Learning Feedback Loop

DevFabric includes a pure-Python, L2-regularized **online logistic regression feedback loop** that continuously improves analysis suggestion ranking from user accept/reject feedback—with zero external ML dependencies.

## Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/ml/feedback` | Record `accepted` or `rejected` feedback for a finding; updates weights online and auto-retrains at interval |
| `POST` | `/api/ml/retrain` | Trigger an explicit retraining pass over the rolling feedback buffer |
| `POST` | `/api/ml/score` | Analyze code (or score supplied findings) with predicted acceptance probabilities and priority tiers |
| `GET` | `/api/ml/metrics` | Inspect `model_version`, accuracy, precision, recall, Brier score, training history, and top learned weights |
| `POST` | `/api/ml/reset` | Reset model weights and feedback buffer to cold-start priors |

## How it works

1. Each finding is converted into sparse features: severity, language, rule ID, rule prefix, presence of line/suggestion, and keyword hints.
2. Predictions start from sensible severity priors (`error > warning > info`).
3. Every feedback event runs an immediate SGD update and appends to a bounded buffer (`max_examples=2000`).
4. Every `retrain_interval` events (default `10`), the loop runs a full retraining pass, increments `model_version`, and logs `accuracy` and `brier_score`.
5. Findings are ranked by predicted acceptance probability and tagged `prioritize` (`>= 0.72`), `show` (`>= 0.40`), or `low_priority` (`< 0.40`).
