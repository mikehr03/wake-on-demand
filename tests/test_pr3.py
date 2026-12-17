"""Flexible quiet hours, health checks, auto-sleep, scheduled wakes, Home Assistant,
warnings, charts, retention, dependencies and SSO."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

import app as wake
import automation as automation_mod
import dashboard
import mqtt_ha
import power
import timeplan
from history import EventStore, HistoryConfig
from test_app import free_port
from test_dashboard import H, login
from test_qol import Sink, sink, wait_for  # noqa: F401 - fixture


def lt(wday: int, hh: int, mm: int = 0) -> time.struct_time:
    # 2026-12-14 is a Monday
    return time.localtime(time.mktime((2026, 12, 14 + wday, hh, mm, 0, 0, 0, -1)))


# -- quiet hours / schedule rules ------------------------------------------- #
@pytest.mark.parametrize("rule,now,expected", [
    ("01:00-07:00", lt(2, 3), True),
    ("mon-fri 22:00-06:00", lt(0, 23), True),          # Monday night
    ("mon-fri 22:00-06:00", lt(1, 5), True),           # Tuesday morning (started Monday)
    ("mon-fri 22:00-06:00", lt(5, 23), False),         # Saturday night
    ("mon-fri 22:00-06:00", lt(5, 5), True),           # Saturday morning: started Friday
    ("mon-fri 22:00-06:00", lt(0, 5), False),          # Monday morning: Sunday not included
    ("werktags 08:00-17:00", lt(3, 9), True),
    ("wochenende 00:00-10:00", lt(6, 9), True),
    ("sa,so 00:00-10:00", lt(4, 9), False),
])
def test_quiet_windows(rule, now, expected):
    windows = timeplan.parse_windows(rule, "q")
    assert timeplan.in_any(windows, now) is expected


def test_several_quiet_windows_and_roundtrip():
    windows = timeplan.parse_windows(["mon-fri 01:00-07:00", "sat,sun 02:00-10:00", "13:00-14:00"], "q")
    assert [str(w) for w in windows] == ["mon-fri 01:00-07:00", "sat,sun 02:00-10:00", "13:00-14:00"]
    assert timeplan.in_any(windows, lt(6, 9)) and not timeplan.in_any(windows, lt(1, 9))
    assert timeplan.in_any(windows, lt(1, 13, 30))


@pytest.mark.parametrize("bad", ["late", "mon-fri", "xyz 01:00-02:00", "25:00-02:00", "01:00-01:00"])
def test_invalid_rules(bad):
    with pytest.raises(timeplan.RuleError):
        timeplan.parse_windows(bad, "q")


def test_due_points_and_next():
    points = timeplan.parse_points(["mon-fri 18:00"], "s")
    monday_1759 = time.mktime((2026, 12, 14, 17, 59, 30, 0, 0, -1))
    monday_1800 = time.mktime((2026, 12, 14, 18, 0, 10, 0, 0, -1))
    assert timeplan.due_points(points, monday_1759, monday_1800) == list(points)
    assert timeplan.due_points(points, monday_1800, monday_1800 + 30) == []
    saturday = time.mktime((2026, 12, 19, 17, 59, 30, 0, 0, -1))
    assert timeplan.due_points(points, saturday, saturday + 60) == []
    nxt = automation_mod.next_point(points, saturday)
    assert time.localtime(nxt).tm_wday == 0 and time.localtime(nxt).tm_hour == 18


# -- config ---------------------------------------------------------------- #
def base_raw(**server):
    return {"servers": {"big": {"mac": "aa:bb:cc:dd:ee:ff", "ip": "127.0.0.1",
                                "services": {"jf": {"port": 8096}}, **server}}}


def test_new_options_parse():
    raw = base_raw(quiet_hours=["mon-fri 01:00-07:00", "sat,sun 03:00-09:00"],
                   wake_schedule="mon-fri 18:00", awake_warning_hours=6,
                   sleep={"method": "ssh", "user": "root", "port": 2220, "key": "/config/id"},
                   auto_sleep={"idle_minutes": 45})
    raw["servers"]["big"]["services"]["jf"]["health_path"] = "/health"
    cfg = wake.parse_config(raw)
    big = cfg.servers["big"]
    assert len(big.quiet_hours) == 2 and big.auto_sleep_minutes == 45 and big.sleep.port == 2220
    assert str(big.wake_schedule[0]) == "mon-fri 18:00"
    assert cfg.services["jf"].health_path == "/health"


@pytest.mark.parametrize("server,msg", [
    ({"auto_sleep": {"idle_minutes": 30}}, "needs a sleep method"),
    ({"sleep": {"method": "homeassistant", "service": "script.turn_on"}}, "Home Assistant"),
    ({"wake_method": "homeassistant"}, "ha_wake.service"),
    ({"sleep": {"method": "telepathy"}}, "sleep.method"),
    ({"depends_on": ["nope"]}, "unknown server"),
    ({"wake_schedule": "someday 18:00"}, "unknown day"),
])
def test_option_errors(server, msg):
    with pytest.raises(wake.ConfigError, match=msg):
        wake.parse_config(base_raw(**server))


def test_dependency_cycle():
    raw = base_raw(depends_on=["nas"])
    raw["servers"]["nas"] = {"mac": "11:22:33:44:55:66", "ip": "127.0.0.2", "depends_on": "big"}
    with pytest.raises(wake.ConfigError, match="Circular"):
        wake.parse_config(raw)


# -- health check ----------------------------------------------------------- #
class Health(BaseHTTPRequestHandler):
    status = 503

    def do_GET(self):
        self.send_response(Health.status if self.path == "/health" else 404)
        self.end_headers()

    def log_message(self, *a):
        pass


def test_http_health_check_waits_for_ready():
    srv = HTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        cfg = wake.parse_config({"servers": {"s": {"mac": "aa:bb:cc:dd:ee:ff", "ip": "127.0.0.1",
                                                    "services": {"jf": {"port": port, "health_path": "/health"},
                                                                 "plain": {"port": port}}}}})
        w = wake.Waker(cfg.servers["s"])
        Health.status = 503
        assert w.port_open(port) and not w.service_up(cfg.services["jf"])   # port open, app not ready
        assert w.service_up(cfg.services["plain"])
        Health.status = 200
        assert w.service_up(cfg.services["jf"])
    finally:
        srv.shutdown()


# -- background automation --------------------------------------------------- #
def make_app(tmp_path: Path, **server):
    raw = base_raw(**server)
    raw["servers"]["nas"] = {"mac": "11:22:33:44:55:66", "ip": "127.0.0.2",
                             "services": {"smb": {"port": free_port()}}}
    raw["servers"]["big"]["services"]["jf"]["port"] = free_port()
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    app = wake.create_app(wake.load_config(path), config_path=path, data_dir=tmp_path,
                          dashboard_password="pw", background=False)
    for w in app.config["STATE"].wakers.values():
        w.send_magic_packets = lambda: None
    return app


SSH_SLEEP = {"method": "ssh", "user": "root", "port": 2220}


@pytest.fixture
def slept(monkeypatch):
    calls = []
    monkeypatch.setattr(power, "put_to_sleep", lambda cfg, host, ha: calls.append(host))
    return calls


def test_auto_sleep_after_idle(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 30})
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    now = time.time()
    auto.tick(now, up={"big": True, "nas": False})
    state.activity["big"] = now - 10 * 60
    auto.tick(now + 1, up={"big": True, "nas": False})
    assert slept == []                                  # idle 10 min only
    auto.awake_since["big"] = state.started = now - 3600
    state.activity["big"] = now - 31 * 60
    auto.tick(now + 2, up={"big": True, "nas": False})
    assert wait_for(lambda: slept == ["127.0.0.1"])
    assert wait_for(lambda: state.events.recent(kind="sleep"))   # written right after the command
    rows = state.events.recent(kind="sleep")
    assert rows[0]["status"] == "ok" and rows[0]["source"] == "auto"


def test_keep_awake_and_switch_block_auto_sleep(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 1})
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    now = time.time()
    auto.tick(now, up={"big": True})
    auto.awake_since["big"] = state.started = now - 3600
    state.activity["big"] = now - 3600
    state.runtime.set_keep_awake("big", time.time() + 3600)
    auto.tick(now + 1, up={"big": True})
    state.runtime.set_keep_awake("big", 0)
    state.runtime.set_enabled("big", "auto_sleep", False)
    auto.tick(now + 2, up={"big": True})
    time.sleep(0.2)
    assert slept == []
    state.runtime.set_enabled("big", "auto_sleep", True)
    auto.tick(now + 3, up={"big": True})
    assert wait_for(lambda: slept == ["127.0.0.1"])


def test_dependency_keeps_nas_awake_and_is_woken_first(tmp_path, slept):
    raw_server = {"depends_on": ["nas"]}
    app = make_app(tmp_path, **raw_server)
    state = app.config["STATE"]
    # NAS gets a sleep config at runtime through a new config
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    raw["servers"]["nas"].update(sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 1})
    state.apply(wake.parse_config(raw))
    auto = app.config["AUTOMATION"]
    now = time.time()
    auto.tick(now, up={"big": True, "nas": True})
    auto.awake_since["nas"] = state.started = now - 3600
    state.activity["nas"] = now - 3600
    auto.tick(now + 1, up={"big": True, "nas": True})
    time.sleep(0.2)
    assert slept == []                                  # big needs it
    auto.tick(now + 2, up={"big": False, "nas": True})
    assert wait_for(lambda: slept == ["127.0.0.2"])

    order = []
    for key, w in state.wakers.items():
        w.send_magic_packets = lambda key=key: order.append(key)
        w.server = w.server.__class__(**{**w.server.__dict__, "timeout": 0.2, "check_interval": 0.05})
    state.wake_server("big", source="dashboard", wait=True)
    assert order == ["nas", "big"]


def test_scheduled_wake(tmp_path):
    app = make_app(tmp_path, wake_schedule=["daily 18:00"])
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    woke = []
    state.wake_server = lambda key, **kw: woke.append((key, kw["source"]))
    t0 = time.mktime((2026, 12, 15, 17, 59, 40, 0, 0, -1))
    auto.last_tick = t0
    auto.tick(t0 + 30, up={})
    assert woke == [("big", "schedule")]
    state.runtime.set_enabled("big", "wake_schedule", False)
    auto.last_tick = t0
    auto.tick(t0 + 30, up={})
    assert len(woke) == 1


def test_not_sleeping_warning(tmp_path, sink):  # noqa: F811
    app = make_app(tmp_path, awake_warning_hours=2)
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    raw["notifications"] = {"targets": [{"type": "webhook", "url": sink}]}
    state = app.config["STATE"]
    state.apply(wake.parse_config(raw))
    auto = app.config["AUTOMATION"]
    now = time.time()
    auto.tick(now, up={"big": True})
    auto.awake_since["big"] = now - 3 * 3600
    auto.tick(now + 1, up={"big": True})
    auto.tick(now + 2, up={"big": True})                # only once per period
    assert wait_for(lambda: len(Sink.received) == 1)
    time.sleep(0.2)
    assert len(Sink.received) == 1
    body = json.loads(Sink.received[0][2])
    assert body["event"] == "awake_long" and body["hours"] == 3.0
    assert state.events.recent(kind="warning")


def test_power_transitions_feed_charts(tmp_path):
    app = make_app(tmp_path)
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    now = time.time()
    auto.tick(now - 7200, up={"big": False})
    auto.tick(now - 3600, up={"big": True})
    auto.tick(now - 1800, up={"big": False})
    data = state.events.charts(7, now=now)
    assert abs(sum(data["servers"]["big"]["awake_hours"]) - 0.5) < 0.01


# -- history retention ------------------------------------------------------- #
def test_retention_days_and_rows(tmp_path):
    store = EventStore(str(tmp_path / "h.db"), HistoryConfig(retention_days=1, max_rows=100))
    store._insert(kind="config", ts=time.time() - 3 * 86400)
    for _ in range(150):
        store.record_config("x")
    store.prune()
    info = store.info()
    assert info["rows"] == 100 and info["oldest"] > time.time() - 86400


def test_retention_size_limit(tmp_path):
    store = EventStore(str(tmp_path / "h.db"), HistoryConfig(retention_days=0, max_size_mb=1, max_rows=10**6))
    for i in range(6000):
        store._insert(kind="wake", status="ok", server="big", service="jf", path="/x" * 200, user_agent="u" * 300)
    store.prune()
    assert store._size_bytes() <= 1024 * 1024
    assert store.info()["rows"] < 6000


# -- Home Assistant / MQTT -------------------------------------------------- #
class FakeClient:
    def __init__(self):
        self.sent = []

    def publish(self, topic, payload="", retain=False):
        self.sent.append((topic, payload, retain))


def bridge_for(app):
    auto = app.config["AUTOMATION"]
    b = mqtt_ha.MQTTBridge.__new__(mqtt_ha.MQTTBridge)
    b.auto, b.cfg, b.base = auto, mqtt_ha.MQTTConfig(True, "broker"), "wake-on-demand"
    b._published, b._last_discovery, b._lock = set(), "", threading.Lock()
    b.connected, b.client = True, FakeClient()
    return b


def test_mqtt_discovery_and_commands(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 30}, wake_schedule="mon-fri 18:00")
    b = bridge_for(app)
    disc = b.discovery()
    names = {t.split("/")[1] + "/" + t.split("/")[3] for t in disc if "/wod_big/" in t}
    for expected in ("binary_sensor/awake", "button/wake", "button/sleep", "switch/auto_sleep",
                     "switch/wake_schedule", "number/keep_awake", "event/event", "sensor/last_wake",
                     "sensor/next_scheduled_wake", "binary_sensor/svc_jf"):
        assert expected in names
    assert "button/sleep" not in {t.split("/")[1] + "/" + t.split("/")[3] for t in disc if "/wod_nas/" in t}

    state = app.config["STATE"]
    b.handle_command("wake-on-demand/big/auto_sleep/set", "OFF")
    assert not state.runtime.enabled("big", "auto_sleep")
    b.handle_command("wake-on-demand/big/keep_awake/set", "2")
    assert 1.9 < state.keep_awake_left("big") / 3600 <= 2
    b.handle_command("wake-on-demand/big/sleep/set", "PRESS")
    assert wait_for(lambda: slept == ["127.0.0.1"])
    payload = json.loads([p for t, p, _ in b.client.sent if t == "wake-on-demand/big/state"][-1])
    assert payload["auto_sleep"] == "OFF" and payload["status"] in ("asleep", "going_to_sleep")

    b.publish_discovery()
    count = len(b._published)
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    del raw["servers"]["nas"]
    state.apply(wake.parse_config(raw))
    b.publish_discovery()
    removed = [t for t, p, _ in b.client.sent if p == "" and "/wod_nas/" in t]
    assert removed and len(b._published) < count


def test_home_assistant_wake_and_sleep(tmp_path, sink):  # noqa: F811
    raw = base_raw(wake_method="both", ha_wake={"service": "switch.turn_on", "entity_id": "switch.big"},
                   sleep={"method": "homeassistant", "service": "script.turn_on", "entity_id": "script.big_sleep"})
    raw["homeassistant"] = {"url": sink, "token": "abc"}
    cfg = wake.parse_config(raw)
    w = wake.Waker(cfg.servers["big"])
    w.ha = cfg.homeassistant
    packets = []
    w.send_magic_packets = lambda: packets.append(1)
    w.send_wake()
    power.put_to_sleep(cfg.servers["big"].sleep, "127.0.0.1", cfg.homeassistant)
    assert packets == [1]
    paths = [(p, json.loads(b)) for p, _h, b in Sink.received]
    assert paths == [("/api/services/switch/turn_on", {"entity_id": "switch.big"}),
                     ("/api/services/script/turn_on", {"entity_id": "script.big_sleep"})]
    assert Sink.received[0][1]["Authorization"] == "Bearer abc"


def test_ssh_command():
    cfg = power.parse_sleep({"method": "ssh", "user": "mike", "port": 2220, "key": "/config/id"}, "s")
    cmd = power.ssh_command(cfg, "192.168.7.10")
    assert cmd[:3] == ["ssh", "-p", "2220"] and cmd[-2:] == ["mike@192.168.7.10", "systemctl suspend"]
    assert "-i" in cmd and "BatchMode=yes" in cmd


# -- dashboard ---------------------------------------------------------------- #
def test_dashboard_controls(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 30})
    c = app.test_client()
    login(c)
    ov = c.get("/api/overview").json
    big = next(s for s in ov["servers"] if s["key"] == "big")
    assert big["can_sleep"] and big["switches"]["auto_sleep"] is True
    assert c.post("/api/server/big/switch", json={"flag": "auto_sleep", "enabled": False},
                  headers=H).status_code == 200
    assert c.post("/api/server/big/keep-awake", json={"hours": 3}, headers=H).status_code == 200
    big = next(s for s in c.get("/api/overview").json["servers"] if s["key"] == "big")
    assert big["switches"]["auto_sleep"] is False and big["keep_awake_until"] > time.time() + 10000
    assert c.post("/api/server/big/sleep", headers=H).status_code == 200
    assert slept == ["127.0.0.1"]
    assert c.post("/api/server/nas/sleep", headers=H).status_code == 400
    charts = c.get("/api/charts?days=14").json
    assert len(charts["days"]) == 14
    info = c.get("/api/history/info").json
    assert info["rows"] >= 1
    assert c.post("/api/history/clear", json={"kind": "sleep"}, headers=H).json["removed"] == 1


def test_form_roundtrip_new_fields_and_secret_masking(tmp_path):
    app = make_app(tmp_path)
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["homeassistant"] = {"url": "http://ha:8123", "token": "secret-ha"}
    raw["mqtt"] = {"host": "mqtt", "password": "secret-mq"}
    path.write_text(yaml.safe_dump(raw))
    app.config["STATE"].apply(wake.load_config(path))
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    assert cfg["homeassistant"]["token"] == dashboard.MASK and cfg["mqtt"]["password"] == dashboard.MASK
    big = cfg["servers"]["big"]
    big.update(quiet_hours=["mon-fri 01:00-07:00", "sat,sun 02:00-09:00"], wake_schedule=["mon-fri 18:00"],
               sleep={"method": "ssh", "user": "root", "port": 2220, "key": "", "command": ""},
               auto_sleep={"idle_minutes": 60}, awake_warning_hours=8, depends_on=["nas"])
    big["services"]["jf"]["health_path"] = "/health"
    cfg["history"] = {"retention_days": 30, "max_size_mb": 20}
    r = c.put("/api/config", json=cfg, headers=H)
    assert r.status_code == 200, r.json
    written = yaml.safe_load(path.read_text())
    wb = written["servers"]["big"]
    assert wb["quiet_hours"] == ["mon-fri 01:00-07:00", "sat,sun 02:00-09:00"]
    assert wb["sleep"] == {"method": "ssh", "user": "root", "port": 2220}
    assert wb["auto_sleep"] == {"idle_minutes": 60} and wb["depends_on"] == ["nas"]
    assert wb["services"]["jf"]["health_path"] == "/health"
    assert written["homeassistant"]["token"] == "secret-ha" and written["mqtt"]["password"] == "secret-mq"
    assert written["history"] == {"retention_days": 30, "max_size_mb": 20}
    assert app.config["EVENTS"].retention.max_size_mb == 20

    text = c.get("/api/config/raw").json["yaml"]
    assert "secret-ha" not in text and "secret-mq" not in text
    assert c.put("/api/config/raw", json={"yaml": text.replace("retention_days: 30", "retention_days: 31")},
                 headers=H).status_code == 200
    on_disk = yaml.safe_load(path.read_text())
    assert on_disk["homeassistant"]["token"] == "secret-ha" and on_disk["mqtt"]["password"] == "secret-mq"


# -- SSO ------------------------------------------------------------------------ #
def test_sso_trusted_header(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_HEADER", "Remote-User")
    monkeypatch.setenv("DASHBOARD_TRUSTED_PROXIES", "10.0.0.0/24")
    monkeypatch.setenv("DASHBOARD_ALLOWED_GROUPS", "admins")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(base_raw()))
    app = wake.create_app(wake.load_config(path), config_path=path, data_dir=tmp_path,
                          dashboard_password="", background=False)
    c = app.test_client()
    ok = {"Remote-User": "mike", "Remote-Groups": "users,admins"}
    assert c.get("/api/overview", headers=ok, environ_base={"REMOTE_ADDR": "10.0.0.5"}).status_code == 200
    s = c.get("/api/session", headers=ok, environ_base={"REMOTE_ADDR": "10.0.0.5"}).json
    assert s["authenticated"] and s["user"] == "mike" and s["password"] is False
    # spoofed header from somewhere else, wrong group, no header
    assert c.get("/api/overview", headers=ok, environ_base={"REMOTE_ADDR": "10.0.1.5"}).status_code == 401
    assert c.get("/api/overview", headers={"Remote-User": "mike", "Remote-Groups": "users"},
                 environ_base={"REMOTE_ADDR": "10.0.0.5"}).status_code == 401
    assert c.get("/api/overview", environ_base={"REMOTE_ADDR": "10.0.0.5"}).status_code == 401
    assert c.post("/api/login", json={"password": ""}, headers=H).status_code == 401


def test_sso_needs_trusted_proxies(monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_HEADER", "Remote-User")
    monkeypatch.delenv("DASHBOARD_TRUSTED_PROXIES", raising=False)
    assert not dashboard.SSO().enabled


def test_pwa_files_are_served(tmp_path):
    app = make_app(tmp_path)
    c = app.test_client()
    m = c.get("/manifest.webmanifest")
    assert m.status_code == 200 and m.json["display"] == "standalone"
    sw = c.get("/sw.js")
    assert sw.status_code == 200 and "fetch" in sw.get_data(as_text=True)
    assert c.get("/assets/icon-192.png").status_code == 200
