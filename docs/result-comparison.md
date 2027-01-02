# Analysis Result Comparison

`POST /api/ai/compare` compares two analysis runs—either as raw code snapshots (`baseline_code`, `target_code`) or pre-computed finding lists (`baseline_findings`, `target_findings`)—and returns:

- `status`: `improved` | `regressed` | `unchanged`
- `net_delta` and per-severity `severity_deltas` (`error`, `warning`, `info`)
- `added`, `resolved`, and `unchanged_count`
- A concise human-readable `summary`

## Example

```bash
curl -X POST http://127.0.0.1:8000/api/ai/compare \
  -H "Content-Type: application/json" \
  -d '{
    "baseline_findings": [{"rule_id": "r1", "severity": "error", "message": "Unsafe eval"}],
    "target_findings": []
  }'
```
