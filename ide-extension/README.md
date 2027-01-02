# DevFabric Real-Time IDE Extension

Provides instant diagnostics and streaming analysis feedback as you type in VS Code using DevFabric's persistent WebSocket endpoint (`/api/ws/ide-analyze`).

## Features

- **Low-latency WebSocket streaming**: Reuses a single persistent connection with local-first AST/static analysis (`<100ms` typical latency).
- **Debounced edits**: Configurable `devfabric.debounceMs` (default `50ms`) prevents redundant requests while typing.
- **Stale-response suppression**: Tracks monotonic document versions and cancels/drops outdated results so older responses never overwrite newer edits.

## Settings

- `devfabric.serverUrl`: WebSocket URL (default `ws://127.0.0.1:8000/api/ws/ide-analyze`)
- `devfabric.debounceMs`: Debounce delay in milliseconds (default `50`)
- `devfabric.operation`: `debug`, `explain`, or `both` (default `debug`)

## Running Tests

```bash
cd ide-extension
npm test
```
