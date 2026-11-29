"""Append-only audit log: what GENESIS did on its own, when, and how it ended."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from genesis_core.state import StateStore


class AuditLog:
    def __init__(self, state: StateStore | None = None, database_path: str | Path | None = None) -> None:
        self.database_path = Path(database_path) if database_path else (state or StateStore()).database_path
        with sqlite3.connect(self.database_path, timeout=10) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, actor TEXT NOT NULL,
                    action TEXT NOT NULL, target TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT ''
                )
            """)

    def record(self, actor: str, action: str, target: str = "", status: str = "ok", detail: str = "") -> None:
        with sqlite3.connect(self.database_path, timeout=10) as db:
            db.execute(
                "INSERT INTO audit_log (created_at, actor, action, target, status, detail) VALUES (?,?,?,?,?,?)",
                (datetime.now(timezone.utc).isoformat(), actor[:40], action[:80], target[:300], status[:20], detail[:1000]),
            )

    def list(self, limit: int = 100, actor: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM audit_log" + (" WHERE actor = ?" if actor else "") + " ORDER BY id DESC LIMIT ?"
        args: list[Any] = ([actor] if actor else []) + [max(1, min(limit, 500))]
        with sqlite3.connect(self.database_path, timeout=10) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(query, args)]

    def count_today(self, action: str, status: str | None = None) -> int:
        start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        query = "SELECT COUNT(*) FROM audit_log WHERE action = ? AND created_at >= ?" + (" AND status = ?" if status else "")
        args = [action, start] + ([status] if status else [])
        with sqlite3.connect(self.database_path, timeout=10) as db:
            return int(db.execute(query, args).fetchone()[0])
