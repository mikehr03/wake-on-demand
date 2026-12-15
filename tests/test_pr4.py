"""PR 4: busy checks, energy, rollups, reports, clients, slow boots, export, metrics,
calendar, presence, backup windows, relay, roles and config versions."""

import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import yaml

import app as wake
import automation as automation_mod
import busy
import dashboard
import history
import mqtt_ha
import power
from history import EventStore
from test_dashboard import H, login
from test_pr3 import SSH_SLEEP, base_raw, make_app, slept  # noqa: F401 - fixture
from test_qol import Sink, sink, wait_for  # noqa: F401 - fixture


# -- a tiny fake Home Assistant / Jellyfin ------------------------------------- #
class Fake(BaseHTTPRequestHandler):
    routes: dict = {}
    seen: list = []

    def _reply(self):
        path = self.path.split("?", 1)[0]
        Fake.seen.append((self.command, self.path, dict(self.headers)))
        body = Fake.routes.get(urllib.parse.unquote(path))
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        data = json.dumps(body() if callable(body) else body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _reply

    def log_message(self, *a):
        pass


@pytest.fixture
def fake():
    Fake.routes, Fake.seen = {}, []
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def ha_app(tmp_path, url, extra=None, **server):
    """make_app plus a Home Assistant config pointing at the fake server."""
    app = make_app(tmp_path)
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["servers"]["big"].update(server)
    raw["homeassistant"] = {"url": url, "token": "t"}
    raw.update(extra or {})
    path.write_text(yaml.safe_dump(raw))
    app.config["STATE"].apply(wake.load_config(path))
    return app


def idle(state, auto, key, now):
    auto.awake_since[key] = state.started = now - 3600
    state.activity[key] = now - 3600


# -- config ----------------------------------------------------------------- #
def test_pr4_options_parse():
    raw = base_raw(power_sensor="sensor.big_power", awake_above_watts=25,
                   calendar={"entity_id": "calendar.kino", "before_minutes": 15, "match": "Film"},
                   backup_windows=["sun 03:00-05:00"], wake_relay={"url": "http://10.0.20.5:8080/", "token": "x"},
                   busy_checks=[{"type": "jellyfin", "url": "http://jf:8096", "api_key": "k"},
                                {"type": "command", "command": "pgrep rsync"},
                                {"type": "homeassistant", "entity_id": "binary_sensor.backup"}],
                   sleep=SSH_SLEEP)
    raw["homeassistant"] = {"url": "http://ha:8123", "token": "t"}
    raw["energy"] = {"price_per_kwh": 0.32}
    raw["presence"] = {"entities": ["person.mike"], "away_idle_minutes": 10, "wake_on_arrival": ["big"]}
    raw["reports"] = {"weekly": True, "time": "07:30", "weekday": "so"}
    raw["boot_warning"] = {"factor": 2}
    cfg = wake.parse_config(raw)
    s = cfg.servers["big"]
    assert s.power_sensor == "sensor.big_power" and s.awake_above_watts == 25
    assert s.calendar == wake.CalendarConfig("calendar.kino", 15, "Film")
    assert [str(w) for w in s.backup_windows] == ["sun 03:00-05:00"]
    assert s.wake_relay == power.RelayConfig("http://10.0.20.5:8080", "x")
    assert [c.type for c in s.busy_checks] == ["jellyfin", "command", "homeassistant"]
    assert cfg.price_per_kwh == 0.32 and cfg.currency == "€" and cfg.boot_warning_factor == 2
    assert cfg.presence.entities == ("person.mike",) and cfg.presence.wake_on_arrival == ("big",)
    assert cfg.reports.weekly and cfg.reports.time == 450 and cfg.reports.weekday == 6


@pytest.mark.parametrize("server,top,msg", [
    ({"power_sensor": "sensor.x"}, {}, "Home Assistant"),
    ({"calendar": "kino"}, {"homeassistant": {"url": "http://h", "token": "t"}}, "calendar entity"),
    ({"busy_checks": [{"type": "plex"}]}, {}, "type must be one of"),
    ({"busy_checks": [{"type": "jellyfin", "url": "jf"}]}, {}, "Jellyfin needs"),
    ({"wake_relay": "ftp://x"}, {}, "http://"),
    ({"backup_windows": "sunday"}, {}, "backup_windows"),
    ({}, {"presence": {"entities": ["person.a"]}}, "Home Assistant"),
    ({}, {"homeassistant": {"url": "http://h", "token": "t"},
          "presence": {"entities": ["person.a"], "wake_on_arrival": ["nope"]}}, "unknown server"),
    ({}, {"boot_warning": {"factor": 1.1}}, "at least 1.2"),
    ({}, {"reports": {"weekly": True, "weekday": "mon-fri"}}, "one day"),
])
def test_pr4_option_errors(server, top, msg):
    with pytest.raises(wake.ConfigError, match=msg):
        wake.parse_config({**base_raw(**server), **top})


# -- busy checks -------------------------------------------------------------- #
def test_jellyfin_busy_check(fake):
    check = busy.parse_busy([{"type": "jellyfin", "url": fake, "api_key": "k"}], "b")[0]
    Fake.routes = {"/Sessions": [{"UserName": "anna", "NowPlayingItem": {"Name": "Dune"}}], "/ScheduledTasks": []}
    assert busy.run_check(check, None, power.HAConfig()) == "Jellyfin: anna is watching Dune"
    assert Fake.seen[0][2]["X-Emby-Token"] == "k"
    Fake.routes = {"/Sessions": [{"NowPlayingItem": None}],
                   "/ScheduledTasks": [{"Name": "Scan Media Library", "State": "Running"}, {"Name": "x", "State": "Idle"}]}
    assert busy.run_check(check, None, power.HAConfig()) == "Jellyfin task running: Scan Media Library"
    Fake.routes = {"/Sessions": [{"NowPlayingItem": {"Name": "x"}, "PlayState": {"IsPaused": True}}],
                   "/ScheduledTasks": []}
    paused = busy.BusyCheck("jellyfin", url=fake, api_key="k", include_paused=False)
    assert busy.run_check(paused, None, power.HAConfig()) is None
    Fake.routes = {}
    assert "check failed" in busy.run_check(check, None, power.HAConfig())   # errors count as busy


def test_ha_busy_check(fake):
    ha = power.HAConfig(fake, "t")
    check = busy.parse_busy([{"type": "homeassistant", "entity_id": "binary_sensor.backup"}], "b")[0]
    Fake.routes = {"/api/states/binary_sensor.backup": {"state": "on"}}
    assert busy.run_check(check, None, ha) == "binary_sensor.backup is on"
    Fake.routes = {"/api/states/binary_sensor.backup": {"state": "off"}}
    assert busy.run_check(check, None, ha) is None


def test_busy_check_postpones_auto_sleep(tmp_path, fake, slept, monkeypatch):
    app = ha_app(tmp_path, fake, sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 1},
                 busy_checks=[{"type": "homeassistant", "entity_id": "binary_sensor.backup"}])
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    Fake.routes = {"/api/states/binary_sensor.backup": {"state": "on"}}
    now = time.time()
    auto.tick(now, up={"big": True})
    idle(state, auto, "big", now)
    auto.tick(now + 1, up={"big": True})
    assert wait_for(lambda: "big" in auto.busy_reason)
    assert slept == [] and auto.server_info("big")["busy_reason"] == "binary_sensor.backup is on"
    auto.tick(now + 60, up={"big": True})          # within the retry pause: not asked again
    time.sleep(0.2)
    assert sum(1 for m, p, _ in Fake.seen if "backup" in p) == 1
    Fake.routes = {"/api/states/binary_sensor.backup": {"state": "off"}}
    auto.busy_until["big"] = 0
    auto.tick(now + 400, up={"big": True})
    assert wait_for(lambda: slept == ["127.0.0.1"])
    assert "big" not in auto.busy_reason


