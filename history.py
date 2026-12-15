"""Wake history (SQLite) and an in-memory log buffer for the dashboard."""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

LOG = logging.getLogger("wake-on-demand")

DB_NAME = "wake-history.db"
RETENTION_DAYS = 90
MAX_ROWS = 50_000
# Suppressed requests (background polling) arrive every few seconds while a
# server sleeps; repeats of the same rule within this window are counted on
# one row instead of creating new ones.
SUPPRESS_MERGE_SECONDS = 600

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    last_ts REAL NOT NULL,
    kind TEXT NOT NULL,          -- wake | suppressed | rejected | config
    status TEXT,                 -- wake: waking | ok | timeout
    server TEXT,
    service TEXT,
    host TEXT,
    path TEXT,
    user_agent TEXT,
    client TEXT,
    proxy TEXT,
    source TEXT,                 -- request | check | dashboard
    reason TEXT,
    wait_seconds REAL,
    count INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS events_ts ON events (ts);
CREATE INDEX IF NOT EXISTS events_kind_ts ON events (kind, ts);
"""

COLUMNS = ("id", "ts", "last_ts", "kind", "status", "server", "service", "host", "path",
           "user_agent", "client", "proxy", "source", "reason", "wait_seconds", "count")


def _clip(value: Any, limit: int = 500) -> str:
    return str(value or "")[:limit]


class EventStore:
    """Thread-safe event log. Falls back to memory when the data dir is not writable."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.persistent = path != ":memory:"
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.executescript(SCHEMA)
        if self.persistent:
            self._db.execute("PRAGMA journal_mode=WAL")
        self._suppress_rows: dict[tuple, tuple[int, float]] = {}
        self._writes = 0

    @classmethod
    def open(cls, data_dir: Path | None) -> "EventStore":
        if data_dir is not None:
            try:
                data_dir.mkdir(parents=True, exist_ok=True)
                store = cls(str(data_dir / DB_NAME))
                LOG.info("Wake history: %s", store.path)
                return store
            except (OSError, sqlite3.Error) as err:
                LOG.warning("Wake history not persisted (%s is not writable: %s) – keeping it in memory",
                            data_dir, err)
        return cls(":memory:")

    # -- writes ------------------------------------------------------------- #
    def _insert(self, **row: Any) -> int:
        now = time.time()
        row.setdefault("ts", now)
        row.setdefault("last_ts", row["ts"])
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        with self._lock:
            cur = self._db.execute(f"INSERT INTO events ({cols}) VALUES ({marks})", tuple(row.values()))
            self._writes += 1
            if self._writes % 500 == 0:
                self._prune()
            return int(cur.lastrowid)

    def _prune(self) -> None:
        cutoff = time.time() - RETENTION_DAYS * 86400
        self._db.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
        self._db.execute(
            "DELETE FROM events WHERE id <= (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (MAX_ROWS,),
        )

    def start_wake(self, svc: Any, *, host: str = "", path: str = "", user_agent: str = "",
                   client: str = "", proxy: str = "", source: str = "request") -> int:
        return self._insert(kind="wake", status="waking", server=svc.server, service=svc.key,
                            host=_clip(host), path=_clip(path, 1000), user_agent=_clip(user_agent),
                            client=_clip(client), proxy=_clip(proxy), source=source)

    def finish_wake(self, event_id: int | None, ok: bool, elapsed: float) -> None:
        if event_id is None:
            return
        with self._lock:
            self._db.execute(
                "UPDATE events SET status = ?, wait_seconds = ?, last_ts = ? WHERE id = ?",
                ("ok" if ok else "timeout", round(elapsed, 1), time.time(), event_id),
            )

    def record_suppressed(self, svc: Any, host: str, path: str, user_agent: str, reason: str) -> None:
        key = (svc.key, reason)
        now = time.time()
        with self._lock:
            prev = self._suppress_rows.get(key)
            if prev and now - prev[1] < SUPPRESS_MERGE_SECONDS:
                self._db.execute(
                    "UPDATE events SET count = count + 1, last_ts = ?, path = ?, user_agent = ? WHERE id = ?",
                    (now, _clip(path, 1000), _clip(user_agent), prev[0]),
                )
                self._suppress_rows[key] = (prev[0], now)
                return
        row_id = self._insert(kind="suppressed", server=svc.server, service=svc.key, host=_clip(host),
                              path=_clip(path, 1000), user_agent=_clip(user_agent), reason=reason)
        with self._lock:
            self._suppress_rows[key] = (row_id, now)

    def record_rejected(self, host: str, proxy: str) -> None:
        self._insert(kind="rejected", host=_clip(host or "<none>"), proxy=_clip(proxy))

    def record_config(self, detail: str) -> None:
        self._insert(kind="config", source="dashboard", reason=_clip(detail))

    # -- reads -------------------------------------------------------------- #
    def recent(self, *, kind: str | None = None, service: str | None = None,
               limit: int = 100, before_id: int | None = None) -> list[dict]:
        where, args = [], []
        if kind:
            where.append("kind = ?")
            args.append(kind)
        if service:
            where.append("service = ?")
            args.append(service)
        if before_id:
            where.append("id < ?")
            args.append(before_id)
        sql = f"SELECT {', '.join(COLUMNS)} FROM events"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(max(1, min(limit, 500)))
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(zip(COLUMNS, r)) for r in rows]

    def last_wake(self, server: str) -> dict | None:
        with self._lock:
            row = self._db.execute(
                f"SELECT {', '.join(COLUMNS)} FROM events WHERE kind = 'wake' AND server = ? "
                "ORDER BY id DESC LIMIT 1", (server,)).fetchone()
        return dict(zip(COLUMNS, row)) if row else None

    def stats(self) -> dict:
        now = time.time()
        day, week = now - 86400, now - 7 * 86400
        with self._lock:
            q = self._db.execute
            per_server = {
                r[0]: {"wakes_24h": r[1], "wakes_7d": r[2], "avg_boot_7d": r[3], "timeouts_7d": r[4]}
                for r in q(
                    "SELECT server, SUM(ts >= ?), COUNT(*), "
                    "ROUND(AVG(CASE WHEN status = 'ok' THEN wait_seconds END), 1), "
                    "SUM(status = 'timeout') FROM events WHERE kind = 'wake' AND ts >= ? GROUP BY server",
                    (day, week)).fetchall()
            }
            suppressed_24h = q(
                "SELECT COALESCE(SUM(count), 0) FROM events WHERE kind = 'suppressed' AND last_ts >= ?",
                (day,)).fetchone()[0]
            rejected_24h = q("SELECT COUNT(*) FROM events WHERE kind = 'rejected' AND ts >= ?",
                             (day,)).fetchone()[0]
            top_triggers = [
                {"service": r[0], "path": r[1], "user_agent": r[2], "count": r[3]}
                for r in q(
                    "SELECT service, path, user_agent, COUNT(*) c FROM events "
                    "WHERE kind = 'wake' AND source = 'request' AND ts >= ? "
                    "GROUP BY service, path, user_agent ORDER BY c DESC LIMIT 10", (week,)).fetchall()
            ]
        return {"servers": per_server, "suppressed_24h": suppressed_24h,
                "rejected_24h": rejected_24h, "top_triggers_7d": top_triggers}


    def metric_counts(self) -> dict:
        with self._lock:
            q = self._db.execute
            wakes = {(r[0] or "", r[1] or ""): r[2] for r in q(
                "SELECT server, status, COUNT(*) FROM events WHERE kind = 'wake' GROUP BY server, status").fetchall()}
            suppressed = q("SELECT COALESCE(SUM(count), 0) FROM events WHERE kind = 'suppressed'").fetchone()[0]
            rejected = q("SELECT COUNT(*) FROM events WHERE kind = 'rejected'").fetchone()[0]
        return {"wakes": wakes, "suppressed": suppressed, "rejected": rejected}


class LogBuffer(logging.Handler):
    """Keeps the latest log lines in memory so the dashboard can show them live."""

    def __init__(self, capacity: int = 2000) -> None:
        super().__init__()
        self._lines: deque[dict] = deque(maxlen=capacity)
        self._seq = 0
        self._lock2 = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
            if record.exc_info:
                msg += " – " + repr(record.exc_info[1])
        except Exception:  # pragma: no cover - never break logging
            msg = str(record.msg)
        with self._lock2:
            self._seq += 1
            self._lines.append({"seq": self._seq, "ts": record.created,
                                "level": record.levelname, "msg": msg})

    def since(self, seq: int = 0, limit: int = 500) -> list[dict]:
        with self._lock2:
            lines = [ln for ln in self._lines if ln["seq"] > seq]
        return lines[-limit:]
