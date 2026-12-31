"""SQLite: response cache, monthly usage and observed prices. All SQL lives here."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, body TEXT NOT NULL, stored_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS usage (
  provider TEXT NOT NULL, month TEXT NOT NULL, requests INTEGER NOT NULL, PRIMARY KEY (provider, month));
CREATE TABLE IF NOT EXISTS price_history (
  origin TEXT NOT NULL, destination TEXT NOT NULL, departure_date TEXT NOT NULL, return_date TEXT,
  cabin TEXT NOT NULL, travellers INTEGER NOT NULL, price REAL NOT NULL, currency TEXT NOT NULL,
  source TEXT NOT NULL, observed_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS price_history_route ON price_history (origin, destination, departure_date);
"""


def _month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


class Storage:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.executescript(SCHEMA)
            self._db.execute("DELETE FROM cache WHERE stored_at < ?", (time.time() - 86400,))

    def cache_get(self, key: str, max_age: float) -> tuple[dict, float] | None:
        with self._lock:
            row = self._db.execute("SELECT body, stored_at FROM cache WHERE key = ?", (key,)).fetchone()
        if not row or time.time() - row[1] > max_age:
            return None
        return json.loads(row[0]), row[1]

    def cache_put(self, key: str, body: dict) -> None:
        with self._lock, self._db:
            self._db.execute("REPLACE INTO cache VALUES (?, ?, ?)", (key, json.dumps(body), time.time()))

    def usage(self, provider: str) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT requests FROM usage WHERE provider = ? AND month = ?", (provider, _month())
            ).fetchone()
        return row[0] if row else 0

    def add_usage(self, provider: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO usage VALUES (?, ?, 1) "
                "ON CONFLICT (provider, month) DO UPDATE SET requests = requests + 1",
                (provider, _month()),
            )

    def record_prices(self, rows: list[tuple]) -> None:
        with self._lock, self._db:
            self._db.executemany("INSERT INTO price_history VALUES (?,?,?,?,?,?,?,?,?,?)", rows)

    def close(self) -> None:
        self._db.close()