# -- energy ------------------------------------------------------------------- #
def test_energy_sampling_and_savings(tmp_path, fake):
    app = ha_app(tmp_path, fake, {"energy": {"price_per_kwh": 0.5}},
                 power_sensor="sensor.big_power", awake_above_watts=20)
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    watts = {"v": 100.0}
    Fake.routes = {"/api/states/sensor.big_power": lambda: {"state": str(watts["v"]),
                                                            "attributes": {"unit_of_measurement": "W"}}}
    t0 = time.time() - 3600
    auto.tick(t0, up={"big": False})               # first sample only remembers the time
    for i in range(1, 31):                         # 30 min awake at 100 W (ports closed, watts say awake)
        auto.tick(t0 + i * 60, up={"big": False})
    assert auto.up["big"] is True                  # counted as awake by watts
    watts["v"] = 2.0
    for i in range(31, 61):                        # 30 min asleep at 2 W
        auto.tick(t0 + i * 60, up={"big": False})
    assert auto.up["big"] is False
    day = time.strftime("%Y-%m-%d", time.localtime(t0 + 1800))
    e = state.events.energy_days([day, time.strftime("%Y-%m-%d")])["big"]
    assert e["total_kwh"] == pytest.approx(0.051, abs=0.002)
    assert e["avg_awake_w"] == pytest.approx(100, abs=1)
    assert e["always_on_kwh"] == pytest.approx(0.1, abs=0.003) and e["saved_kwh"] > 0.04
    info = auto.server_info("big")
    assert info["watts"] == 2.0 and "cost_today" in info
    # a long gap (restart) counts at most ENERGY_MAX_GAP
    before = state.events.energy_today("big")
    auto.tick(t0 + 60 * 60 + 3600, up={"big": False})
    assert state.events.energy_today("big") - before <= 2.0 * 120 / 3600 / 1000 + 1e-6


