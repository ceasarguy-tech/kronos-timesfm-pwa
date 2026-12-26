"""SQLite-backed forecast cache keyed by symbol, trading date, horizon, and AI mode."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


class ForecastCache:
    """Thread-safe SQLite cache to avoid redundant model inference on the same trading day."""

    def __init__(self, db_path: Path, ttl_seconds: int = 21600, max_entries: int = 500) -> None:
        self.db_path = db_path
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._lock = threading.Lock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path), timeout=5.0)

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS forecast_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    def get(self, key: str) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT payload, created_at FROM forecast_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
            if not row:
                return None
            payload_str, created_at = row
            if now - float(created_at) > self.ttl_seconds:
                conn.execute("DELETE FROM forecast_cache WHERE cache_key = ?", (key,))
                conn.commit()
                return None
            try:
                return json.loads(payload_str)
            except json.JSONDecodeError:
                return None

    def set(self, key: str, payload: dict[str, Any]) -> None:
        now = time.time()
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO forecast_cache (cache_key, payload, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload = excluded.payload,
                    created_at = excluded.created_at
                """,
                (key, serialized, now),
            )
            # Prune expired and excess entries
            conn.execute(
                "DELETE FROM forecast_cache WHERE created_at < ?",
                (now - self.ttl_seconds,),
            )
            conn.execute(
                """
                DELETE FROM forecast_cache
                WHERE cache_key IN (
                    SELECT cache_key FROM forecast_cache
                    ORDER BY created_at DESC
                    LIMIT -1 OFFSET ?
                )
                """,
                (self.max_entries,),
            )
            conn.commit()

    def count(self) -> int:
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM forecast_cache WHERE created_at >= ?",
                (now - self.ttl_seconds,),
            ).fetchone()
            return int(row[0]) if row else 0
