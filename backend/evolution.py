"""Track how the static-analysis results of a file change over time.

Only counts and a content hash are stored, never the submitted source code.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

from backend.analyzer import Finding

SEVERITY_WEIGHTS = {"error": 5, "warning": 3, "info": 1}
MAX_SNAPSHOTS_PER_FILE = 100


class EvolutionStore:
    """SQLite-backed history of analysis snapshots, bounded per file."""

    def __init__(self, db_path: Optional[str | Path] = None) -> None:
        configured = db_path or os.getenv("DEVFABRIC_EVOLUTION_DB", "").strip()
        self.db_path = Path(configured or Path(tempfile.gettempdir()) / "devfabric_evolution.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS snapshots ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, "
                "path TEXT NOT NULL, payload TEXT NOT NULL)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_snapshots_file ON snapshots (project_id, path)")

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path), timeout=5.0)

    def record(self, project_id: str, path: str, code: str, findings: Sequence[Finding]) -> dict[str, Any]:
        """Save a snapshot. Unchanged code returns the latest snapshot instead."""
        line_count = len(code.splitlines())
        debt_score = sum(SEVERITY_WEIGHTS[item.severity] for item in findings)
        snapshot = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "content_hash": hashlib.sha256(code.encode("utf-8", "surrogatepass")).hexdigest(),
            "line_count": line_count,
            "finding_count": len(findings),
            "debt_score": debt_score,
            "debt_per_100_lines": round(debt_score * 100 / max(line_count, 1), 2),
            "rule_counts": dict(Counter(item.rule_id for item in findings)),
        }
        key = (project_id, path)
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT payload FROM snapshots WHERE project_id = ? AND path = ? ORDER BY id DESC LIMIT 1",
                key,
            ).fetchone()
            if row:
                latest = json.loads(row[0])
                if latest["content_hash"] == snapshot["content_hash"]:
                    return latest
            conn.execute(
                "INSERT INTO snapshots (project_id, path, payload) VALUES (?, ?, ?)",
                (*key, json.dumps(snapshot)),
            )
            conn.execute(
                "DELETE FROM snapshots WHERE project_id = ? AND path = ? AND id NOT IN ("
                "SELECT id FROM snapshots WHERE project_id = ? AND path = ? ORDER BY id DESC LIMIT ?)",
                (*key, *key, MAX_SNAPSHOTS_PER_FILE),
            )
        return snapshot

    def history(self, project_id: str, path: str) -> list[dict[str, Any]]:
        """Return the snapshots of one file, oldest first."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT payload FROM snapshots WHERE project_id = ? AND path = ? ORDER BY id",
                (project_id, path),
            ).fetchall()
        return [json.loads(row[0]) for row in rows]


def summarize(history: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Compare the oldest and newest snapshot of a non-empty history.

    The trend uses debt density, so adding clean code to a file isn't a regression.
    """
    first, last = history[0], history[-1]
    change = round(last["debt_per_100_lines"] - first["debt_per_100_lines"], 2)
    if len(history) < 2:
        trend = "insufficient_data"
    elif change > 0:
        trend = "worsening"
    elif change < 0:
        trend = "improving"
    else:
        trend = "stable"
    before, after = Counter(first["rule_counts"]), Counter(last["rule_counts"])
    return {
        "trend": trend,
        "debt_score_change": last["debt_score"] - first["debt_score"],
        "debt_density_change": change,
        "introduced": dict(after - before),
        "resolved": dict(before - after),
    }