def test_kw_sensor_is_converted(fake):
    Fake.routes = {"/api/states/sensor.p": {"state": "0.25", "attributes": {"unit_of_measurement": "kW"}}}
    assert power.ha_number(power.HAConfig(fake, "t"), "sensor.p") == 250
    Fake.routes = {"/api/states/sensor.p": {"state": "unavailable"}}
    assert power.ha_number(power.HAConfig(fake, "t"), "sensor.p") is None


# -- daily rollups -------------------------------------------------------------- #
def _wake(store, server, ts, secs=40.0, status="ok"):
    eid = store._insert(kind="wake", status="waking", server=server, service="jf", source="request",
                        client="192.168.7.20", user_agent="Jellyfin-Android/2.6", ts=ts)
    store.finish_wake(eid, status == "ok", secs)
    with store._lock:
        store._db.execute("UPDATE events SET ts = ?, last_ts = ? WHERE id = ?", (ts, ts, eid))
    return eid


def test_rollup_keeps_statistics_after_prune(tmp_path):
    store = EventStore(str(tmp_path / "h.db"))
    now = time.time()
    for d in (20, 10, 3):
        _wake(store, "big", now - d * 86400, 30 + d)
    before = store.charts(30, now)
    assert sum(before["servers"]["big"]["wakes_ok"]) == 3
    assert store.rollup(now) > 0
    store.set_retention(history.HistoryConfig(retention_days=5))   # raw events older than 5 days go
    assert store.info()["rows"] == 1
    store.rollup(now)                                              # must not drop the older daily rows
    after = store.charts(30, now)
    assert sum(after["servers"]["big"]["wakes_ok"]) == 3
    i = after["days"].index(time.strftime("%Y-%m-%d", time.localtime(now - 20 * 86400)))
    assert after["servers"]["big"]["boot_avg"][i] == 50
    rows = store.export_daily()
    assert len(rows) >= 3 and rows[0][1] == "big"


# -- clients, boot median, slow boot ------------------------------------------------- #
def test_top_clients_and_app_names(tmp_path):
    store = EventStore(":memory:")
    now = time.time()
    for i in range(3):
        _wake(store, "big", now - i * 100)
    top = store.top_clients(7, now)
    assert top[0]["app"] == "Jellyfin Android" and top[0]["count"] == 3 and top[0]["client"] == "192.168.7.20"
    assert history.ua_family("Mozilla/5.0 (X11) Firefox/120") == "Firefox"
    assert history.ua_family("Infuse-Direct/7.6") == "Infuse"


