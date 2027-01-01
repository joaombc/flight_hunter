"""SQLite: response cache, monthly usage and observed prices. All SQL lives here."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import date, datetime, timezone

from .models import Alert, SavedInput, SavedSearch

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, body TEXT NOT NULL, stored_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS usage (
  provider TEXT NOT NULL, month TEXT NOT NULL, requests INTEGER NOT NULL, PRIMARY KEY (provider, month));
CREATE TABLE IF NOT EXISTS price_history (
  origin TEXT NOT NULL, destination TEXT NOT NULL, departure_date TEXT NOT NULL, return_date TEXT,
  cabin TEXT NOT NULL, travellers INTEGER NOT NULL, price REAL NOT NULL, currency TEXT NOT NULL,
  source TEXT NOT NULL, observed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS saved_searches (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, saved_id INTEGER NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL,
  price REAL NOT NULL, created_at TEXT NOT NULL, notified INTEGER NOT NULL DEFAULT 0,
  emailed INTEGER NOT NULL DEFAULT 0, url TEXT);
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
            known = {column[1] for column in self._db.execute("PRAGMA table_info(alerts)")}
            for name, kind in {"emailed": "INTEGER NOT NULL DEFAULT 0", "url": "TEXT"}.items():
                if name not in known:
                    self._db.execute(f"ALTER TABLE alerts ADD COLUMN {name} {kind}")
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

    def past_lows(
        self, origin: str, destination: str, cabin: str, travellers: int, currency: str
    ) -> dict[tuple[date, date | None], float]:
        with self._lock:
            rows = self._db.execute(
                "SELECT departure_date, return_date, MIN(price) FROM price_history WHERE origin = ? "
                "AND destination = ? AND cabin = ? AND travellers = ? AND currency = ? "
                "GROUP BY departure_date, return_date",
                (origin, destination, cabin, travellers, currency),
            ).fetchall()
        return {(date.fromisoformat(d), date.fromisoformat(r) if r else None): low for d, r, low in rows}

    def daily_lows(
        self, origin: str, destination: str, cabin: str, travellers: int, currency: str, one_way: bool
    ) -> list[dict]:
        """The lowest fare seen on each day the route was searched."""
        with self._lock:
            rows = self._db.execute(
                "SELECT substr(observed_at, 1, 10) AS day, MIN(price) FROM price_history WHERE origin = ? "
                "AND destination = ? AND cabin = ? AND travellers = ? AND currency = ? AND (return_date IS NULL) = ? "
                "GROUP BY day ORDER BY day",
                (origin, destination, cabin, travellers, currency, one_way),
            ).fetchall()
        return [{"day": day, "price": price} for day, price in rows]

    # --- saved searches and alerts --------------------------------------------------------------------

    def saved_searches(self) -> list[SavedSearch]:
        with self._lock:
            rows = self._db.execute("SELECT id, body FROM saved_searches ORDER BY id DESC").fetchall()
        return [SavedSearch(**{**json.loads(body), "id": saved_id}) for saved_id, body in rows]

    def saved_search(self, saved_id: int) -> SavedSearch | None:
        return next((s for s in self.saved_searches() if s.id == saved_id), None)

    def add_saved(self, new: SavedInput) -> SavedSearch:
        with self._lock, self._db:
            row = self._db.execute("INSERT INTO saved_searches (body) VALUES (?)", (new.model_dump_json(),))
        return SavedSearch(id=row.lastrowid, **new.model_dump())

    def update_saved(self, saved: SavedSearch) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE saved_searches SET body = ? WHERE id = ?", (saved.model_dump_json(), saved.id))

    def delete_saved(self, saved_id: int) -> bool:
        with self._lock, self._db:
            self._db.execute("DELETE FROM alerts WHERE saved_id = ?", (saved_id,))
            return self._db.execute("DELETE FROM saved_searches WHERE id = ?", (saved_id,)).rowcount > 0

    def add_alert(self, saved_id: int, kind: str, message: str, price: float, url: str | None = None) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO alerts (saved_id, kind, message, price, created_at, url) VALUES (?, ?, ?, ?, ?, ?)",
                (saved_id, kind, message, price, datetime.now(timezone.utc).isoformat(), url),
            )

    def already_told(self, saved_id: int, like: str, price: float) -> bool:
        """Whether an alert with such a message was given before, at about this price or lower."""
        with self._lock:
            row = self._db.execute(
                "SELECT 1 FROM alerts WHERE saved_id = ? AND message LIKE ? AND price <= ?",
                (saved_id, like, price * 1.05),
            )
            return row.fetchone() is not None

    def alerts(self, only_new: bool = False) -> list[Alert]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, saved_id, kind, message, price, created_at, url FROM alerts WHERE notified = 0 OR ? "
                "ORDER BY id DESC LIMIT 50",
                (not only_new,),
            ).fetchall()
        return [Alert(**dict(zip(Alert.model_fields, row, strict=True))) for row in rows]

    def mark_notified(self, alert_id: int) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE alerts SET notified = 1 WHERE id = ?", (alert_id,))

    def alerts_to_email(self, since: datetime) -> list[Alert]:
        """Not sent yet. Older ones are left out, so turning email on does not send a pile of old news."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, saved_id, kind, message, price, created_at, url FROM alerts "
                "WHERE emailed = 0 AND created_at >= ? ORDER BY id",
                (since.isoformat(),),
            ).fetchall()
        return [Alert(**dict(zip(Alert.model_fields, row, strict=True))) for row in rows]

    def mark_emailed(self, alert_ids: list[int]) -> None:
        with self._lock, self._db:
            self._db.executemany("UPDATE alerts SET emailed = 1 WHERE id = ?", [(i,) for i in alert_ids])

    def close(self) -> None:
        self._db.close()
