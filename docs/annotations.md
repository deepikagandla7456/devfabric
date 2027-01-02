# Analysis Result Annotations

Attach notes, tags, status (`open`, `acknowledged`, `resolved`, `wont_fix`), severity overrides, and threaded replies to DevFabric analysis results and findings.

## Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/annotations` | Create an annotation on an `analysis_id` / finding |
| `GET` | `/api/annotations` | List annotations (filter by `analysis_id`, `status`, `tag`, `rule_id`) |
| `GET` | `/api/annotations/{annotation_id}` | Fetch a single annotation and its replies |
| `PATCH` | `/api/annotations/{annotation_id}` | Update note, status, severity override, or tags |
| `POST` | `/api/annotations/{annotation_id}/replies` | Add a threaded reply |
| `DELETE` | `/api/annotations/{annotation_id}` | Delete an annotation |