def test_slow_boot_warning(tmp_path, sink):  # noqa: F811
    app = make_app(tmp_path)
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["boot_warning"] = {"factor": 2}
    raw["notifications"] = {"targets": [{"type": "webhook", "url": sink}]}
    state = app.config["STATE"]
    state.apply(wake.parse_config(raw))
    svc = state.cfg.services["jf"]
    now = time.time()
    for i in range(6):
        _wake(state.events, "big", now - 1000 + i, 40)
    eid = state.events.start_wake(svc, source="dashboard")
    state.finish_wake(svc, eid, True, 50)                  # normal
    assert not state.events.recent(kind="warning")
    eid = state.events.start_wake(svc, source="dashboard")
    state.finish_wake(svc, eid, True, 130)                 # > 2 × 40 s and > 15 s more
    w = state.events.recent(kind="warning")
    assert w and "slow boot 130" in w[0]["reason"]
    assert wait_for(lambda: any(json.loads(b)["event"] == "slow_boot" for _p, _h, b in Sink.received))


# -- reports ----------------------------------------------------------------------- #
def test_weekly_report_is_sent_once(tmp_path, sink):  # noqa: F811
    app = make_app(tmp_path)
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    raw["reports"] = {"weekly": True, "weekday": "mon", "time": "08:00"}
    raw["notifications"] = {"on_report": True, "language": "de", "targets": [{"type": "webhook", "url": sink}]}
    state = app.config["STATE"]
    state.apply(wake.parse_config(raw))
    auto = app.config["AUTOMATION"]
    monday_0801 = time.mktime((2026, 12, 14, 8, 1, 0, 0, 0, -1))
    _wake(state.events, "big", monday_0801 - 2 * 86400)
    auto._last_maint = monday_0801            # skip maintenance here
    auto.tick(monday_0801 - 120, up={})      # 07:59: not yet
    auto.tick(monday_0801, up={})
    auto.tick(monday_0801 + 30, up={})
    assert wait_for(lambda: len(Sink.received) == 1)
    time.sleep(0.2)
    assert len(Sink.received) == 1
    body = json.loads(Sink.received[0][2])
    assert body["event"] == "report" and body["period"] == "Woche" and body["wakes"] == 1
    assert "big: 1 Weckungen" in body["message"] and "Jellyfin Android" in body["message"]


# -- calendar, presence, backup windows ---------------------------------------------- #
def test_calendar_wakes_before_event_and_holds(tmp_path, fake, slept):
    app = ha_app(tmp_path, fake, calendar={"entity_id": "calendar.kino", "before_minutes": 15, "match": "film"},
                 sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 1})
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    woke = []
    state.wake_server = lambda key, **kw: woke.append((key, kw["source"]))
    now = time.time()
    iso = lambda ts: time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts))  # noqa: E731
    Fake.routes = {"/api/calendars/calendar.kino": [
        {"summary": "Filmabend", "uid": "1", "start": {"dateTime": iso(now + 600)}, "end": {"dateTime": iso(now + 7800)}},
        {"summary": "Zahnarzt", "uid": "2", "start": {"dateTime": iso(now)}, "end": {"dateTime": iso(now + 3600)}}]}
    auto.tick(now, up={"big": False})
    assert woke == [("big", "calendar")]                   # 10 min before, within 15
    assert auto.holds["big"][0]["reason"] == "Filmabend"
    auto.tick(now + 30, up={"big": True})
    assert woke == [("big", "calendar")]                   # once per event
    idle(state, auto, "big", now)
    auto.tick(now + 60, up={"big": True})
    time.sleep(0.2)
    assert slept == []                                     # held until the event ends
    assert "sleep_in" not in auto.server_info("big")
    assert sum(1 for m, p, _ in Fake.seen if "calendars" in p) == 1   # cached between refreshes
    auto.tick(now + 7900, up={"big": True})
    assert wait_for(lambda: slept == ["127.0.0.1"])


