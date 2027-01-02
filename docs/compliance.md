# Compliance and policy checks

`POST /api/ai/compliance` checks source files against [OWASP Top 10:2025](https://owasp.org/Top10/2025/), PCI DSS v4.0.1 and your team's own policy. The report shows for every requirement what was found, in which line, and how to fix it.

The report covers only what the rules can see in the submitted files. It doesn't prove compliance with a standard and doesn't replace an assessment. Requirements that the rules can't check are listed as `not_checked`.

## Example

```bash
curl -X POST http://localhost:8000/api/ai/compliance -H "Content-Type: application/json" -d '{"files": [{"path": "src/users.py", "content": "def load(cursor, name):\n    cursor.execute(f\"SELECT id FROM users WHERE name = {name}\")\n"}]}'
```

The `status` is `failed`, and `findings` has:

```json
{
  "path": "src/users.py",
  "line": 2,
  "rule_id": "security.sql-injection",
  "severity": "error",
  "message": "The SQL for `execute()` is built from values.",
  "suggestion": "Pass the values as query parameters.",
  "requirements": ["OWASP Top 10:2025 A05:2025", "PCI DSS v4.0.1 6.2.4"],
  "accepted_reason": null
}
```

Add `"include_markdown": true` to also get the whole report as Markdown. Requests have the same limits as `/api/ai/analyze-project`.

## Policy

Without a `policy`, both standards are checked and findings of severity `error` fail the check. This policy has every setting:

```json
{
  "name": "Example Shop",
  "frameworks": ["owasp-top-10-2025", "pci-dss-4.0.1"],
  "fail_on": "error",
  "severities": { "security.weak-hash": "error" },
  "requirements": [
    { "id": "SHOP-1", "title": "Use the logger instead of print()", "rules": ["python.print-call"] }
  ],
  "exceptions": [
    { "rule": "security.hardcoded-secret", "path": "tests/*", "reason": "Passwords of the local test database" }
  ]
}
```

- `frameworks`: the standards to check. Use `[]` to check only your own requirements.
- `fail_on`: the lowest severity that fails the check: `info`, `warning` or `error`.
- `severities`: other severities for single rules.
- `requirements`: your own requirements, checked by any of the [rules](#rules) or the [built-in analyzer rules](analyzer-rules.md).
- `exceptions`: findings that you accept. They don't fail the check, but the report still lists them with the `reason`. In `path`, `*` stands for any text.

A rule runs only if a chosen standard or one of your requirements uses it.

## Result

| `status` of the report | Meaning |
| --- | --- |
| `failed` | At least one open finding has the severity of `fail_on` or a higher one |
| `incomplete` | Nothing failed, but at least one file couldn't be fully checked. `files` says why |
| `passed` | Nothing failed, and all files were fully checked |

| `status` of a requirement | Meaning |
| --- | --- |
| `failed` | It has open findings that fail the check |
| `warning` | It has only open findings below `fail_on` |
| `no_findings` | Its rules ran and found nothing. `note` says what they can't see |
| `not_checked` | No rule could check it |

## Rules

Python, JavaScript and TypeScript files are fully checked. In Java, C++ and Go, only card numbers are checked.

| Rule | Severity | Python | JS/TS | OWASP | PCI DSS |
| --- | --- | --- | --- | --- | --- |
| `security.sql-injection` | error | yes | yes | A05 | 6.2.4 |
| `security.command-injection` | error | yes | yes | A05 | 6.2.4 |
| `security.code-injection` | error | no | yes | A05 | 6.2.4 |
| `python.dangerous-eval-exec` | error | yes | no | A05 | 6.2.4 |
| `security.cross-site-scripting` | warning | yes | yes | A05 | 6.2.4 |
| `security.unsafe-deserialization` | warning | yes | no | A08 | 6.2.4 |
| `security.csrf-disabled` | warning | yes | no | A01 | 6.2.4 |
| `security.insecure-temp-file` | warning | yes | no | A01 | |
| `security.debug-mode` | warning | yes | no | A02 | |
| `security.weak-hash` | warning | yes | yes | A04 | 6.2.4 |
| `security.predictable-random` | warning | yes | yes | A04 | 6.2.4 |
| `security.unencrypted-http` | warning | yes | yes | A04 | 4.2.1 |
| `security.tls-check-disabled` | error | yes | yes | A07 | 4.2.1 |
| `security.hardcoded-secret` | error | yes | yes | A07 | 8.6.2 |
| `security.secret-in-log` | error | yes | yes | A09 | 8.3.2 |
| `security.card-data-in-log` | error | yes | yes | A09 | 3.3.1, 3.5.1 |
| `security.card-number` | error | yes | yes | A06 | 3.5.1 |
| `security.test-card-number` | info | yes | yes | | 6.5.6 |
| `python.bare-except` | warning | yes | no | A10 | |
| `python.silent-except` | warning | yes | no | A10 | |

The rules look at one file at a time and don't follow values from one function to another, so they can miss problems and can report code that is safe. Messages never repeat a secret or a card number.
