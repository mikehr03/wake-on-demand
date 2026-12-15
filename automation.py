"""Background loop: power tracking, auto-sleep, scheduled wakes, "not sleeping" warnings.

Runs every TICK seconds in one daemon thread (gunicorn runs a single worker, so
there is exactly one loop). Every feature here is off until it is configured
for a server.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import timeplan

if TYPE_CHECKING:  # pragma: no cover
    from app import State

LOG = logging.getLogger("wake-on-demand")
TICK = 30.0
# After a sleep command, ignore "still up" for this long (the OS needs a moment).
SLEEP_GRACE = 120.0


class Automation:
    def __init__(self, state: "State") -> None:
        self.state = state
        self.last_tick = time.time()
        self.up: dict[str, bool] = {}              # last seen power state per server
        self.service_up: dict[str, bool] = {}
        self.awake_since: dict[str, float] = {}
        self.warned_at: dict[str, float] = {}
        self.busy: set[str] = set()                # servers with a sleep in progress
        self.next_wake: dict[str, float] = {}      # next scheduled wake (for dashboard / MQTT)
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="auto-probe")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.mqtt = None                           # set by mqtt_ha when enabled
        self._lock = threading.Lock()

    # -- lifecycle ------------------------------------------------------------ #
    def start(self) -> None:
        if self._thread:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="automation")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self.mqtt:
            self.mqtt.stop()

    def _run(self) -> None:
        self._stop.wait(3)  # let the app finish starting
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - keep the loop alive
                LOG.exception("Automation tick failed")
            self._stop.wait(TICK)

    # -- one round ------------------------------------------------------------ #
    def probe(self) -> dict[str, bool]:
        cfg, wakers = self.state.snapshot()
        futures = {s.key: self._pool.submit(wakers[s.server].service_up, s, 1.0) for s in cfg.services.values()}
        self.service_up = {k: f.result() for k, f in futures.items()}
        return {k: any(self.service_up.get(s.key) for s in cfg.services_of(k)) for k in cfg.servers}

    def tick(self, now: float | None = None, up: dict[str, bool] | None = None) -> None:
        now = now or time.time()
        state = self.state
        cfg, wakers = state.snapshot()
        up = self.probe() if up is None else up
        with self._lock:
            since, self.last_tick = self.last_tick, now
        for key, server in cfg.servers.items():
            is_up = up.get(key, False)
            self._track_power(key, is_up, now)
            self._scheduled_wake(key, server, since, now)
            self._auto_sleep(key, server, is_up, up, now)
            self._awake_warning(key, server, is_up, now)
        for gone in set(self.up) - set(cfg.servers):
            self.up.pop(gone, None)
            self.awake_since.pop(gone, None)
        from mqtt_ha import MQTTBridge
        MQTTBridge.sync(self)
        if self.mqtt:
            self.mqtt.publish_all()

    def _track_power(self, key: str, is_up: bool, now: float) -> None:
        prev = self.up.get(key)
        if prev is None:
            # First look after start: remember without writing a transition.
            self.up[key] = is_up
            if is_up:
                # Still up from before a restart: keep counting from the recorded start.
                was_up = self.state.events.kv_get(f"power:{key}") == "up"
                self.awake_since.setdefault(key, (was_up and self.state.events.last_power_up(key)) or now)
                if not was_up:
                    self.state.events.record_power(key, True, now)
            elif self.state.events.kv_get(f"power:{key}") == "up":
                self.state.events.record_power(key, False, now)
            self.state.events.kv_set(f"power:{key}", "up" if is_up else "down")
            return
        if prev == is_up:
            return
        self.up[key] = is_up
        self.state.events.kv_set(f"power:{key}", "up" if is_up else "down")
        self.state.events.record_power(key, is_up, now)
        name = self.state.cfg.servers[key].name if key in self.state.cfg.servers else key
        if is_up:
            self.awake_since[key] = now
            LOG.info("%s is up", name)
        else:
            self.awake_since.pop(key, None)
            self.warned_at.pop(key, None)
            LOG.info("%s went to sleep / is off", name)
        self.state._emit("power", key, up=is_up)

    def _scheduled_wake(self, key: str, server: Any, since: float, now: float) -> None:
        if not server.wake_schedule:
            self.next_wake.pop(key, None)
            return
        self.next_wake[key] = next_point(server.wake_schedule, now) or 0
        if not self.state.runtime.enabled(key, "wake_schedule"):
            return
        due = timeplan.due_points(server.wake_schedule, since, now)
        if due:
            LOG.info("Scheduled wake of %s (%s)", server.name, ", ".join(map(str, due)))
            self.state.note_activity(key)   # give it the full idle time before auto-sleep
            self.state.wake_server(key, source="schedule")

    def _auto_sleep(self, key: str, server: Any, is_up: bool, up: dict[str, bool], now: float) -> None:
        state = self.state
        if not (server.auto_sleep_minutes and server.sleep and is_up):
            return
        if not state.runtime.enabled(key, "auto_sleep") or key in self.busy:
            return
        if state.keep_awake_left(key) > 0:
            return
        if now - state.sleeping_since.get(key, 0) < SLEEP_GRACE:
            return
        waker = state.wakers.get(key)
        if waker and (waker.waiting or waker._background):
            return
        idle = self.idle_for(key, now)
        if idle < server.auto_sleep_minutes * 60:
            return
        awake_dependents = [d for d in state.cfg.dependents_of(key) if up.get(d)]
        if awake_dependents:
            return  # e.g. the NAS stays up while the media server that needs it is awake
        reason = f"idle {round(idle / 60)} min"
        self.busy.add(key)

        def run() -> None:
            try:
                state.sleep_server(key, source="auto", reason=reason)
            finally:
                self.busy.discard(key)

        threading.Thread(target=run, daemon=True, name=f"sleep-{key}").start()

    def _awake_warning(self, key: str, server: Any, is_up: bool, now: float) -> None:
        hours = server.awake_warning_hours
        if not (hours and is_up):
            return
        since = self.awake_since.get(key)
        if not since or now - since < hours * 3600:
            return
        if now - self.warned_at.get(key, 0) < hours * 3600:
            return
        self.warned_at[key] = now
        awake_h = round((now - since) / 3600, 1)
        state = self.state
        if state.keep_awake_left(key) > 0:
            hint = "Keep-awake is active."
        elif server.auto_sleep_minutes and state.runtime.enabled(key, "auto_sleep"):
            hint = f"Last request {round(self.idle_for(key, now) / 60)} min ago."
        else:
            hint = "Nothing puts it to sleep automatically."
        LOG.warning("%s has been awake for %.1f h", server.name, awake_h)
        state.events.record_warning(key, f"awake {awake_h} h")
        state.notifier.notify("awake_long", server=server.name, hours=awake_h, hint=hint)
        state._emit("awake_long", key, hours=awake_h)

    def idle_for(self, key: str, now: float | None = None) -> float:
        """Seconds without a real request – counted from when it came up at the latest."""
        now = now or time.time()
        idle = self.state.idle_seconds(key)
        since = self.awake_since.get(key)
        return min(idle, now - since) if since else idle

    # -- for the dashboard ----------------------------------------------------- #
    def server_info(self, key: str) -> dict:
        state = self.state
        server = state.cfg.servers.get(key)
        since = self.awake_since.get(key)
        info: dict[str, Any] = {
            "awake_since": since,
            "idle_seconds": round(self.idle_for(key)),
            "keep_awake_until": state.runtime.keep_awake_until(key) if state.keep_awake_left(key) else None,
            "next_wake": self.next_wake.get(key) or None,
            "switches": {f: state.runtime.enabled(key, f) for f in state.runtime.FLAGS},
            "sleeping": key in self.busy or (time.time() - state.sleeping_since.get(key, 0) < SLEEP_GRACE),
        }
        if server and server.auto_sleep_minutes and since:
            info["sleep_in"] = max(0, round(server.auto_sleep_minutes * 60 - self.idle_for(key)))
        if server and server.awake_warning_hours and since:
            info["awake_too_long"] = time.time() - since >= server.awake_warning_hours * 3600
        return info


def next_point(points: tuple, now: float) -> float | None:
    """Wall-clock time of the next scheduled wake within 8 days."""
    lt = time.localtime(now)
    for day in range(8):
        base = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day, 0, 0, 0, 0, 0, -1))
        wday = time.localtime(base + 3600).tm_wday
        times = sorted(p.minute for p in points if wday in p.days)
        for minute in times:
            ts = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day, minute // 60, minute % 60, 0, 0, 0, -1))
            if ts > now:
                return ts
    return None