def test_presence_shortens_idle_and_wakes_on_arrival(tmp_path, fake, slept):
    app = ha_app(tmp_path, fake, {"presence": {"entities": ["person.mike"], "away_idle_minutes": 5,
                                               "wake_on_arrival": ["big"]}},
                 sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 60})
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    where = {"v": "home"}
    Fake.routes = {"/api/states/person.mike": lambda: {"state": where["v"], "attributes": {"friendly_name": "Mike"}}}
    now = time.time()
    auto.tick(now, up={"big": True})
    assert auto.home is True and auto.home_names == ["Mike"]
    auto.awake_since["big"] = state.started = now - 3600
    state.activity["big"] = time.time() - 10 * 60          # idle 10 min: fine while someone is home
    auto.tick(now + 1, up={"big": True})
    time.sleep(0.2)
    assert slept == []
    where["v"] = "not_home"
    auto.tick(now + 2, up={"big": True})
    assert auto.home is False
    assert wait_for(lambda: slept == ["127.0.0.1"])
    assert wait_for(lambda: state.events.recent(kind="sleep"))
    assert "nobody home" in state.events.recent(kind="sleep")[0]["reason"]
    woke = []
    state.wake_server = lambda key, **kw: woke.append((key, kw["source"]))
    where["v"] = "home"
    auto.tick(now + 300, up={"big": False})
    assert woke == [("big", "presence")]


def test_backup_window_wakes_holds_and_sleeps_after(tmp_path, slept):
    app = make_app(tmp_path, backup_windows=["sun 03:00-05:00"], sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 600})
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    woke = []
    state.wake_server = lambda key, **kw: woke.append((key, kw["source"]))
    sun_0300 = time.mktime((2026, 12, 20, 3, 0, 10, 0, 0, -1))
    auto._last_maint = sun_0300 + 99999
    auto.tick(sun_0300 - 60, up={"big": False})
    auto.tick(sun_0300, up={"big": False})
    assert woke == [("big", "backup")]
    h = auto.holds["big"][0]
    assert h["type"] == "backup" and time.localtime(h["until"]).tm_hour == 5
    auto.tick(sun_0300 + 3600, up={"big": True})
    assert slept == []
    auto.awake_since["big"] = sun_0300
    state.started = state.activity["big"] = 0
    state.idle_seconds = lambda key: 999999                 # nobody used it
    auto.tick(sun_0300 + 2 * 3600 + 60, up={"big": True})
    assert wait_for(lambda: slept == ["127.0.0.1"])
    assert wait_for(lambda: state.events.recent(kind="sleep"))
    assert state.events.recent(kind="sleep")[0]["source"] == "backup"


def test_window_end():
    import timeplan
    w = timeplan.parse_windows("22:00-02:00", "b")
    t = time.mktime((2026, 12, 15, 23, 30, 0, 0, 0, -1))
    end = time.localtime(automation_mod.window_end(w, t))
    assert (end.tm_mday, end.tm_hour, end.tm_min) == (16, 2, 0)


# -- relay ------------------------------------------------------------------------ #
def test_relay_endpoint_and_client(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({**base_raw(), "api_token": "secret"}))
    app = wake.create_app(wake.load_config(path), config_path=path, data_dir=tmp_path, background=False)
    sent = []
    monkeypatch.setattr(wake.Waker, "send_magic_packets", lambda self: sent.append(
        (self.server.mac, self.server.broadcast, self.server.wake_packets)))
    c = app.test_client()
    body = {"mac": "AA-BB-CC-DD-EE-01", "broadcast": "10.0.30.255", "packets": 50}
    assert c.post("/relay/wake", json=body).status_code == 401
    assert c.post("/relay/wake", json={"mac": "nope"}, headers={"X-Wake-Token": "secret"}).status_code == 400
    r = c.post("/relay/wake", json=body, headers={"X-Wake-Token": "secret"})
    assert r.status_code == 200 and sent == [("AA-BB-CC-DD-EE-01", "10.0.30.255", 10)]

    open_path = tmp_path / "open.yaml"
    open_path.write_text(yaml.safe_dump(base_raw()))
    app2 = wake.create_app(wake.load_config(open_path), config_path=open_path, data_dir=tmp_path / "o",
                           background=False)
    assert app2.test_client().post("/relay/wake", json=body).status_code == 403   # never without a token


def test_send_wake_uses_relay(sink):  # noqa: F811
    cfg = wake.parse_config(base_raw(wake_relay={"url": sink, "token": "abc"}))
    w = wake.Waker(cfg.servers["big"])
    w.send_magic_packets = lambda: pytest.fail("must not send locally")
    w.send_wake()
    path, headers, body = Sink.received[0]
    assert path == "/relay/wake" and headers["X-Wake-Token"] == "abc"
    assert json.loads(body)["mac"] == "aa:bb:cc:dd:ee:ff"


