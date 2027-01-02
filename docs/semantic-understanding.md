# Semantic Code Understanding

`POST /api/ai/semantic` analyzes source code beyond syntax to extract **intent**, **domains**, **entities**, **business rules**, **side effects**, **purity**, and **architectural/domain patterns**. It runs locally with zero external API keys required.

## What is extracted

- **Domains** (`domains`): weighted tags across `authentication`, `payments`, `persistence`, `http-api`, `messaging`, `caching`, `filesystem`, `analytics`, `validation`, and `scheduling`.
- **Intents** (`primary_intent`, `symbols[].intent`): `create`, `read`, `update`, `delete`, `validate`, `authenticate`, `transform`, `calculate`, `dispatch`, `orchestrate`, `test`, or `unknown`.
- **Business rules** (`business_rules`): `guard`, `threshold`, `state-transition`, `calculation`, `authorization`, and `retry-policy`.
- **Side effects** (`side_effects`): `database`, `network`, `filesystem`, `logging`, `env-config`, `subprocess`, `messaging`, and `caching`.
- **Patterns** (`patterns`): Repository/DAO, Guard & Business Rule Gate, Retry/Backoff Policy, Lifecycle State Transitions, Explicit Authorization Enforcement, and Event/Notification Dispatch.
- **Purity ratio** (`purity_ratio`): fraction of functions/methods with no detected side effects.

## Example

```bash
curl -X POST http://127.0.0.1:8000/api/ai/semantic \
  -H "Content-Type: application/json" \
  -d '{
    "code": "def approve_invoice(invoice, user):\n    if user.role != \"admin\":\n        raise PermissionError(\"denied\")\n    if invoice.amount > 1000:\n        invoice.status = \"pending_review\"\n        return invoice\n    invoice.status = \"approved\"\n    return invoice\n",
    "language": "python",
    "context": "billing approval workflow"
  }'
```
