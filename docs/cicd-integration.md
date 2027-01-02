# CI/CD Pipeline Integrations

DevFabric includes a standalone CLI runner (`python -m backend.ci_runner`) and reusable templates for **GitHub Actions**, **GitLab CI**, and **Jenkins**.

## CLI runner

```bash
python -m backend.ci_runner \
  --paths app.py backend \
  --fail-on error \
  --format sarif \
  --output devfabric-results.sarif
```

| Flag | Default | Description |
| --- | --- | --- |
| `--paths` | `.` | One or more files or directories to scan |
| `--fail-on` | `error` | Exit `1` when findings meet/exceed `error`, `warning`, `info`, or `none` to never fail |
| `--format` | `text` | Output format: `text`, `json`, `sarif` (2.1.0), `github`, or `markdown` |
| `--output` | *(stdout)* | Optional path to write the rendered report |
| `--exclude-rules` | `""` | Comma-separated rule IDs to ignore |

## Templates

- **GitHub Actions composite action:** `.github/actions/devfabric-analyze/action.yml`
- **GitHub Actions workflow:** `.github/workflows/devfabric-analysis.yml` (emits PR annotations and uploads SARIF 2.1.0 to Code Scanning)
- **GitLab CI:** `integrations/ci/gitlab-ci.yml`
- **Jenkins:** `integrations/ci/Jenkinsfile`

## GitHub Actions usage

```yaml
- uses: ./.github/actions/devfabric-analyze
  with:
    paths: "app.py backend"
    fail-on: "warning"
    format: "github"
```