# -- dashboard: export, versions, roles, metrics --------------------------------------- #
def test_csv_export(tmp_path):
    app = make_app(tmp_path)
    _wake(app.config["EVENTS"], "big", time.time() - 100)
    c = app.test_client()
    login(c)
    r = c.get("/api/export/events.csv?days=7")
    assert r.status_code == 200 and r.mimetype == "text/csv" and "attachment" in r.headers["Content-Disposition"]
    lines = r.data.decode().splitlines()
    assert lines[0].startswith("time,id,ts,") and "Jellyfin-Android" in lines[1]
    d = c.get("/api/export/daily.csv")
    assert d.status_code == 200 and d.data.decode().startswith("day,server,wakes_ok")


def test_config_versions_diff_and_restore(tmp_path):
    app = make_app(tmp_path)
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["homeassistant"] = {"url": "http://ha:8123", "token": "secret-ha"}
    path.write_text(yaml.safe_dump(raw))
    c = app.test_client()
    login(c)
    original = path.read_text()
    text = c.get("/api/config/raw").json["yaml"]
    assert c.put("/api/config/raw", json={"yaml": text.replace("ip: 127.0.0.1", "ip: 127.0.0.9")},
                 headers=H).status_code == 200
    versions = c.get("/api/config/versions").json["versions"]
    assert [v["source"] for v in versions] == ["yaml", "before change"] and versions[0]["current"]
    old = versions[1]["id"]
    v = c.get(f"/api/config/versions/{old}").json
    assert "-    ip: 127.0.0.1" in v["diff"] and "+    ip: 127.0.0.9" in v["diff"]
    assert "secret-ha" not in v["diff"] + v["yaml"]
    assert c.post(f"/api/config/versions/{old}/restore", headers=H).status_code == 200
    assert path.read_text() == original
    assert app.config["STATE"].cfg.servers["big"].ip == "127.0.0.1"
    assert c.get("/api/config/versions").json["versions"][0]["source"] == f"restored version {old}"
    assert c.get("/api/config/versions/9999").status_code == 404


def test_form_keeps_pr4_options_and_secrets(tmp_path):
    app = make_app(tmp_path)
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["homeassistant"] = {"url": "http://ha:8123", "token": "t"}
    raw["servers"]["big"].update(
        power_sensor="sensor.big_power", calendar="calendar.kino", backup_windows="sun 03:00-05:00",
        wake_relay={"url": "http://relay:8080", "token": "relay-secret"}, sleep=SSH_SLEEP,
        busy_checks=[{"type": "jellyfin", "url": "http://jf:8096", "api_key": "jf-secret"},
                     {"type": "command", "command": "pgrep rsync"}])
    raw["energy"] = {"price_per_kwh": 0.3}
    raw["presence"] = {"entities": "person.mike person.anna", "away_idle_minutes": 10}
    raw["reports"] = {"monthly": True}
    raw["boot_warning"] = {"factor": 2.5}
    path.write_text(yaml.safe_dump(raw))
    app.config["STATE"].apply(wake.load_config(path))
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    big = cfg["servers"]["big"]
    assert big["wake_relay"]["token"] == dashboard.MASK and big["busy_checks"][0]["api_key"] == dashboard.MASK
    assert cfg["presence"]["entities"] == ["person.mike", "person.anna"]
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    wb = yaml.safe_load(path.read_text())
    s = wb["servers"]["big"]
    assert s["wake_relay"] == {"url": "http://relay:8080", "token": "relay-secret"}
    assert s["busy_checks"] == [{"type": "jellyfin", "url": "http://jf:8096", "api_key": "jf-secret"},
                                {"type": "command", "command": "pgrep rsync"}]
    assert s["calendar"] == {"entity_id": "calendar.kino"} and s["backup_windows"] == ["sun 03:00-05:00"]
    assert wb["energy"] == {"price_per_kwh": 0.3, "currency": "€"}
    assert wb["presence"] == {"entities": ["person.mike", "person.anna"], "away_idle_minutes": 10.0}
    assert wb["reports"]["monthly"] is True and wb["boot_warning"] == {"factor": 2.5}
    assert "relay-secret" not in c.get("/api/config/raw").json["yaml"]
    assert "jf-secret" not in c.get("/api/config/raw").json["yaml"]


