# Team & Workspace Management

Manage shared team workspaces with role-based membership (`owner`, `admin`, `member`, `viewer`) and shared analyzer settings.

## Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/workspaces` | Create a workspace |
| `GET` | `/api/workspaces` | List workspaces (optionally filter by `member_id`) |
| `GET` | `/api/workspaces/{workspace_id}` | Fetch workspace details, members, and settings |
| `DELETE` | `/api/workspaces/{workspace_id}` | Delete a workspace |
| `POST` | `/api/workspaces/{workspace_id}/members` | Add or update a member and role |
| `DELETE` | `/api/workspaces/{workspace_id}/members/{user_id}` | Remove a non-owner member |
| `PATCH` | `/api/workspaces/{workspace_id}/settings` | Update default language, disabled rules, fail-on level, and auto-cache |
