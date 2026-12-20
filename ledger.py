"""Wake ledger: what each wake cost and whether anybody used the server afterwards.

A session starts with a wake that sent packets and ends when the server goes down
again. While it runs, real requests through the proxy (not the ignored ones) and the
energy from the power sensor are added to it. When it ends it gets a verdict:

- ``false``: woken by a request, but afterwards at most ``false_wake_requests``
  real requests arrived (or only the same path again, e.g. an app polling
  ``/System/Info/Public``), and nothing kept it awake on purpose.
- ``used``: everything else that was woken by a request.
- ``""``: planned wakes (schedule, dashboard, API, jobs …) are not judged.

The open sessions are written to the database on every tick, so the history shows
live values and a restart does not lose them.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

LOG = logging.getLogger("wake-on-demand")

# A wake that never came up is closed after this long.
GIVE_UP_SECONDS = 1800
MAX_PATHS = 20


def _path(uri: str) -> str:
    return (uri or "").split("?", 1)[0].lower()[:200] or "/"


@dataclass
class Session:
    event_id: int
    server: str
    started: float
    source: str
    path: str = ""
    requests: int = 0
    paths: list[str] = field(default_factory=list)
    wh: float = 0.0
    priced_wh: float = 0.0
    priced_cost: float = 0.0
    measured: bool = False
    seen_up: bool = False
    held: bool = False          # keep-awake, a job, a backup window or the calendar kept it awake on purpose

    def to_json(self) -> str:
        return json.dumps(self.__dict__)

    @classmethod
    def from_json(cls, text: str) -> "Session | None":
        try:
            data = json.loads(text)
            return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        except (ValueError, TypeError):
            return None


class Ledger:
    def __init__(self, store: Any) -> None:
        self.store = store
        self.open: dict[str, Session] = {}
        self._lock = threading.Lock()
        self.threshold = 3
        self._loaded = False
        self.on_close: Any = None     # callback(session, verdict) – quarantine of clients with false wakes

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        for key in self.store.kv_keys("ledger:"):
            s = Session.from_json(self.store.kv_get(key))
            if s:
                self.open[s.server] = s

    # -- input ------------------------------------------------------------------- #
    def begin(self, server: str, event_id: int | None, *, source: str, path: str = "",
              now: float | None = None) -> None:
        if event_id is None:
            return
        now = time.time() if now is None else now
        with self._lock:
            self._load()
            old = self.open.get(server)
        if old:
            self.close(server, now)
        s = Session(event_id, server, now, source or "request", _path(path) if source == "request" else "")
        with self._lock:
            self.open[server] = s
        self.store.kv_set(f"ledger:{server}", s.to_json())

    def request(self, server: str, uri: str) -> None:
        with self._lock:
            self._load()
            s = self.open.get(server)
            if not s:
                return
            s.requests += 1
            p = _path(uri)
            if p not in s.paths and len(s.paths) < MAX_PATHS:
                s.paths.append(p)

    def energy(self, server: str, wh: float, price: float | None) -> None:
        with self._lock:
            s = self.open.get(server)
            if not s:
                return
            s.measured = True
            s.wh += wh
            if price is not None:
                s.priced_wh += wh
                s.priced_cost += wh / 1000 * price

    def tick(self, server: str, is_up: bool, held: bool, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            self._load()
            s = self.open.get(server)
        if not s:
            return
        if is_up:
            s.seen_up = True
            s.held = s.held or held
            self._flush(s, now)
            return
        if s.seen_up or now - s.started > GIVE_UP_SECONDS:
            self.close(server, now)
        else:
            self._flush(s, now)

    def forget(self, servers: set[str]) -> None:
        """Servers removed from the config."""
        for key in list(self.open):
            if key not in servers:
                self.close(key)

    # -- output ------------------------------------------------------------------ #
    def verdict(self, s: Session) -> str:
        if s.source not in ("request", "dns") or not s.seen_up or self.threshold <= 0:
            return ""
        if s.held:
            return "used"
        only_same_path = bool(s.paths) and set(s.paths) <= {s.path}
        return "false" if s.requests <= self.threshold or only_same_path else "used"

    def _cost(self, s: Session) -> float | None:
        if not s.measured:
            return None
        return s.priced_cost + max(0.0, s.wh - s.priced_wh) / 1000 * (self.store.fixed_price or 0)

    def _flush(self, s: Session, now: float, verdict: str | None = None) -> None:
        self.store.update_session(s.event_id, wh=round(s.wh, 2) if s.measured else None,
                                  cost=round(self._cost(s), 4) if s.measured else None,
                                  requests=s.requests, awake_s=round(now - s.started), verdict=verdict)
        if verdict is None:
            self.store.kv_set(f"ledger:{s.server}", s.to_json())

    def close(self, server: str, now: float | None = None) -> Session | None:
        now = time.time() if now is None else now
        with self._lock:
            s = self.open.pop(server, None)
        if not s:
            return None
        verdict = self.verdict(s)
        self._flush(s, now, verdict)
        self.store.kv_delete(f"ledger:{server}")
        if self.on_close:
            try:
                self.on_close(s, verdict)
            except Exception:  # noqa: BLE001 - never break the background loop
                LOG.exception("Ledger close callback failed")
        return s

    def live(self, server: str) -> dict | None:
        s = self.open.get(server)
        if not s:
            return None
        return {"event_id": s.event_id, "since": s.started, "requests": s.requests,
                "wh": round(s.wh, 1) if s.measured else None, "cost": self._cost(s)}
