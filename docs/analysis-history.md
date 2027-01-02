# Analysis History with Search & Filter

Record, search, filter, and paginate DevFabric analysis runs via `/api/history`.

## Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/history` | Record an analysis run |
| `GET` | `/api/history` | Search (`q`) and filter by `language`, `operation`, `tag`, `min_findings`, `has_errors`, `since`, `until`, `offset`, `limit` |
| `GET` | `/api/history/{entry_id}` | Fetch a single history record |
| `DELETE` | `/api/history/{entry_id}` | Delete a single history record |
| `DELETE` | `/api/history` | Clear all history records |
