"""Wake history (SQLite) and an in-memory log buffer for the dashboard."""

from __future__ import annotations

import datetime
import logging
import os
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LOG = logging.getLogger("wake-on-demand")

DB_NAME = "wake-history.db"
RETENTION_DAYS = 90
MAX_ROWS = 50_000
PRUNE_EVERY_SECONDS = 3600
# Suppressed requests (background polling) arrive every few seconds while a
# server sleeps; repeats of the same rule within this window are counted on
# one row instead of creating new ones.
SUPPRESS_MERGE_SECONDS = 600

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    last_ts REAL NOT NULL,
    kind TEXT NOT NULL,          -- wake | suppressed | rejected | config | sleep | power | warning | job
    status TEXT,                 -- wake: waking | ok | timeout · sleep: ok | error · power: up | down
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
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- Daily summaries: kept when the raw events above are pruned (statistics over years).
CREATE TABLE IF NOT EXISTS daily (
    day TEXT NOT NULL, server TEXT NOT NULL,
    wakes_ok INTEGER DEFAULT 0, wakes_timeout INTEGER DEFAULT 0,
    boot_sum REAL DEFAULT 0, boot_n INTEGER DEFAULT 0,
    awake_h REAL DEFAULT 0, sleeps INTEGER DEFAULT 0, suppressed INTEGER DEFAULT 0,
    PRIMARY KEY (day, server)
);
-- Energy from a Home Assistant power sensor, integrated every 30 s.
CREATE TABLE IF NOT EXISTS energy (
    day TEXT NOT NULL, server TEXT NOT NULL,
    wh REAL DEFAULT 0, wh_awake REAL DEFAULT 0, awake_s REAL DEFAULT 0, s REAL DEFAULT 0,
    cost REAL DEFAULT 0, priced_wh REAL DEFAULT 0,   -- with a dynamic price: cost of the priced part
    PRIMARY KEY (day, server)
);
CREATE TABLE IF NOT EXISTS config_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, source TEXT, text TEXT NOT NULL
);
-- Notes on a day ("BIOS update", "new disk"), shown in the charts. Never pruned.
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, server TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL, author TEXT, ts REAL NOT NULL
);
-- Passkeys (WebAuthn) for the password login.
CREATE TABLE IF NOT EXISTS passkeys (
    id TEXT PRIMARY KEY, public_key BLOB NOT NULL, sign_count INTEGER NOT NULL DEFAULT 0,
    name TEXT, created REAL NOT NULL, last_used REAL
);
"""
CONFIG_VERSIONS_KEPT = 50

COLUMNS = ("id", "ts", "last_ts", "kind", "status", "server", "service", "host", "path",
           "user_agent", "client", "proxy", "source", "reason", "wait_seconds", "count",
           "wh", "cost", "requests", "awake_s", "verdict")
# Added in 1.6 (wake ledger): energy, cost, real requests and awake time of the session a wake started,
# and the verdict "used" / "false" (nobody used the server afterwards) / "" (planned wake, not judged).
LEDGER_COLUMNS = (("wh", "REAL"), ("cost", "REAL"), ("requests", "INTEGER"), ("awake_s", "REAL"),
                  ("verdict", "TEXT"))


def _clip(value: Any, limit: int = 500) -> str:
    return str(value or "")[:limit]


@dataclass(frozen=True)
class HistoryConfig:
    retention_days: float = RETENTION_DAYS   # 0 = keep forever
    max_size_mb: float = 0                   # 0 = no size limit
    max_rows: int = MAX_ROWS


def parse_history(raw: Any) -> HistoryConfig:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ValueError("history must be a mapping (retention_days, max_size_mb)")
    try:
        days = float(raw.get("retention_days", RETENTION_DAYS) or 0)
        size = float(raw.get("max_size_mb", 0) or 0)
        rows = int(raw.get("max_rows", MAX_ROWS) or MAX_ROWS)
    except (TypeError, ValueError):
        raise ValueError("history.retention_days, max_size_mb and max_rows must be numbers") from None
    if days < 0 or size < 0 or rows < 100:
        raise ValueError("history: retention_days and max_size_mb must be ≥ 0, max_rows ≥ 100")
    if size and size < 1:
        raise ValueError("history.max_size_mb must be at least 1 (or 0 for no limit)")
    return HistoryConfig(days, size, rows)


class EventStore:
    """Thread-safe event log. Falls back to memory when the data dir is not writable."""

    def __init__(self, path: str, retention: HistoryConfig | None = None) -> None:
        self.path = path
        self.persistent = path != ":memory:"
        self.retention = retention or HistoryConfig()
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.executescript(SCHEMA)
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(energy)")}
        for col in ("cost", "priced_wh"):
            if col not in cols:   # databases from a 1.3 pre-release
                self._db.execute(f"ALTER TABLE energy ADD COLUMN {col} REAL DEFAULT 0")
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(events)")}
        for col, kind in LEDGER_COLUMNS:
            if col not in cols:   # databases from before 1.6
                self._db.execute(f"ALTER TABLE events ADD COLUMN {col} {kind}")
        self.fixed_price = 0.0    # price per kWh for energy without a dynamic price (set from the config)
        if self.persistent:
            self._db.execute("PRAGMA journal_mode=WAL")
            # Lets the size limit actually give space back to the file system.
            if self._db.execute("PRAGMA auto_vacuum").fetchone()[0] != 2:
                self._db.execute("PRAGMA auto_vacuum = INCREMENTAL")
                self._db.execute("VACUUM")
        self._suppress_rows: dict[tuple, tuple[int, float]] = {}
        self._writes = 0
        self._last_prune = 0.0

    @classmethod
    def open(cls, data_dir: Path | None, retention: HistoryConfig | None = None) -> "EventStore":
        if data_dir is not None:
            try:
                data_dir.mkdir(parents=True, exist_ok=True)
                store = cls(str(data_dir / DB_NAME), retention)
                LOG.info("Wake history: %s", store.path)
                return store
            except (OSError, sqlite3.Error) as err:
                LOG.warning("Wake history not persisted (%s is not writable: %s) – keeping it in memory",
                            data_dir, err)
        return cls(":memory:", retention)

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
            if self._writes % 500 == 0 or now - self._last_prune > PRUNE_EVERY_SECONDS:
                self._prune()
            return int(cur.lastrowid)

    def set_retention(self, retention: HistoryConfig) -> None:
        if retention != self.retention:
            self.rollup()       # keep the daily numbers of what is about to be pruned
        with self._lock:
            changed = retention != self.retention
            self.retention = retention
            if changed:
                self._prune()

    def prune(self) -> dict:
        self.rollup()
        with self._lock:
            return self._prune()

    def _size_bytes(self) -> int:
        page_size = self._db.execute("PRAGMA page_size").fetchone()[0]
        pages = self._db.execute("PRAGMA page_count").fetchone()[0]
        free = self._db.execute("PRAGMA freelist_count").fetchone()[0]
        return (pages - free) * page_size

    def _prune(self) -> dict:
        """Apply age, row and size limits. Caller holds the lock."""
        self._last_prune = time.time()
        r = self.retention
        removed = 0
        if r.retention_days:
            cutoff = time.time() - r.retention_days * 86400
            removed += self._db.execute("DELETE FROM events WHERE ts < ?", (cutoff,)).rowcount
        removed += self._db.execute(
            "DELETE FROM events WHERE id <= (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (r.max_rows,),
        ).rowcount
        if r.max_size_mb and self.persistent:
            limit = r.max_size_mb * 1024 * 1024
            # Drop the oldest 10 % until the used pages fit; suppressed/power rows go first.
            for _ in range(30):
                if self._size_bytes() <= limit:
                    break
                total = self._db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
                if total <= 100:
                    break
                n = max(1, total // 10)
                removed += self._db.execute(
                    "DELETE FROM events WHERE id IN (SELECT id FROM events ORDER BY "
                    "CASE WHEN kind IN ('suppressed', 'power', 'rejected') THEN 0 ELSE 1 END, id LIMIT ?)",
                    (n,)).rowcount
        if removed:
            # Days before the oldest remaining event are no longer complete: daily summaries rule there.
            oldest = self._db.execute("SELECT MIN(ts) FROM events").fetchone()[0] or time.time()
            self._db.execute("INSERT INTO kv (key, value) VALUES ('pruned_before', ?) "
                             "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(oldest),))
        if removed and self.persistent:
            self._db.execute("PRAGMA incremental_vacuum")
        self._suppress_rows.clear()
        return {"removed": removed}

    def info(self) -> dict:
        with self._lock:
            q = self._db.execute
            rows = q("SELECT COUNT(*), MIN(ts) FROM events").fetchone()
            by_kind = dict(q("SELECT kind, COUNT(*) FROM events GROUP BY kind").fetchall())
            size = 0
            if self.persistent:
                size = sum(os.path.getsize(p) for p in (self.path, self.path + "-wal") if os.path.exists(p))
            else:
                size = self._size_bytes()
        r = self.retention
        return {"rows": rows[0], "oldest": rows[1], "by_kind": by_kind, "size_bytes": size,
                "persistent": self.persistent, "path": self.path if self.persistent else "",
                "retention_days": r.retention_days, "max_size_mb": r.max_size_mb, "max_rows": r.max_rows}

    def clear(self, kind: str | None = None) -> int:
        with self._lock:
            if kind:
                n = self._db.execute("DELETE FROM events WHERE kind = ?", (kind,)).rowcount
            else:
                n = self._db.execute("DELETE FROM events").rowcount
                self._db.execute("DELETE FROM daily")
                self._db.execute("DELETE FROM energy")
                self._db.execute("DELETE FROM kv WHERE key = 'pruned_before'")
            self._suppress_rows.clear()
            if self.persistent:
                self._db.execute("VACUUM")
            return n

    # -- key/value (runtime switches) --------------------------------------- #
    def kv_get(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._db.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def kv_keys(self, prefix: str) -> list[str]:
        with self._lock:
            return [r[0] for r in self._db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key",
                                                   (prefix.replace("%", "") + "%",))]

    def kv_set(self, key: str, value: str) -> None:
        with self._lock:
            self._db.execute("INSERT INTO kv (key, value) VALUES (?, ?) "
                             "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    def kv_delete(self, key: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM kv WHERE key = ?", (key,))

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

    def record_sleep(self, server: str, source: str, *, ok: bool, reason: str = "") -> None:
        self._insert(kind="sleep", status="ok" if ok else "error", server=server, source=source,
                     reason=_clip(reason))

    def record_power(self, server: str, up: bool, ts: float | None = None) -> None:
        """Server came up / went down (seen by the background check)."""
        row: dict[str, Any] = dict(kind="power", status="up" if up else "down", server=server)
        if ts:
            row["ts"] = ts
        self._insert(**row)

    def last_power_up(self, server: str) -> float | None:
        """When the server last came up – None if the last record says it went down."""
        with self._lock:
            row = self._db.execute("SELECT ts, status FROM events WHERE kind = 'power' AND server = ? "
                                   "ORDER BY id DESC LIMIT 1", (server,)).fetchone()
        return row[0] if row and row[1] == "up" else None

    def record_audit(self, user: str, action: str, server: str = "", detail: str = "") -> None:
        """Who did what (dashboard, Home Assistant): kind=audit, client=user, source=action."""
        self._insert(kind="audit", status="ok", server=_clip(server), client=_clip(user, 200),
                     source=_clip(action, 100), reason=_clip(detail))

    def client_wakes(self, client: str, user_agent: str, since: float) -> int:
        with self._lock:
            return self._db.execute(
                "SELECT COUNT(*) FROM events WHERE kind = 'wake' AND source = 'request' AND ts >= ? "
                "AND client = ? AND user_agent = ?", (since, _clip(client), _clip(user_agent))).fetchone()[0]

    def limited_clients(self, limit: int, since: float) -> list[dict]:
        """Clients that reached the wake limit (for the dashboard notice)."""
        if not limit:
            return []
        with self._lock:
            rows = self._db.execute(
                "SELECT client, user_agent, COUNT(*) c FROM events WHERE kind = 'wake' AND source = 'request' "
                "AND ts >= ? GROUP BY client, user_agent HAVING c >= ? ORDER BY c DESC LIMIT 10",
                (since, limit)).fetchall()
        return [{"client": r[0], "user_agent": r[1], "app": ua_family(r[1] or ""), "count": r[2]} for r in rows]

    # -- quarantine: clients with many false wakes ------------------------------------- #
    def false_wakes_of(self, client: str, user_agent: str, since: float) -> tuple[int, float | None]:
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*), MAX(ts) FROM events WHERE kind = 'wake' AND verdict = 'false' AND ts >= ? "
                "AND client = ? AND user_agent = ?", (since, _clip(client), _clip(user_agent))).fetchone()
        return int(row[0] or 0), row[1]

    def false_wake_groups(self, min_count: int, since: float) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT client, user_agent, server, COUNT(*) c, MAX(ts) FROM events WHERE kind = 'wake' "
                "AND verdict = 'false' AND ts >= ? GROUP BY client, user_agent HAVING c >= ? ORDER BY MAX(ts) DESC "
                "LIMIT 50", (since, max(1, min_count))).fetchall()
        return [{"client": r[0] or "", "user_agent": r[1] or "", "app": ua_family(r[1] or ""), "server": r[2] or "",
                 "count": r[3], "last": r[4]} for r in rows]

    def wake_event(self, event_id: int) -> dict | None:
        with self._lock:
            row = self._db.execute(f"SELECT {', '.join(COLUMNS)} FROM events WHERE id = ?", (event_id,)).fetchone()
        return dict(zip(COLUMNS, row)) if row else None

    def record_job(self, server: str, job: str, status: str, detail: str) -> None:
        self._insert(kind="job", status=status, server=server, service=job, source="job", reason=_clip(detail))

    def record_warning(self, server: str, reason: str) -> None:
        self._insert(kind="warning", server=server, reason=_clip(reason))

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


    def _compute_raw(self, days: int = 30, now: float | None = None) -> dict:
        """Per-day values from the raw events, bucketed by local day."""
        days = max(1, min(int(days), 366))
        now = now or time.time()
        lt = time.localtime(now)
        today0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
        starts = [time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday - i, 0, 0, 0, 0, 0, -1))
                  for i in range(days - 1, -1, -1)]
        since = starts[0]
        labels = [time.strftime("%Y-%m-%d", time.localtime(t + 3600)) for t in starts]

        def day_index(ts: float) -> int:
            for i in range(len(starts) - 1, -1, -1):
                if ts >= starts[i]:
                    return i
            return -1

        with self._lock:
            q = self._db.execute
            wakes = q("SELECT ts, server, status, wait_seconds, source FROM events "
                      "WHERE kind = 'wake' AND ts >= ? ORDER BY ts", (since,)).fetchall()
            power = q("SELECT ts, server, status FROM events WHERE kind = 'power' AND ts >= ? ORDER BY ts",
                      (since,)).fetchall()
            before = q("SELECT server, status FROM events WHERE id IN (SELECT MAX(id) FROM events "
                       "WHERE kind = 'power' AND ts < ? GROUP BY server)", (since,)).fetchall()
            sleeps = q("SELECT ts, server, status FROM events WHERE kind = 'sleep' AND ts >= ?",
                       (since,)).fetchall()
            suppressed = q("SELECT last_ts, count FROM events WHERE kind = 'suppressed' AND last_ts >= ?",
                           (since,)).fetchall()

        servers: dict[str, dict] = {}

        def srv(key: str) -> dict:
            return servers.setdefault(key or "", {
                "wakes_ok": [0] * days, "wakes_timeout": [0] * days, "boot_avg": [None] * days,
                "awake_hours": [0.0] * days, "sleeps": [0] * days, "boots": []})

        boot_sum: dict[tuple[str, int], list[float]] = {}
        by_hour = [[0] * 24 for _ in range(7)]
        sources: dict[str, int] = {}
        for ts, server, status, wait, source in wakes:
            i = day_index(ts)
            s = srv(server)
            if status == "timeout":
                s["wakes_timeout"][i] += 1
            else:
                s["wakes_ok"][i] += 1
            if status == "ok" and wait is not None:
                boot_sum.setdefault((server, i), []).append(wait)
                s["boots"].append([round(ts), wait])
            t = time.localtime(ts)
            by_hour[t.tm_wday][t.tm_hour] += 1
            sources[source or "request"] = sources.get(source or "request", 0) + 1
        for (server, i), vals in boot_sum.items():
            srv(server)["boot_avg"][i] = round(sum(vals) / len(vals), 1)
        for ts, server, status in sleeps:
            if status == "ok":
                srv(server)["sleeps"][day_index(ts)] += 1

        # Awake time from up/down transitions, split at local midnight.
        up_since: dict[str, float | None] = {k: (since if st == "up" else None) for k, st in before}
        bounds = starts + [today0 + 86400 * 2]

        def add_interval(server: str, a: float, b: float) -> None:
            s = srv(server)
            for i in range(days):
                lo, hi = max(a, bounds[i]), min(b, bounds[i + 1], now)
                if hi > lo:
                    s["awake_hours"][i] += (hi - lo) / 3600

        for ts, server, status in power:
            if status == "up":
                up_since.setdefault(server, None)
                if up_since[server] is None:
                    up_since[server] = ts
            else:
                start = up_since.get(server)
                if start is not None:
                    add_interval(server, start, ts)
                up_since[server] = None
        for server, start in up_since.items():
            if start is not None:
                add_interval(server, start, now)
        for s in servers.values():
            s["awake_hours"] = [round(h, 2) for h in s["awake_hours"]]
            s["boots"] = s["boots"][-200:]

        supp = [0] * days
        for ts, count in suppressed:
            i = day_index(ts)
            if i >= 0:
                supp[i] += count or 1
        return {"days": labels, "servers": servers, "by_hour": by_hour, "sources": sources,
                "suppressed": supp, "boot_sums": {f"{k}|{i}": [sum(v), len(v)] for (k, i), v in boot_sum.items()}}

    # -- daily rollups ---------------------------------------------------------- #
    def _first_full_day(self) -> str | None:
        """First local day whose raw events are complete.

        Without pruning that is the day of the oldest event. Once events were pruned,
        the day of the cut may be partial, so it starts the day after."""
        with self._lock:
            oldest = self._db.execute("SELECT MIN(ts) FROM events").fetchone()[0]
            cut = self._db.execute("SELECT value FROM kv WHERE key = 'pruned_before'").fetchone()
        if oldest is None:
            return None
        if not cut:
            return time.strftime("%Y-%m-%d", time.localtime(oldest))
        lt = time.localtime(max(float(cut[0]), oldest))
        nxt = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + 1, 0, 0, 0, 0, 0, -1))
        return time.strftime("%Y-%m-%d", time.localtime(nxt + 3600))

    def rollup(self, now: float | None = None) -> int:
        """Store daily summaries for every day the raw events fully cover."""
        first = self._first_full_day()
        if not first:
            return 0
        now = now or time.time()
        span = int((now - time.mktime(time.strptime(first, "%Y-%m-%d"))) // 86400) + 2
        data = self._compute_raw(min(366, max(1, span)), now)
        rows = []
        for i, day in enumerate(data["days"]):
            if day < first:
                continue
            for key, v in data["servers"].items():
                bs = data["boot_sums"].get(f"{key}|{i}", [0, 0])
                if not (v["wakes_ok"][i] or v["wakes_timeout"][i] or v["awake_hours"][i] or v["sleeps"][i]):
                    continue
                rows.append((day, key, v["wakes_ok"][i], v["wakes_timeout"][i], bs[0], bs[1],
                             v["awake_hours"][i], v["sleeps"][i], 0))
            if data["suppressed"][i]:
                rows.append((day, "", 0, 0, 0, 0, 0, 0, data["suppressed"][i]))
        with self._lock:
            self._db.execute("DELETE FROM daily WHERE day >= ?", (first,))
            self._db.executemany("INSERT OR REPLACE INTO daily VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return len(rows)

    def charts(self, days: int = 30, now: float | None = None) -> dict:
        """Chart data: raw events where they still exist, daily summaries before that."""
        data = self._compute_raw(days, now)
        first = self._first_full_day() or "9999"
        older = [(i, d) for i, d in enumerate(data["days"]) if d < first]
        if older:
            with self._lock:
                rows = self._db.execute(
                    "SELECT day, server, wakes_ok, wakes_timeout, boot_sum, boot_n, awake_h, sleeps, suppressed "
                    "FROM daily WHERE day >= ? AND day < ?", (older[0][1], first)).fetchall()
            index = {d: i for i, d in older}
            for day, server, ok, to, bsum, bn, awake, sl, supp in rows:
                i = index.get(day)
                if i is None:
                    continue
                if not server:
                    data["suppressed"][i] = supp
                    continue
                v = data["servers"].setdefault(server, {
                    "wakes_ok": [0] * len(data["days"]), "wakes_timeout": [0] * len(data["days"]),
                    "boot_avg": [None] * len(data["days"]), "awake_hours": [0.0] * len(data["days"]),
                    "sleeps": [0] * len(data["days"]), "boots": []})
                v["wakes_ok"][i], v["wakes_timeout"][i] = ok, to
                v["boot_avg"][i] = round(bsum / bn, 1) if bn else None
                v["awake_hours"][i], v["sleeps"][i] = round(awake, 2), sl
        data.pop("boot_sums", None)
        data["energy"] = self.energy_days(data["days"])
        data["clients"] = self.top_clients(days, now)
        return data

    # -- energy ---------------------------------------------------------------------- #
    def add_energy(self, server: str, watts: float, seconds: float, awake: bool, ts: float | None = None,
                   price: float | None = None) -> None:
        """price: current price per kWh from a dynamic tariff; None = the fixed price applies."""
        day = time.strftime("%Y-%m-%d", time.localtime(ts or time.time()))
        wh = watts * seconds / 3600
        cost, priced = (wh / 1000 * price, wh) if price is not None else (0.0, 0.0)
        with self._lock:
            self._db.execute(
                "INSERT INTO energy (day, server, wh, wh_awake, awake_s, s, cost, priced_wh) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(day, server) DO UPDATE SET wh = wh + excluded.wh, wh_awake = wh_awake + excluded.wh_awake, "
                "awake_s = awake_s + excluded.awake_s, s = s + excluded.s, cost = cost + excluded.cost, "
                "priced_wh = priced_wh + excluded.priced_wh",
                (day, server, wh, wh if awake else 0, seconds if awake else 0, seconds, cost, priced))

    def _cost(self, wh: float, cost: float, priced_wh: float) -> float:
        return cost + max(0.0, wh - priced_wh) / 1000 * self.fixed_price

    def energy_days(self, days: list[str]) -> dict:
        """server -> {kwh: [...], kwh_awake, awake_h_measured, measured_h}"""
        if not days:
            return {}
        with self._lock:
            rows = self._db.execute("SELECT day, server, wh, wh_awake, awake_s, s, cost, priced_wh FROM energy "
                                    "WHERE day >= ? AND day <= ?", (days[0], days[-1])).fetchall()
        idx = {d: i for i, d in enumerate(days)}
        out: dict[str, dict] = {}
        for day, server, wh, wh_awake, awake_s, secs, cost, priced in rows:
            e = out.setdefault(server, {"kwh": [0.0] * len(days), "cost": [0.0] * len(days), "kwh_awake": 0.0,
                                        "awake_h": 0.0, "measured_h": 0.0})
            e["kwh"][idx[day]] = round(wh / 1000, 3)
            e["cost"][idx[day]] = round(self._cost(wh, cost or 0, priced or 0), 4)
            e["kwh_awake"] += wh_awake / 1000
            e["awake_h"] += awake_s / 3600
            e["measured_h"] += secs / 3600
        for e in out.values():
            total = sum(e["kwh"])
            avg_awake_w = e["kwh_awake"] * 1000 / e["awake_h"] if e["awake_h"] >= 0.25 else None
            # Always-on estimate: the average awake power over every measured hour.
            e["always_on_kwh"] = round(avg_awake_w * e["measured_h"] / 1000, 2) if avg_awake_w else None
            e["saved_kwh"] = round(e["always_on_kwh"] - total, 2) if avg_awake_w else None
            e["total_cost"] = round(sum(e["cost"]), 2)
            avg_price = (e["total_cost"] / total) if total else self.fixed_price
            e["saved_cost"] = round(e["saved_kwh"] * avg_price, 2) if e["saved_kwh"] is not None else None
            e["avg_awake_w"] = round(avg_awake_w, 1) if avg_awake_w else None
            e["total_kwh"] = round(total, 2)
            e["kwh_awake"] = round(e["kwh_awake"], 3)
            e["awake_h"] = round(e["awake_h"], 2)
            e["measured_h"] = round(e["measured_h"], 2)
        return out

    def energy_today(self, server: str) -> float:
        return self.energy_today_full(server)[0]

    def energy_today_full(self, server: str) -> tuple[float, float]:
        """(kWh, cost) today."""
        day = time.strftime("%Y-%m-%d")
        with self._lock:
            row = self._db.execute("SELECT wh, cost, priced_wh FROM energy WHERE day = ? AND server = ?",
                                   (day, server)).fetchone()
        if not row:
            return 0.0, 0.0
        return round(row[0] / 1000, 3), round(self._cost(row[0], row[1] or 0, row[2] or 0), 2)

    # -- who wakes the servers --------------------------------------------------------- #
    def top_clients(self, days: int = 30, now: float | None = None, limit: int = 10) -> list[dict]:
        since = (now or time.time()) - days * 86400
        with self._lock:
            rows = self._db.execute(
                "SELECT client, user_agent, proxy, COUNT(*) c, MAX(ts) FROM events WHERE kind = 'wake' "
                "AND source = 'request' AND ts >= ? GROUP BY client, user_agent ORDER BY c DESC LIMIT ?",
                (since, limit)).fetchall()
        return [{"client": r[0] or "", "user_agent": r[1] or "", "app": ua_family(r[1] or ""), "proxy": r[2] or "",
                 "count": r[3], "last": r[4]} for r in rows]

    def boot_median(self, server: str, n: int = 20, exclude_id: int | None = None) -> tuple[float | None, int]:
        with self._lock:
            rows = [r[0] for r in self._db.execute(
                "SELECT wait_seconds FROM events WHERE kind = 'wake' AND status = 'ok' AND server = ? "
                "AND wait_seconds IS NOT NULL AND id != ? ORDER BY id DESC LIMIT ?",
                (server, exclude_id or -1, n)).fetchall()]
        if not rows:
            return None, 0
        rows.sort()
        mid = len(rows) // 2
        med = rows[mid] if len(rows) % 2 else (rows[mid - 1] + rows[mid]) / 2
        return med, len(rows)

    # -- wake ledger (1.6) ------------------------------------------------------------- #
    def update_session(self, event_id: int, *, wh: float | None, cost: float | None, requests: int,
                       awake_s: float, verdict: str | None = None) -> None:
        with self._lock:
            if verdict is None:
                self._db.execute("UPDATE events SET wh = ?, cost = ?, requests = ?, awake_s = ? WHERE id = ?",
                                 (wh, cost, requests, awake_s, event_id))
            else:
                self._db.execute("UPDATE events SET wh = ?, cost = ?, requests = ?, awake_s = ?, verdict = ? "
                                 "WHERE id = ?", (wh, cost, requests, awake_s, verdict, event_id))

    def ledger(self, days: int = 28, now: float | None = None, limit: int = 300) -> list[dict]:
        """Wakes of the last `days` days with what they cost and whether anybody used the server."""
        since = (now or time.time()) - days * 86400
        cols = ("id", "ts", "status", "server", "service", "host", "path", "user_agent", "client", "source",
                "wait_seconds", "wh", "cost", "requests", "awake_s", "verdict")
        with self._lock:
            rows = self._db.execute(f"SELECT {', '.join(cols)} FROM events WHERE kind = 'wake' AND ts >= ? "
                                    "ORDER BY id DESC LIMIT ?", (since, limit)).fetchall()
        out = []
        for r in rows:
            d = dict(zip(cols, r))
            d["app"] = ua_family(d["user_agent"] or "") if d["user_agent"] else ""
            out.append(d)
        return out

    def ledger_weeks(self, weeks: int = 8, now: float | None = None) -> list[dict]:
        """Per ISO week and server: wakes, false wakes, energy and cost of the woken sessions."""
        now = now or time.time()
        rows = self.ledger(weeks * 7, now, limit=100000)
        out: dict[tuple, dict] = {}
        for r in rows:
            y, w, _ = datetime.date.fromtimestamp(r["ts"]).isocalendar()
            e = out.setdefault((f"{y}-W{w:02d}", r["server"]), {
                "week": f"{y}-W{w:02d}", "server": r["server"], "wakes": 0, "false": 0, "wh": 0.0, "cost": 0.0,
                "false_wh": 0.0, "false_cost": 0.0, "measured": 0, "awake_h": 0.0})
            e["wakes"] += 1
            e["awake_h"] += (r["awake_s"] or 0) / 3600
            if r["wh"] is not None:
                e["measured"] += 1
                e["wh"] += r["wh"]
                e["cost"] += r["cost"] or 0
            if r["verdict"] == "false":
                e["false"] += 1
                e["false_wh"] += r["wh"] or 0
                e["false_cost"] += r["cost"] or 0
        result = []
        for e in sorted(out.values(), key=lambda x: (x["week"], x["server"]), reverse=True):
            e["wh_per_wake"] = round(e["wh"] / e["measured"]) if e["measured"] else None
            for k in ("wh", "false_wh"):
                e[k] = round(e[k], 1)
            for k in ("cost", "false_cost"):
                e[k] = round(e[k], 3)
            e["awake_h"] = round(e["awake_h"], 1)
            result.append(e)
        return result

    def ledger_clients(self, days: int = 30, now: float | None = None, limit: int = 20) -> list[dict]:
        """What each client (IP + app) cost: wakes, false wakes, energy and money of the sessions it started."""
        rows = self.ledger(days, now, limit=100000)
        out: dict[tuple, dict] = {}
        for r in rows:
            if r["source"] != "request":
                continue
            e = out.setdefault((r["client"] or "", r["app"] or ""), {
                "client": r["client"] or "", "app": r["app"] or "", "user_agent": r["user_agent"] or "",
                "servers": set(), "wakes": 0, "false": 0, "wh": 0.0, "cost": 0.0, "measured": 0, "awake_h": 0.0})
            e["wakes"] += 1
            e["servers"].add(r["server"])
            e["awake_h"] += (r["awake_s"] or 0) / 3600
            if r["verdict"] == "false":
                e["false"] += 1
            if r["wh"] is not None:
                e["measured"] += 1
                e["wh"] += r["wh"]
                e["cost"] += r["cost"] or 0
        result = []
        for e in out.values():
            e["servers"] = sorted(e["servers"])
            e["wh"], e["cost"], e["awake_h"] = round(e["wh"], 1), round(e["cost"], 3), round(e["awake_h"], 1)
            result.append(e)
        result.sort(key=lambda x: (x["cost"], x["wh"], x["wakes"]), reverse=True)
        return result[:limit]

    # -- export ------------------------------------------------------------------------- #
    def export_events(self, days: int = 90) -> list[tuple]:
        since = time.time() - days * 86400
        with self._lock:
            return self._db.execute(
                f"SELECT {', '.join(COLUMNS)} FROM events WHERE ts >= ? ORDER BY id", (since,)).fetchall()

    def export_daily(self) -> list[tuple]:
        """Daily rows; the last column is the energy cost (dynamic price where known, else the fixed one)."""
        self.rollup()
        with self._lock:
            rows = self._db.execute(
                "SELECT d.day, d.server, d.wakes_ok, d.wakes_timeout, "
                "CASE WHEN d.boot_n > 0 THEN ROUND(d.boot_sum / d.boot_n, 1) END, d.awake_h, d.sleeps, d.suppressed, "
                "ROUND(COALESCE(e.wh, 0) / 1000, 3), e.wh, e.cost, e.priced_wh FROM daily d LEFT JOIN energy e "
                "ON e.day = d.day AND e.server = d.server ORDER BY d.day, d.server").fetchall()
        out = []
        for r in rows:
            wh, cost, priced = r[9], r[10], r[11]
            c = self._cost(wh, cost or 0, priced or 0) if wh else 0.0
            out.append((*r[:9], round(c, 2) if (c or self.fixed_price) and wh else None))
        return out

    # -- day timeline and long-term trends ------------------------------------------------ #
    def timeline(self, day: str) -> dict:
        """One local day: awake intervals per server, wakes (with app and client), sleeps and warnings."""
        start = time.mktime(time.strptime(day, "%Y-%m-%d"))
        lt = time.localtime(start)
        end = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + 1, 0, 0, 0, 0, 0, -1))
        now = time.time()
        with self._lock:
            q = self._db.execute
            before = q("SELECT server, status FROM events WHERE id IN (SELECT MAX(id) FROM events "
                       "WHERE kind = 'power' AND ts < ? GROUP BY server)", (start,)).fetchall()
            power = q("SELECT ts, server, status FROM events WHERE kind = 'power' AND ts >= ? AND ts < ? "
                      "ORDER BY ts", (start, end)).fetchall()
            marks = q("SELECT ts, kind, status, server, service, client, user_agent, source, reason, wait_seconds "
                      "FROM events WHERE kind IN ('wake', 'sleep', 'warning') AND ts >= ? AND ts < ? ORDER BY ts",
                      (start, end)).fetchall()
        intervals: dict[str, list[list[float]]] = {}
        up_since: dict[str, float | None] = {k: (start if st == "up" else None) for k, st in before}
        for ts, server, status in power:
            if status == "up":
                if up_since.get(server) is None:
                    up_since[server] = ts
            else:
                a = up_since.get(server)
                if a is not None:
                    intervals.setdefault(server, []).append([round(a), round(ts)])
                up_since[server] = None
        for server, a in up_since.items():
            if a is not None:
                intervals.setdefault(server, []).append([round(a), round(min(end, now))])
        items = []
        for ts, kind, status, server, service, client, ua, source, reason, wait in marks:
            items.append({"ts": round(ts), "kind": kind, "status": status or "", "server": server or "",
                          "service": service or "", "client": client or "", "app": ua_family(ua or "") if ua else "",
                          "source": source or "", "reason": reason or "", "seconds": wait})
        return {"day": day, "start": start, "end": end, "intervals": intervals, "events": items}

    def trends(self, months: int = 12, now: float | None = None) -> dict:
        """Per server and month: average boot time, wakes and timeout rate (daily rollups + raw)."""
        self.rollup(now)
        now = now or time.time()
        lt = time.localtime(now)
        labels = []
        for i in range(months - 1, -1, -1):
            y, m = lt.tm_year, lt.tm_mon - i
            while m <= 0:
                y, m = y - 1, m + 12
            labels.append(f"{y:04d}-{m:02d}")
        with self._lock:
            rows = self._db.execute(
                "SELECT substr(day, 1, 7) mon, server, SUM(wakes_ok), SUM(wakes_timeout), SUM(boot_sum), SUM(boot_n) "
                "FROM daily WHERE server != '' AND day >= ? GROUP BY mon, server", (labels[0] + "-01",)).fetchall()
        idx = {m: i for i, m in enumerate(labels)}
        out: dict[str, dict] = {}
        for mon, server, ok, to, bsum, bn in rows:
            i = idx.get(mon)
            if i is None:
                continue
            s = out.setdefault(server, {"boot_avg": [None] * months, "wakes": [0] * months,
                                        "timeout_rate": [None] * months})
            s["boot_avg"][i] = round(bsum / bn, 1) if bn else None
            s["wakes"][i] = (ok or 0) + (to or 0)
            s["timeout_rate"][i] = round(100 * (to or 0) / ((ok or 0) + (to or 0)), 1) if (ok or to) else None
        return {"months": labels, "servers": out}

    # -- config versions ------------------------------------------------------------------ #
    def save_config_version(self, text: str, source: str) -> None:
        with self._lock:
            last = self._db.execute("SELECT text FROM config_versions ORDER BY id DESC LIMIT 1").fetchone()
            if last and last[0] == text:
                return
            self._db.execute("INSERT INTO config_versions (ts, source, text) VALUES (?, ?, ?)",
                             (time.time(), source, text))
            self._db.execute("DELETE FROM config_versions WHERE id <= (SELECT id FROM config_versions "
                             "ORDER BY id DESC LIMIT 1 OFFSET ?)", (CONFIG_VERSIONS_KEPT,))

    def config_versions(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT id, ts, source, LENGTH(text) FROM config_versions "
                                    "ORDER BY id DESC").fetchall()
        return [{"id": r[0], "ts": r[1], "source": r[2], "size": r[3]} for r in rows]

    def config_version(self, vid: int) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT text FROM config_versions WHERE id = ?", (vid,)).fetchone()
        return row[0] if row else None

    # -- notes on days -------------------------------------------------------------------- #
    def add_note(self, day: str, text: str, server: str = "", author: str = "") -> int:
        time.strptime(day, "%Y-%m-%d")   # ValueError for a bad day
        with self._lock:
            cur = self._db.execute("INSERT INTO notes (day, server, text, author, ts) VALUES (?, ?, ?, ?, ?)",
                                   (day, _clip(server, 100), _clip(text, 300), _clip(author, 200), time.time()))
            return int(cur.lastrowid)

    def delete_note(self, note_id: int) -> bool:
        with self._lock:
            return self._db.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount > 0

    def notes(self, first_day: str = "", last_day: str = "9999") -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT id, day, server, text, author FROM notes WHERE day >= ? AND day <= ? "
                                    "ORDER BY day, id", (first_day, last_day)).fetchall()
        return [{"id": r[0], "day": r[1], "server": r[2], "text": r[3], "author": r[4] or ""} for r in rows]

    # -- wake patterns (for suggested scheduled wakes) ------------------------------------------ #
    def wake_pattern(self, weeks: int = 4, now: float | None = None) -> list[tuple[str, int, int, int]]:
        """(server, weekday, week number, minute of day) of the first request wake per server, day and hour."""
        now = now or time.time()
        since = now - weeks * 7 * 86400
        with self._lock:
            rows = self._db.execute("SELECT ts, server FROM events WHERE kind = 'wake' AND source = 'request' "
                                    "AND ts >= ? ORDER BY ts", (since,)).fetchall()
        seen: set[tuple] = set()
        out = []
        for ts, server in rows:
            lt = time.localtime(ts)
            week = int((now - ts) // (7 * 86400))
            key = (server, lt.tm_yday, lt.tm_hour)
            if key in seen:
                continue
            seen.add(key)
            out.append((server or "", lt.tm_wday, week, lt.tm_hour * 60 + lt.tm_min))
        return out

    def used_wakes(self, weeks: int = 6, now: float | None = None) -> dict[str, list[float]]:
        """Per server: times of wakes by a request or DNS lookup that were not false wakes (for predict)."""
        now = now or time.time()
        with self._lock:
            rows = self._db.execute("SELECT ts, server FROM events WHERE kind = 'wake' AND source IN "
                                    "('request', 'dns') AND COALESCE(verdict, '') != 'false' AND ts >= ?",
                                    (now - weeks * 7 * 86400,)).fetchall()
        out: dict[str, list[float]] = {}
        for ts, server in rows:
            out.setdefault(server or "", []).append(ts)
        return out

    def first_event_ts(self) -> float | None:
        with self._lock:
            row = self._db.execute("SELECT MIN(ts) FROM events").fetchone()
        return row[0] if row and row[0] else None

    # -- passkeys --------------------------------------------------------------------------- #
    def passkeys(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT id, public_key, sign_count, name, created, last_used FROM passkeys "
                                    "ORDER BY created").fetchall()
        return [{"id": r[0], "public_key": bytes(r[1]), "sign_count": r[2], "name": r[3] or "", "created": r[4],
                 "last_used": r[5]} for r in rows]

    def add_passkey(self, cred_id: str, public_key: bytes, sign_count: int, name: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO passkeys (id, public_key, sign_count, name, created) "
                             "VALUES (?, ?, ?, ?, ?)", (cred_id, public_key, sign_count, _clip(name, 100), time.time()))

    def use_passkey(self, cred_id: str, sign_count: int) -> None:
        with self._lock:
            self._db.execute("UPDATE passkeys SET sign_count = ?, last_used = ? WHERE id = ?",
                             (sign_count, time.time(), cred_id))

    def delete_passkey(self, cred_id: str) -> bool:
        with self._lock:
            return self._db.execute("DELETE FROM passkeys WHERE id = ?", (cred_id,)).rowcount > 0

    # -- backup / restore -------------------------------------------------------------------- #
    def backup_bytes(self) -> bytes:
        """A consistent copy of the whole database (works while the app keeps writing)."""
        import os
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        try:
            dest = sqlite3.connect(tmp)
            with self._lock:
                self._db.backup(dest)
            dest.close()
            with open(tmp, "rb") as fh:
                return fh.read()
        finally:
            os.unlink(tmp)

    def restore_bytes(self, data: bytes) -> None:
        """Replace the whole database with a backup (from backup_bytes)."""
        import os
        import tempfile
        if not data.startswith(b"SQLite format 3\x00"):
            raise ValueError("not an SQLite database")
        fd, tmp = tempfile.mkstemp(suffix=".sqlite")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            src = sqlite3.connect(tmp)
            try:
                tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if "events" not in tables or "kv" not in tables:
                    raise ValueError("this database is not a wake-on-demand history")
                with self._lock:
                    src.backup(self._db)
                    self._db.executescript(SCHEMA)   # tables that are newer than the backup
                    self._suppress_rows.clear()
            finally:
                src.close()
        finally:
            os.unlink(tmp)

    def metric_counts(self) -> dict:
        with self._lock:
            q = self._db.execute
            wakes = {(r[0] or "", r[1] or ""): r[2] for r in q(
                "SELECT server, status, COUNT(*) FROM events WHERE kind = 'wake' GROUP BY server, status").fetchall()}
            suppressed = q("SELECT COALESCE(SUM(count), 0) FROM events WHERE kind = 'suppressed'").fetchone()[0]
            rejected = q("SELECT COUNT(*) FROM events WHERE kind = 'rejected'").fetchone()[0]
            sleeps = {(r[0] or "", r[1] or ""): r[2] for r in q(
                "SELECT server, status, COUNT(*) FROM events WHERE kind = 'sleep' GROUP BY server, status").fetchall()}
            ledger = {r[0] or "": {"wh": r[1] or 0.0, "cost": r[2] or 0.0, "false": r[3] or 0} for r in q(
                "SELECT server, SUM(wh), SUM(cost), SUM(CASE WHEN verdict = 'false' THEN 1 ELSE 0 END) "
                "FROM events WHERE kind = 'wake' GROUP BY server").fetchall()}
            jobs = {(r[0] or "", r[1] or ""): r[2] for r in q(
                "SELECT service, status, COUNT(*) FROM events WHERE kind = 'job' GROUP BY service, status").fetchall()}
        return {"wakes": wakes, "suppressed": suppressed, "rejected": rejected, "sleeps": sleeps,
                "ledger": ledger, "jobs": jobs}


_UA_APPS = (
    ("jellyfin android", "Jellyfin Android"), ("jellyfin-android", "Jellyfin Android"),
    ("jellyfin ios", "Jellyfin iOS"), ("swiftfin", "Swiftfin"), ("infuse", "Infuse"),
    ("findroid", "Findroid"), ("jellyfin media player", "Jellyfin Media Player"),
    ("jellyfin for kodi", "Kodi"), ("kodi", "Kodi"), ("androidtv", "Android TV"), ("tizen", "Samsung TV"),
    ("webos", "LG TV"), ("jellyseerr", "Jellyseerr"), ("overseerr", "Overseerr"), ("sonarr", "Sonarr"),
    ("radarr", "Radarr"), ("home assistant", "Home Assistant"), ("homeassistant", "Home Assistant"),
    ("curl", "curl"), ("python", "Python script"), ("go-http", "Go client"),
    ("edg/", "Edge"), ("firefox", "Firefox"), ("chrome", "Chrome"), ("safari", "Safari"),
)


def ua_family(ua: str) -> str:
    """A readable app/browser name from a User-Agent."""
    low = ua.lower()
    for needle, name in _UA_APPS:
        if needle in low:
            return name
    return ua.split("/", 1)[0][:40] if ua else ""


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
