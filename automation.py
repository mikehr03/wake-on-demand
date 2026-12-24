"""Background loop: power tracking, auto-sleep, scheduled wakes, "not sleeping" warnings,
energy sampling, presence, calendar, backup windows, busy checks and reports.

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

import busy as busy_mod
import power
import predict as predict_mod
import timeplan

if TYPE_CHECKING:  # pragma: no cover
    from app import State

LOG = logging.getLogger("wake-on-demand")
TICK = 30.0
# After a sleep command, ignore "still up" for this long (the OS needs a moment).
SLEEP_GRACE = 120.0
# After a busy check said "busy", try again after this long.
BUSY_RETRY = 300.0
CALENDAR_REFRESH = 300.0
MAINTENANCE_EVERY = 3600.0
# Longest gap between two energy samples that still counts (e.g. after a restart).
ENERGY_MAX_GAP = 120.0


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
        # PR4
        self.watts: dict[str, float] = {}          # last power reading per server
        self._energy_ts: dict[str, float] = {}
        self.holds: dict[str, list[dict]] = {}     # what keeps a server awake right now
        self.busy_reason: dict[str, str] = {}      # last busy-check result (while it blocks sleep)
        self.busy_until: dict[str, float] = {}
        self.home: bool | None = None              # presence: someone at home?
        self.home_names: list[str] = []
        self._cal: dict[str, tuple[float, list[dict]]] = {}   # server -> (fetched, events)
        self._cal_woken: set[str] = set()
        self._backup_active: dict[str, float] = {} # server -> when the current backup window started
        self._last_maint = 0.0
        # PR5
        self.price: float | None = None            # current dynamic price per kWh
        self.forecast_slots: list = []             # (start, end, price) from the price sensor's attributes
        state.jobs.forecast = lambda: self.forecast_slots
        self._battery_since: float | None = None
        self._ups_slept = False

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
        up = dict(up)
        with self._lock:
            since, self.last_tick = self.last_tick, now
        # A follower (primary: …) leaves sleeping, schedules, calendar, backups, presence,
        # UPS and reports to the primary, so nothing happens twice.
        follower = bool(cfg.primary)
        if not follower:
            self._presence(cfg, now, up)
            self._ups(cfg, now, up)
        self._read_price(cfg)
        for key, server in cfg.servers.items():
            if server.power_sensor:
                up[key] = self._sample_energy(key, server, up.get(key, False), now)
        if not follower:
            state.jobs.maybe_scheduled(since, now)
        for key, server in cfg.servers.items():
            is_up = up.get(key, False)
            self._track_power(key, is_up, now)
            if follower:
                self.holds[key] = []
                state.ledger.tick(key, is_up, False, now)
                continue
            self._scheduled_wake(key, server, since, now)
            self._prewake(key, server, is_up, now)
            holds: list[dict] = []
            self._calendar(key, server, is_up, now, holds)
            self._backup_window(key, server, is_up, now, holds)
            for job in state.jobs.running_on(key):
                holds.append({"type": "job", "reason": f"job {cfg.jobs[job].name}"})
            self.holds[key] = holds
            state.ledger.tick(key, is_up, bool(holds) or state.keep_awake_left(key) > 0, now)
            self._auto_sleep(key, server, is_up, up, now)
            self._awake_warning(key, server, is_up, now)
        state.ledger.forget(set(cfg.servers))
        for gone in set(self.up) - set(cfg.servers):
            self.up.pop(gone, None)
            self.awake_since.pop(gone, None)
            self.holds.pop(gone, None)
        self._maintenance(cfg, now)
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

    def _prewake(self, key: str, server: Any, is_up: bool, now: float) -> None:
        """Predict: wake shortly before the time the server is usually needed."""
        p = server.predict
        if not p or not p.prewake:
            return
        state = self.state
        info = state.prediction(key, now)
        at = (info or {}).get("next_use")
        if not at or not at - p.lead_minutes * 60 <= now < at + 300:
            return
        done = f"predict:{key}"
        slot = str(round(at))
        if state.events.kv_get(done) == slot:
            return
        state.events.kv_set(done, slot)
        if is_up:
            state.note_activity(key)   # already up: keep it until the usual time
            return
        if not state.runtime.enabled(key, "wake_schedule") or state.quiet_now(server) or state.on_battery:
            return
        LOG.info("Predicted use of %s at %s (%d %% of the weeks) – waking now", server.name,
                 time.strftime("%H:%M", time.localtime(at)), round(100 * (info.get("next_share") or 0)))
        state.note_activity(key)
        state.wake_server(key, source="prediction")

    def _auto_sleep(self, key: str, server: Any, is_up: bool, up: dict[str, bool], now: float) -> None:
        state = self.state
        if not (server.auto_sleep_minutes and server.sleep and is_up):
            return
        if not state.runtime.enabled(key, "auto_sleep") or key in self.busy:
            return
        if state.keep_awake_left(key) > 0 or self.holds.get(key):
            return
        if now - state.sleeping_since.get(key, 0) < SLEEP_GRACE:
            return
        waker = state.wakers.get(key)
        if waker and (waker.waiting or waker._background):
            return
        idle = self.idle_for(key, now)
        if idle < self.idle_limit(server):
            return
        awake_dependents = [d for d in state.cfg.dependents_of(key) if up.get(d)]
        if awake_dependents:
            return  # e.g. the NAS stays up while the media server that needs it is awake
        if now < self.busy_until.get(key, 0):
            return
        reason = f"idle {round(idle / 60)} min" + (", nobody home" if self.home is False else "") + (
            ", usually not needed now" if self.early_sleep(server) else "")
        self.start_sleep(key, server, "auto", reason, now)

    def start_sleep(self, key: str, server: Any, source: str, reason: str, now: float) -> None:
        """Sleep in a thread, after the busy checks (which may take a few seconds)."""
        state = self.state
        self.busy.add(key)

        def run() -> None:
            try:
                if server.busy_checks:
                    why = busy_mod.busy_reason(server, state.cfg.homeassistant)
                    if why:
                        if self.busy_reason.get(key) != why:
                            LOG.info("Not putting %s to sleep: %s", server.name, why)
                            state._emit("busy", key, reason=why)
                        self.busy_reason[key] = why
                        self.busy_until[key] = time.time() + BUSY_RETRY
                        return
                self.busy_reason.pop(key, None)
                self.busy_until.pop(key, None)
                state.sleep_server(key, source=source, reason=reason)
            finally:
                self.busy.discard(key)

        threading.Thread(target=run, daemon=True, name=f"sleep-{key}").start()

    def idle_limit(self, server: Any) -> float:
        limit = server.auto_sleep_minutes * 60
        p = self.state.cfg.presence
        if p and p.away_idle_minutes and self.home is False:
            limit = min(limit, p.away_idle_minutes * 60)
        if self.early_sleep(server) and server.predict.early_sleep_minutes * 60 < limit:
            limit = server.predict.early_sleep_minutes * 60
        return limit

    def early_sleep(self, server: Any) -> bool:
        """Prediction: the server is usually not needed now and in the next hours."""
        pred = getattr(server, "predict", None)
        if not pred or not pred.early_sleep_minutes:
            return False
        model = self.state.prediction_model(server.key)
        return model is not None and predict_mod.quiet_ahead(model, time.time(), low_share=pred.low_share)

    # -- energy (Home Assistant power sensor) ---------------------------------- #
    def _sample_energy(self, key: str, server: Any, is_up: bool, now: float) -> bool:
        """Read the power sensor, add the energy since the last sample. Returns the awake state."""
        try:
            watts = power.ha_number(self.state.cfg.homeassistant, server.power_sensor)
        except Exception as err:  # noqa: BLE001
            LOG.debug("Power sensor %s: %s", server.power_sensor, err)
            watts = None
        if watts is None:
            self.watts.pop(key, None)
            self._energy_ts.pop(key, None)
            return is_up
        self.watts[key] = watts
        awake = is_up or bool(server.awake_above_watts and watts > server.awake_above_watts)
        last = self._energy_ts.get(key)
        self._energy_ts[key] = now
        if last is not None and now > last:
            secs = min(now - last, ENERGY_MAX_GAP)
            price = self.price if self.state.cfg.price_sensor else None
            self.state.events.add_energy(key, watts, secs, awake, now, price=price)
            self.state.ledger.energy(key, watts * secs / 3600, price)
        return awake

    # -- dynamic price (Tibber, aWATTar, Nordpool … in Home Assistant) ----------- #
    def _read_price(self, cfg: Any) -> None:
        if not cfg.price_sensor:
            self.price = None
            self.forecast_slots = []
            return
        try:
            st = power.ha_state(cfg.homeassistant, cfg.price_sensor)
            value = float(st.get("state"))
        except Exception as err:  # noqa: BLE001 - keep the last price
            LOG.debug("Price sensor %s: %s", cfg.price_sensor, err)
            return
        unit = str((st.get("attributes") or {}).get("unit_of_measurement") or "").lower()
        scale = 0.01 if unit.startswith(("ct", "cent", "c/")) else 1.0   # ct/kWh -> €/kWh
        self.price = value * scale
        import prices
        try:
            self.forecast_slots = [(a, b, p * scale) for a, b, p in prices.forecast(st)]
        except Exception as err:  # noqa: BLE001 - a strange attribute must not stop the loop
            LOG.debug("Price forecast of %s: %s", cfg.price_sensor, err)
            self.forecast_slots = []

    # -- UPS: on battery -> sleep the servers, no wakes ------------------------------ #
    def _ups(self, cfg: Any, now: float, up: dict[str, bool]) -> None:
        ups = cfg.ups
        if not ups:
            self.state.on_battery = False
            self._battery_since = None
            return
        try:
            value = str(power.ha_state(cfg.homeassistant, ups.entity_id).get("state", ""))
        except Exception as err:  # noqa: BLE001 - HA down: keep the last state
            LOG.debug("UPS %s: %s", ups.entity_id, err)
            return
        on_battery = value == ups.state or (ups.state and value.split()[:1] == [ups.state])
        if not on_battery:
            if self.state.on_battery:
                LOG.info("UPS: power is back")
                self.state._emit("ups", "", on_battery=False)
            self.state.on_battery, self._battery_since, self._ups_slept = False, None, False
            return
        if self._battery_since is None:
            self._battery_since = now
            self.state.on_battery = True
            LOG.warning("UPS: running on battery – no wakes until power is back")
            self.state.events.record_warning("", "UPS on battery")
            self.state.notifier.notify("ups", state=value)
            self.state._emit("ups", "", on_battery=True)
        if self._ups_slept or now - self._battery_since < ups.delay_minutes * 60:
            return
        self._ups_slept = True
        for key in ups.servers or [k for k, s in cfg.servers.items() if s.sleep]:
            server = cfg.servers.get(key)
            if server and server.sleep and up.get(key) and key not in self.busy:
                LOG.warning("UPS: putting %s to sleep", server.name)
                self.busy.add(key)

                def run(key: str = key) -> None:
                    try:
                        self.state.sleep_server(key, source="ups", reason="on battery")
                    finally:
                        self.busy.discard(key)

                threading.Thread(target=run, daemon=True, name=f"ups-sleep-{key}").start()

    # -- presence ------------------------------------------------------------- #
    def _presence(self, cfg: Any, now: float, up: dict[str, bool]) -> None:
        p = cfg.presence
        if not p:
            self.home = None
            return
        names, ok = [], False
        for ent in p.entities:
            try:
                st = power.ha_state(cfg.homeassistant, ent)
            except Exception as err:  # noqa: BLE001
                LOG.debug("Presence %s: %s", ent, err)
                continue
            ok = True
            if str(st.get("state")) == "home":
                names.append((st.get("attributes") or {}).get("friendly_name") or ent)
        if not ok:
            return  # HA unreachable: keep the last known state
        home = bool(names)
        before, self.home, self.home_names = self.home, home, names
        if before is False and home:
            LOG.info("%s came home", ", ".join(names))
            self.state._emit("presence", "", home=True)
            for key in p.wake_on_arrival:
                if key in cfg.servers and not up.get(key):
                    self.state.note_activity(key)
                    self.state.wake_server(key, source="presence")
        elif before is True and not home:
            LOG.info("Nobody is home any more")
            self.state._emit("presence", "", home=False)

    # -- Home Assistant calendar ------------------------------------------------ #
    def _calendar(self, key: str, server: Any, is_up: bool, now: float, holds: list) -> None:
        cal = server.calendar
        if not cal:
            self._cal.pop(key, None)
            return
        fetched, events = self._cal.get(key, (0.0, []))
        if now - fetched >= CALENDAR_REFRESH or now < fetched:
            try:
                events = power.ha_calendar(self.state.cfg.homeassistant, cal.entity_id, now - 3600, now + 86400)
                if cal.match:
                    events = [e for e in events if cal.match.lower() in (e.get("summary") or "").lower()]
                self._cal[key] = (now, events)
            except Exception as err:  # noqa: BLE001
                LOG.warning("Calendar %s for %s: %s", cal.entity_id, server.name, err)
                self._cal[key] = (now, events)
        for ev in events:
            start, end = ev.get("start") or 0, ev.get("end") or 0
            if not (start - cal.before_minutes * 60 <= now < end):
                continue
            holds.append({"type": "calendar", "reason": ev.get("summary") or "calendar", "until": end})
            uid = f"{key}|{ev.get('uid') or ev.get('summary')}|{start}"
            if uid in self._cal_woken:
                continue
            self._cal_woken.add(uid)
            if len(self._cal_woken) > 500:
                self._cal_woken = set(list(self._cal_woken)[-200:])
            if not is_up:
                LOG.info("Calendar: waking %s for '%s'", server.name, ev.get("summary"))
                self.state.note_activity(key)
                self.state.wake_server(key, source="calendar")

    # -- backup windows ---------------------------------------------------------- #
    def _backup_window(self, key: str, server: Any, is_up: bool, now: float, holds: list) -> None:
        if not server.backup_windows:
            self._backup_active.pop(key, None)
            return
        active = timeplan.in_any(server.backup_windows, time.localtime(now))
        started = self._backup_active.get(key)
        if active:
            if started is None:
                self._backup_active[key] = now
                LOG.info("Backup window of %s starts", server.name)
                if not is_up:
                    self.state.wake_server(key, source="backup")
            holds.append({"type": "backup", "reason": "backup window",
                          "until": window_end(server.backup_windows, now)})
            return
        if started is None:
            return
        self._backup_active.pop(key, None)
        LOG.info("Backup window of %s is over", server.name)
        # Nobody used it during the window: put it back to sleep right away (busy checks still apply).
        if (is_up and server.sleep and self.state.runtime.enabled(key, "auto_sleep")
                and self.state.keep_awake_left(key) <= 0 and self.idle_for(key, now) >= now - started - 60
                and key not in self.busy):
            self.start_sleep(key, server, "backup", "backup window over", now)

    # -- housekeeping and reports --------------------------------------------------- #
    def _maintenance(self, cfg: Any, now: float) -> None:
        if now - self._last_maint >= MAINTENANCE_EVERY:
            self._last_maint = now
            try:
                self.state.events.rollup(now)
                self.state.events.prune()
            except Exception:  # noqa: BLE001
                LOG.exception("History maintenance failed")
        if cfg.update_check:
            import updates
            updates.maybe_check(self.state.events, now)
        if cfg.primary:
            return
        rep = cfg.reports
        if not (rep.weekly or rep.monthly):
            return
        lt = time.localtime(now)
        if lt.tm_hour * 60 + lt.tm_min < rep.time:
            return
        today = time.strftime("%Y-%m-%d", lt)
        ev = self.state.events
        if rep.weekly and lt.tm_wday == rep.weekday and ev.kv_get("report:weekly") != today:
            ev.kv_set("report:weekly", today)
            self.send_report("week", 7, now)
        if rep.monthly and lt.tm_mday == 1 and ev.kv_get("report:monthly") != today:
            ev.kv_set("report:monthly", today)
            prev_month_days = time.localtime(now - 86400).tm_mday
            self.send_report("month", prev_month_days, now)

    def send_report(self, period: str, days: int, now: float | None = None) -> dict:
        rep = build_report(self.state, period, days, now)
        self.state.notifier.notify("report", **rep)
        self.state._emit("report", "", **rep)
        return rep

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
        state.notifier.notify("awake_long", server=server.name, hours=awake_h, hint=hint, server_key=server.key,
                              can_sleep=bool(server.sleep))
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
            "holds": self.holds.get(key, []),
            "busy_reason": self.busy_reason.get(key) if time.time() < self.busy_until.get(key, 0) else None,
            "watts": self.watts.get(key),
        }
        if server and server.power_sensor:
            kwh, cost = state.events.energy_today_full(key)
            info["energy_today_kwh"] = kwh
            if state.cfg.price_per_kwh or state.cfg.price_sensor:
                info["cost_today"] = cost
        if server and server.auto_sleep_minutes and since and not info["holds"]:
            info["sleep_in"] = max(0, round(self.idle_limit(server) - self.idle_for(key)))
        if server and server.awake_warning_hours and since:
            info["awake_too_long"] = time.time() - since >= server.awake_warning_hours * 3600
        return info


REPORT_EN = {"wakes": "wakes", "timeouts": "timeouts", "awake": "awake", "energy": "Energy", "saved": "saved",
             "top": "Most wakes", "week": "week", "month": "month",
             "false": "False wakes (nobody used the server)"}
REPORT_DE = {"wakes": "Weckungen", "timeouts": "Timeouts", "awake": "wach", "energy": "Strom", "saved": "gespart",
             "top": "Weckt am meisten", "week": "Woche", "month": "Monat",
             "false": "Fehlwecker (danach nicht genutzt)"}


def window_end(windows: tuple, now: float) -> float | None:
    """When the active window (of a list) ends – the next minute that is outside all of them."""
    t = now - now % 60 + 60
    for _ in range(2 * 24 * 60):
        if not timeplan.in_any(windows, time.localtime(t)):
            return t
        t += 60
    return None


def build_report(state: "State", period: str, days: int, now: float | None = None, lang: str | None = None) -> dict:
    """Summary of the last `days` full days (yesterday back), for notifications and the dashboard."""
    now = now or time.time()
    cfg = state.cfg
    de = (lang or getattr(cfg.notifications, "language", "en")) == "de"
    t = REPORT_DE if de else REPORT_EN
    data = state.events.charts(days + 1, now)
    n = len(data["days"]) - 1                 # leave out today
    lines, totals = [], {"wakes": 0, "timeouts": 0, "kwh": 0.0, "saved_kwh": 0.0, "cost": 0.0, "saved_cost": 0.0}
    energy = state.events.energy_days(data["days"][:n])
    for key, v in data["servers"].items():
        name = cfg.servers[key].name if key in cfg.servers else key
        ok, to = sum(v["wakes_ok"][:n]), sum(v["wakes_timeout"][:n])
        awake = sum(v["awake_hours"][:n])
        boots = [b for b in v["boot_avg"][:n] if b is not None]
        e = energy.get(key) or {}
        line = f"{name}: {ok} {t['wakes']}" + (f" ({to} {t['timeouts']})" if to else "") + \
            f", {t['awake']} {awake:.1f} h"
        if boots:
            line += f", Boot Ø {sum(boots) / len(boots):.0f} s"
        if e.get("total_kwh") is not None:
            line += f", {e['total_kwh']:.2f} kWh"
            totals["kwh"] += e["total_kwh"]
            totals["saved_kwh"] += e.get("saved_kwh") or 0
            totals["cost"] += e.get("total_cost") or 0
            totals["saved_cost"] += e.get("saved_cost") or 0
        lines.append(line)
        totals["wakes"] += ok
        totals["timeouts"] += to
    if totals["kwh"] and (cfg.price_per_kwh or cfg.price_sensor):
        lines.append(f"{t['energy']} {totals['kwh']:.2f} kWh = {totals['cost']:.2f} {cfg.currency}"
                     + (f", {t['saved']} ≈ {totals['saved_cost']:.2f} {cfg.currency}"
                        if totals["saved_kwh"] > 0 else ""))
    start = time.mktime(time.strptime(data["days"][0], "%Y-%m-%d"))
    end = time.mktime(time.strptime(data["days"][n], "%Y-%m-%d")) if n else start
    false = [r for r in state.events.ledger(days + 2, now, limit=100000)
             if r["verdict"] == "false" and start <= r["ts"] < end]
    if false:
        wh = sum(r["wh"] or 0 for r in false)
        lines.append(f"{t['false']}: {len(false)}" + (f", {wh / 1000:.2f} kWh" if wh else ""))
    top = state.events.top_clients(days, now, limit=1)
    if top:
        lines.append(f"{t['top']}: {top[0]['app'] or top[0]['client'] or '?'} ({top[0]['count']}×)")
    return {"period": t[period], "days": n, "from": data["days"][0], "to": data["days"][n - 1] if n else "",
            "wakes": totals["wakes"], "timeouts": totals["timeouts"], "kwh": round(totals["kwh"], 2),
            "saved_kwh": round(totals["saved_kwh"], 2), "false_wakes": len(false), "summary": "\n".join(lines) or "–"}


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