def test_roles_from_sso_groups(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_HEADER", "Remote-User")
    monkeypatch.setenv("DASHBOARD_TRUSTED_PROXIES", "10.0.0.0/24")
    monkeypatch.setenv("DASHBOARD_ADMIN_GROUPS", "admins")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(base_raw()))
    app = wake.create_app(wake.load_config(path), config_path=path, data_dir=tmp_path,
                          dashboard_password="pw", background=False)
    c = app.test_client()
    env = {"REMOTE_ADDR": "10.0.0.5"}
    family = {"Remote-User": "anna", "Remote-Groups": "family", **H}
    admin = {"Remote-User": "mike", "Remote-Groups": "admins", **H}
    assert c.get("/api/session", headers=family, environ_base=env).json["role"] == "user"
    assert c.get("/api/overview", headers=family, environ_base=env).status_code == 200
    assert c.post("/api/wake/jf", headers=family, environ_base=env).status_code == 202
    assert c.post("/api/server/big/keep-awake", json={"hours": 0}, headers=family, environ_base=env).status_code == 200
    for method, url in (("get", "/api/config"), ("get", "/api/config/raw"), ("get", "/api/logs"),
                        ("get", "/api/events"), ("post", "/api/history/clear"), ("get", "/api/export/events.csv"),
                        ("post", "/api/server/big/switch"), ("get", "/api/config/versions")):
        assert getattr(c, method)(url, headers=family, environ_base=env).status_code == 403, url
    charts = c.get("/api/charts", headers=family, environ_base=env).json
    assert all(not x["client"] for x in charts["clients"])
    assert c.get("/api/config", headers=admin, environ_base=env).status_code == 200
    assert c.get("/api/session", headers=admin, environ_base=env).json["role"] == "admin"
    login(c)                                               # password login = admin
    assert c.get("/api/config").status_code == 200


def test_metrics_pr4(tmp_path):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    auto.tick(time.time(), up={"big": True, "nas": False})
    state.events.record_sleep("big", "auto", ok=True)
    auto.watts["big"] = 42.0
    text = app.test_client().get("/metrics").data.decode()
    assert 'wake_on_demand_server_up{server="big"} 1' in text
    assert 'wake_on_demand_server_up{server="nas"} 0' in text
    assert 'wake_on_demand_sleeps_total{server="big",result="ok"} 1' in text
    assert 'wake_on_demand_power_watts{server="big"} 42.0' in text
    assert "wake_on_demand_awake_seconds" in text and "wake_on_demand_keep_awake_seconds" in text


def test_mqtt_pr4_entities(tmp_path, fake):
    app = ha_app(tmp_path, fake, {"energy": {"price_per_kwh": 0.3},
                                  "presence": {"entities": ["person.mike"]}},
                 power_sensor="sensor.big_power", backup_windows=["sun 03:00-05:00"])
    auto = app.config["AUTOMATION"]
    cfg = mqtt_ha.MQTTConfig(enabled=True, host="127.0.0.1")
    bridge = mqtt_ha.MQTTBridge.__new__(mqtt_ha.MQTTBridge)
    bridge.auto, bridge.cfg, bridge.base = auto, cfg, "wake-on-demand"
    topics = bridge.discovery()
    names = {t.split("/")[-2] for t in topics}
    assert {"energy_today", "cost_today", "held_by", "someone_home"} <= names
    cost = next(p for t, p in topics.items() if t.endswith("/cost_today/config"))
    assert cost["unit_of_measurement"] == "EUR" and cost["device_class"] == "monetary"
    st = mqtt_ha.server_state(auto, "big")
    assert {"power_w", "energy_today_kwh", "cost_today", "held_by", "busy_reason"} <= set(st)


def test_report_endpoint(tmp_path):
    app = make_app(tmp_path)
    _wake(app.config["EVENTS"], "big", time.time() - 86400)
    c = app.test_client()
    login(c)
    r = c.post("/api/report", json={"period": "week"}, headers=H).json
    assert r["wakes"] == 1 and r["days"] == 7 and "big: 1 wakes" in r["summary"]
