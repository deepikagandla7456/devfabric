# Real-Time Collaborative Code Review

DevFabric provides REST and WebSocket endpoints for multi-reviewer collaborative code review with live annotations, threaded replies, resolution tracking, cursor presence, and optional seeding from the local static analyzer.

## REST endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/reviews` | Create a collaborative review session (optionally seeding findings with `auto_analyze: true`) |
| `GET` | `/api/reviews` | List active review sessions |
| `GET` | `/api/reviews/{session_id}` | Fetch full session state (code, participants, annotations, replies) |
| `DELETE` | `/api/reviews/{session_id}` | Delete a review session |
| `POST` | `/api/reviews/{session_id}/join` | Join a session as a reviewer |
| `POST` | `/api/reviews/{session_id}/annotations` | Add a line-anchored or file-level annotation (broadcasts live to WebSocket reviewers) |
| `POST` | `/api/reviews/{session_id}/annotations/{annotation_id}/replies` | Reply to an annotation thread (broadcasts live) |
| `PATCH` | `/api/reviews/{session_id}/annotations/{annotation_id}` | Resolve or reopen an annotation (broadcasts live) |
| `PATCH` | `/api/reviews/{session_id}/status` | Update review status (`open`, `approved`, `changes_requested`, `closed`) |

## WebSocket endpoint

Connect to:

```text
ws://127.0.0.1:8000/api/reviews/ws/{session_id}?reviewer_id=<id>&display_name=<name>
```

On connect, the server sends a `session_snapshot` event with the full session state, then broadcasts `participant_joined` to all reviewers in the session.

### Client message types

| `type` | Fields | Broadcast event |
| --- | --- | --- |
| `annotation` | `body`, optional `line`, `kind` (`comment` \| `suggestion` \| `issue` \| `question` \| `praise`) | `annotation_added` |
| `reply` | `annotation_id`, `body` | `reply_added` |
| `resolve` | `annotation_id` | `annotation_resolved` |
| `reopen` | `annotation_id` | `annotation_reopened` |
| `cursor` | `line` (1-indexed or `null`) | `cursor_moved` |
| `status` | `status` (`open` \| `approved` \| `changes_requested` \| `closed`) | `status_changed` |

When a reviewer disconnects, `participant_left` is broadcast to the remaining reviewers.
