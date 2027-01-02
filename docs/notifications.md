# Analysis Result Notifications

DevFabric can send **webhook** and **email** alerts whenever code analysis (`/api/ai/debug`, `/api/ai/analyze-project`, or `/api/jobs/analyze` debug jobs) produces findings at or above a configurable severity threshold (default: `error`).

## Configuration

### Environment Variables

Set any of the following in `.env` or your environment:

| Variable | Default | Description |
| --- | --- | --- |
| `DEVFABRIC_NOTIFY_ENABLED` | `False` (auto-enabled if webhook or email is set) | Enable or disable notification dispatch |
| `DEVFABRIC_NOTIFY_MIN_SEVERITY` | `error` | Minimum severity to trigger alerts (`error`, `warning`, `info`) |
| `DEVFABRIC_NOTIFY_WEBHOOK_URL` | `""` | HTTP/HTTPS webhook endpoint URL |
| `DEVFABRIC_NOTIFY_WEBHOOK_SECRET` | `""` | Optional HMAC-SHA256 secret sent in `X-DevFabric-Signature` |
| `DEVFABRIC_NOTIFY_EMAIL_TO` | `""` | Comma-separated list of recipient email addresses |
| `DEVFABRIC_SMTP_HOST` | `""` | SMTP server hostname |
| `DEVFABRIC_SMTP_PORT` | `587` | SMTP server port |
| `DEVFABRIC_SMTP_USER` | `""` | SMTP username |
| `DEVFABRIC_SMTP_PASSWORD` | `""` | SMTP password |
| `DEVFABRIC_SMTP_FROM` | `DEVFABRIC_SMTP_USER` | Sender email address |
| `DEVFABRIC_SMTP_USE_TLS` | `True` | Use STARTTLS when connecting to SMTP |

### API Endpoints

All endpoints share the same API key authentication (`DEVFABRIC_API_KEYS`) and rate limiting as the analysis endpoints.

- `GET /api/notifications/config` — View current notification settings (secrets are redacted).
- `PUT /api/notifications/config` — Update notification settings at runtime.
- `POST /api/notifications/test` — Send a test notification to configured channels.
- `GET /api/notifications/history` — View recent notification delivery attempts.

## Webhook Payload

```json
{
  "event": "analysis.critical_findings",
  "timestamp": "2027-01-02T17:20:00+00:00",
  "source": "debug",
  "language": "python",
  "min_severity": "error",
  "total_findings": 3,
  "critical_count": 1,
  "findings": [
    {
      "severity": "error",
      "message": "Avoid eval() on untrusted input.",
      "line": 2,
      "suggestion": "Use ast.literal_eval() instead."
    }
  ]
}
```

When `secret` is configured, requests include `X-DevFabric-Signature: sha256=<hex-digest>`.
