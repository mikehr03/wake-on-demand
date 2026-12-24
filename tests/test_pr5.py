"""PR 5: diagnose, sleep test, power cycle, audit log, wake limit, timeline, trends,
live updates (SSE), dynamic electricity price and UPS protection."""

import json
import time

import pytest
import yaml

import app as wake
import dashboard
import mqtt_ha
import power
from history import EventStore
from test_dashboard import H, login
from test_pr3 import SSH_SLEEP, base_raw, make_app, slept  # noqa: F401 - fixture
from test_pr4 import Fake, _wake, fake, ha_app  # noqa: F401 - fixture
from test_qol import Sink, sink, wait_for  # noqa: F401 - fixture

HA = {"homeassistant": {"url": "http://ha:8123", "token": "t"}}


def reconfigure(app, tmp_path, extra=None, **server):
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["servers"]["big"].update(server)
    raw.update(extra or {})
    path.write_text(yaml.safe_dump(raw))
    app.config["STATE"].apply(wake.load_config(path))
    return raw


# -- config ------------------------------------------------------------------------ #
def test_pr5_options_parse():
    raw = {**base_raw(power_cycle={"entity_id": "switch.big_plug", "off_seconds": 20, "max_per_day": 2},
                      sleep=SSH_SLEEP), **HA}
    raw["energy"] = {"price_per_kwh": 0.3, "price_sensor": "sensor.tibber_price"}
    raw["forward_auth"] = {"wake_limit_per_day": 5}
    raw["ups"] = {"entity_id": "sensor.ups_status", "state": "OB", "delay_minutes": 1, "servers": "big"}
    cfg = wake.parse_config(raw)
    assert cfg.servers["big"].power_cycle == wake.PowerCycleConfig("switch.big_plug", 20, 2)
    assert cfg.price_sensor == "sensor.tibber_price" and cfg.wake_limit_per_day == 5
    assert cfg.ups == wake.UPSConfig("sensor.ups_status", "OB", 1, ("big",))
    short = wake.parse_config({**base_raw(power_cycle="switch.p"), **HA})
    assert short.servers["big"].power_cycle == wake.PowerCycleConfig("switch.p")


@pytest.mark.parametrize("server,top,msg", [
    ({"power_cycle": "switch.p"}, {}, "Home Assistant"),
    ({"power_cycle": "light.p"}, HA, "must be a switch"),
    ({"power_cycle": {"entity_id": "switch.p", "off_seconds": 1}}, HA, "3–300"),
    ({}, {"ups": {"entity_id": "sensor.ups"}}, "Home Assistant"),
    ({}, {**HA, "ups": {"state": "OB"}}, "ups needs entity_id"),
    ({}, {**HA, "ups": {"entity_id": "sensor.ups", "servers": ["nope"]}}, "unknown server"),
    ({}, {"energy": {"price_sensor": "sensor.p"}}, "Home Assistant"),
    ({}, {"forward_auth": {"wake_limit_per_day": -1}}, "wake_limit_per_day"),
])
def test_pr5_option_errors(server, top, msg):
    with pytest.raises(wake.ConfigError, match=msg):
        wake.parse_config({**base_raw(**server), **top})


# -- power cycle --------------------------------------------------------------------- #
def test_power_cycle_after_timeout_with_daily_limit(tmp_path, fake, sink, monkeypatch):  # noqa: F811
    app = ha_app(tmp_path, fake, power_cycle={"entity_id": "switch.big_plug", "off_seconds": 3})
    state = app.config["STATE"]
    monkeypatch.setattr(wake.time, "sleep", lambda s: None)
    rewoken = []
    monkeypatch.setattr(state, "wake_service", lambda svc, **kw: rewoken.append(kw["source"]))
    Fake.routes = {"/api/services/switch/turn_off": [], "/api/services/switch/turn_on": []}
    svc = state.cfg.services["jf"]
    eid = state.begin_wake(svc, source="request")
    state.finish_wake(svc, eid, False, 120)
    assert wait_for(lambda: rewoken == ["power_cycle"])
    calls = [(m, p) for m, p, _ in Fake.seen]
    assert calls == [("POST", "/api/services/switch/turn_off"), ("POST", "/api/services/switch/turn_on")]
    assert any(e["kind"] == "warning" and "power cycle" in e["reason"] for e in state.events.recent())
    audit = state.events.recent(kind="audit")
    assert audit[0]["source"] == "power_cycle" and audit[0]["client"] == "wake-on-demand"
    # second timeout the same day: limit 1 reached
    eid = state.begin_wake(svc, source="request")
    state.finish_wake(svc, eid, False, 120)
    time.sleep(0.2)
    assert rewoken == ["power_cycle"] and len(Fake.seen) == 2


def test_no_power_cycle_on_battery(tmp_path, fake):
    app = ha_app(tmp_path, fake, power_cycle="switch.big_plug")
    state = app.config["STATE"]
    state.on_battery = True
    assert state.maybe_power_cycle(state.cfg.servers["big"], state.cfg.services["jf"]) is False


# -- UPS ------------------------------------------------------------------------------ #
def test_ups_blocks_wakes_and_sleeps_after_delay(tmp_path, fake, slept, sink):  # noqa: F811
    app = ha_app(tmp_path, fake, {"ups": {"entity_id": "sensor.ups_status", "state": "OB", "delay_minutes": 1}},
                 sleep=SSH_SLEEP)
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    seen = []
    state.listeners.append(lambda ev, srv, data: seen.append((ev, data.get("on_battery"))))
    status = {"v": "OL"}
    Fake.routes = {"/api/states/sensor.ups_status": lambda: {"state": status["v"]}}
    now = time.time()
    auto.tick(now, up={"big": True, "nas": False})
    assert not state.on_battery
    status["v"] = "OB DISCHRG"
    auto.tick(now + 30, up={"big": True, "nas": False})
    assert state.on_battery and ("ups", True) in seen
    # forward-auth suppresses wakes while on battery
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["servers"]["big"]["services"]["jf"]["hosts"] = ["jf.example.com"]
    path.write_text(yaml.safe_dump(raw))
    state.apply(wake.load_config(path))
    r = app.test_client().get("/forward-auth", headers={"X-Forwarded-Host": "jf.example.com"})
    assert r.status_code == 200 and r.json.get("wake_ignored")
    assert state.events.recent(kind="suppressed")[0]["reason"] == "on battery (UPS)"
    auto.tick(now + 60, up={"big": True, "nas": False})
    assert slept == []                                     # delay (1 min) not over yet
    auto.tick(now + 95, up={"big": True, "nas": False})
    assert wait_for(lambda: slept == ["127.0.0.1"])
    assert wait_for(lambda: state.events.recent(kind="sleep"))
    assert state.events.recent(kind="sleep")[0]["source"] == "ups"
    status["v"] = "OL"
    auto.tick(now + 130, up={"big": False, "nas": False})
    assert not state.on_battery and ("ups", False) in seen


# -- wake limit ------------------------------------------------------------------------ #
def test_wake_limit_per_client(tmp_path):
    app = make_app(tmp_path)
    raw = reconfigure(app, tmp_path, {"forward_auth": {"wake_limit_per_day": 2}})
    raw["servers"]["big"]["services"]["jf"]["hosts"] = ["jf.example.com"]
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(raw))
    state = app.config["STATE"]
    state.apply(wake.load_config(tmp_path / "config.yaml"))
    now = time.time()
    for i in range(2):
        _wake(state.events, "big", now - 600 * (i + 1))
    headers = {"X-Forwarded-Host": "jf.example.com", "X-Forwarded-For": "192.168.7.20",
               "User-Agent": "Jellyfin-Android/2.6"}
    c = app.test_client()
    r = c.get("/forward-auth", headers=headers)
    assert r.json.get("wake_ignored")
    assert state.events.recent(kind="suppressed")[0]["reason"] == "wake limit 2/day"
    login(c)
    ov = c.get("/api/overview").json
    assert ov["wake_limit"]["clients"][0]["app"] == "Jellyfin Android"
    assert ov["wake_limit"]["clients"][0]["user_agent"] == "Jellyfin-Android/2.6"


# -- dynamic price ------------------------------------------------------------------------ #
def test_dynamic_price_costs(tmp_path, fake):
    app = ha_app(tmp_path, fake, {"energy": {"price_per_kwh": 0.30, "price_sensor": "sensor.price"}},
                 power_sensor="sensor.big_power")
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    price = {"v": "40", "unit": "ct/kWh"}
    Fake.routes = {"/api/states/sensor.big_power": {"state": "1000", "attributes": {"unit_of_measurement": "W"}},
                   "/api/states/sensor.price": lambda: {"state": price["v"],
                                                        "attributes": {"unit_of_measurement": price["unit"]}}}
    t0 = time.time() - 7200
    auto.tick(t0, up={"big": True})
    for i in range(1, 31):                       # 30 min at 1 kW and 0.40/kWh
        auto.tick(t0 + i * 60, up={"big": True})
    assert auto.price == pytest.approx(0.40)
    price.update(v="0.10", unit="€/kWh")
    for i in range(31, 61):                      # 30 min at 1 kW and 0.10/kWh
        auto.tick(t0 + i * 60, up={"big": True})
    days = sorted({time.strftime("%Y-%m-%d", time.localtime(t0)), time.strftime("%Y-%m-%d")})
    e = state.events.energy_days(days)["big"]
    assert e["total_kwh"] == pytest.approx(1.0, abs=0.02)
    assert e["total_cost"] == pytest.approx(0.25, abs=0.02)
    # energy without a dynamic price uses the fixed one
    store = EventStore(":memory:")
    store.fixed_price = 0.3
    store.add_energy("x", 1000, 3600, True)
    store.add_energy("x", 1000, 3600, True, price=0.1)
    assert store.energy_today_full("x") == (2.0, pytest.approx(0.4))
    c = app.test_client()
    login(c)
    assert c.get("/api/charts?days=7").json["price_sensor"] is True
    text = c.get("/metrics").data.decode()
    assert "wake_on_demand_price_per_kwh 0.1" in text


# -- audit log ------------------------------------------------------------------------------ #
def test_audit_log_from_dashboard_and_sso(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_HEADER", "Remote-User")
    monkeypatch.setenv("DASHBOARD_TRUSTED_PROXIES", "10.0.0.0/24")
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    state = app.config["STATE"]
    c = app.test_client()
    sso = {"headers": {"Remote-User": "anna", **H}, "environ_base": {"REMOTE_ADDR": "10.0.0.5"}}
    assert c.post("/api/server/big/keep-awake", json={"hours": 0}, **sso).status_code == 200
    assert c.post("/api/server/big/switch", json={"flag": "quiet_hours", "enabled": False}, **sso).status_code == 200
    login(c)
    cfg = c.get("/api/config").json["config"]
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    assert c.post("/api/history/clear", json={"kind": "power"}, headers=H).status_code == 200
    rows = state.events.recent(kind="audit")
    got = [(r["client"], r["source"], r["server"], r["reason"]) for r in reversed(rows)]
    assert got == [("anna", "keep_awake", "big", "off"), ("anna", "switch", "big", "quiet_hours off"),
                   ("admin", "config", "", "settings"), ("admin", "history_clear", "", "power")]
    listed = c.get("/api/events?kind=audit").json["events"]
    assert len(listed) == 4


def test_mqtt_commands_are_audited(tmp_path):
    app = make_app(tmp_path)
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    bridge = mqtt_ha.MQTTBridge.__new__(mqtt_ha.MQTTBridge)
    bridge.auto, bridge.cfg, bridge.base = auto, mqtt_ha.MQTTConfig(enabled=True, host="x"), "wake-on-demand"
    bridge.publish_server = lambda key: None
    bridge.handle_command("wake-on-demand/big/keep_awake/set", "2")
    row = state.events.recent(kind="audit")[0]
    assert (row["client"], row["source"], row["server"], row["reason"]) == ("Home Assistant", "keep_awake", "big", "2")


# -- diagnose and sleep test ------------------------------------------------------------------- #
def test_diagnose(tmp_path, fake, monkeypatch):
    monkeypatch.setenv("WAKE_VERSION", "1.4.0")
    app = ha_app(tmp_path, fake, {"ups": {"entity_id": "sensor.ups"}},
                 power_sensor="sensor.big_power", sleep={**SSH_SLEEP, "key": str(tmp_path / "missing")})
    # no full /api/states: it can be many MB (big HA installs) – one request per entity instead
    Fake.routes = {"/api/": {"message": "API running."}, "/api/states/sensor.big_power": {"state": "3"}}
    c = app.test_client()
    login(c)
    d = c.get("/api/diagnose").json
    by = {(x["area"], x["name"]): x for x in d["checks"]}
    assert by[("app", "Version")]["detail"] == "1.4.0"
    assert by[("big", "SSH key")]["status"] == "error"
    assert by[("Home Assistant", "Connection")]["status"] == "ok"
    assert by[("Home Assistant", "sensor.big_power")]["status"] == "ok"
    assert by[("Home Assistant", "sensor.ups")]["status"] == "error"
    assert by[("big", "Magic packet")]["status"] in ("ok", "warn")
    assert d["status"] == "error"


def test_sleep_test_does_not_sleep(tmp_path, fake, monkeypatch, slept):
    app = ha_app(tmp_path, fake)
    c = app.test_client()
    login(c)
    ran = []

    class Res:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(power.subprocess, "run", lambda cmd, **kw: ran.append(cmd) or Res())
    body = {"key": "big", "server": {"mac": "aa:bb:cc:dd:ee:ff", "ip": "10.0.0.9", "sleep": SSH_SLEEP}}
    r = c.post("/api/test/sleep", json=body, headers=H)
    assert r.status_code == 200 and "was not run" in r.json["message"]
    assert ran[0][-1] == "true" and ran[0][-2] == "root@10.0.0.9" and slept == []
    Res.returncode, Res.stderr = 255, "Permission denied (publickey)."
    r = c.post("/api/test/sleep", json=body, headers=H)
    assert r.status_code == 502 and "Permission denied" in r.json["error"]
    Fake.routes = {"/api/states/script.big_sleep": {"state": "off"}}
    ha_body = {"server": {"mac": "aa:bb:cc:dd:ee:ff", "ip": "10.0.0.9",
                          "sleep": {"method": "homeassistant", "service": "script.turn_on",
                                    "entity_id": "script.big_sleep"}}}
    r = c.post("/api/test/sleep", json=ha_body, headers=H)
    assert r.status_code == 200 and "was not called" in r.json["message"]
    assert not any(p.startswith("/api/services") for _, p, _ in Fake.seen)
    ha_body["server"]["sleep"]["entity_id"] = "script.nope"
    assert c.post("/api/test/sleep", json=ha_body, headers=H).status_code == 502
    assert state_audit(app)[0]["source"] == "test_sleep"


def state_audit(app):
    return app.config["STATE"].events.recent(kind="audit")


# -- timeline and trends -------------------------------------------------------------------------- #
def test_timeline_and_trends(tmp_path):
    app = make_app(tmp_path)
    store = app.config["STATE"].events
    lt = time.localtime()
    day0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    store.record_power("big", True, ts=day0 + 3600)
    _wake(store, "big", day0 + 3600, 42)
    store.record_power("big", False, ts=day0 + 3 * 3600)
    store.record_sleep("big", "auto", ok=True)
    c = app.test_client()
    login(c)
    d = c.get("/api/timeline?day=" + time.strftime("%Y-%m-%d")).json
    assert d["intervals"]["big"] == [[round(day0 + 3600), round(day0 + 3 * 3600)]]
    wake_ev = next(e for e in d["events"] if e["kind"] == "wake")
    assert wake_ev["app"] == "Jellyfin Android" and wake_ev["client"] == "192.168.7.20" and wake_ev["seconds"] == 42
    assert c.get("/api/timeline?day=17.12.2026").status_code == 400
    # older wakes, only in the daily rollups
    for months_ago, secs in ((2, 30), (1, 40)):
        _wake(store, "big", time.time() - months_ago * 31 * 86400, secs)
    tr = c.get("/api/trends?months=4").json
    assert len(tr["months"]) == 4 and tr["months"][-1] == time.strftime("%Y-%m")
    boots = tr["servers"]["big"]["boot_avg"]
    assert [b for b in boots if b is not None][:2] == [30, 40]
    assert tr["servers"]["big"]["timeout_rate"][-1] == 0


# -- live updates ---------------------------------------------------------------------------------- #
def test_event_stream(tmp_path):
    app = make_app(tmp_path)
    state = app.config["STATE"]
    c = app.test_client()
    login(c)
    r = c.get("/api/stream", buffered=False)
    assert r.mimetype == "text/event-stream"
    it = iter(r.response)
    assert b"event: hello" in next(it)
    state._emit("sleep", "big", source="dashboard", reason="")
    chunk = next(it).decode()
    assert chunk.startswith("event: change")
    assert json.loads(chunk.split("data: ", 1)[1]) == {"event": "sleep", "server": "big", "source": "dashboard",
                                                       "reason": ""}
    assert len(state.listeners) >= 1
    r.close()
    assert wait_for(lambda: all(getattr(fn, "__name__", "") != "listener" for fn in state.listeners))


def test_event_stream_limit(tmp_path):
    app = make_app(tmp_path)
    c = app.test_client()
    login(c)
    open_streams = []
    for _ in range(8):
        r = c.get("/api/stream", buffered=False)
        next(iter(r.response))
        open_streams.append(r)
    assert c.get("/api/stream").status_code == 503
    for r in open_streams:
        r.close()
    assert c.get("/api/stream", buffered=False).status_code == 200


# -- form round trip, MQTT, metrics -------------------------------------------------------------------- #
def test_form_keeps_pr5_options(tmp_path):
    app = make_app(tmp_path)
    reconfigure(app, tmp_path, {**HA, "energy": {"price_per_kwh": 0, "price_sensor": "sensor.price"},
                                "forward_auth": {"wake_limit_per_day": 4},
                                "ups": {"entity_id": "sensor.ups", "state": "OB", "servers": ["big"]}},
                power_cycle={"entity_id": "switch.big_plug", "max_per_day": 2})
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    assert cfg["servers"]["big"]["power_cycle"] == {"entity_id": "switch.big_plug", "off_seconds": 15, "max_per_day": 2}
    assert cfg["servers"]["nas"]["power_cycle"]["entity_id"] == ""
    assert cfg["ups"]["servers"] == ["big"] and cfg["forward_auth"]["wake_limit_per_day"] == 4
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    wb = yaml.safe_load((tmp_path / "config.yaml").read_text())
    assert wb["servers"]["big"]["power_cycle"] == {"entity_id": "switch.big_plug", "max_per_day": 2}
    assert "power_cycle" not in wb["servers"]["nas"]
    assert wb["energy"] == {"price_per_kwh": 0.0, "currency": "€", "price_sensor": "sensor.price"}
    assert wb["forward_auth"]["wake_limit_per_day"] == 4
    assert wb["ups"] == {"entity_id": "sensor.ups", "state": "OB", "servers": ["big"]}
    state = app.config["STATE"]
    assert state.cfg.ups.servers == ("big",) and state.cfg.price_sensor == "sensor.price"


def test_mqtt_and_metrics_pr5(tmp_path, fake):
    app = ha_app(tmp_path, fake, {"ups": {"entity_id": "binary_sensor.ups"},
                                  "energy": {"price_sensor": "sensor.price"}}, power_sensor="sensor.big_power")
    auto, state = app.config["AUTOMATION"], app.config["STATE"]
    bridge = mqtt_ha.MQTTBridge.__new__(mqtt_ha.MQTTBridge)
    bridge.auto, bridge.cfg, bridge.base = auto, mqtt_ha.MQTTConfig(enabled=True, host="x"), "wake-on-demand"
    names = {t.split("/")[-2] for t in bridge.discovery()}
    assert {"on_battery", "cost_today"} <= names
    state.on_battery = True
    assert "wake_on_demand_on_battery 1" in app.test_client().get("/metrics").data.decode()
    assert "on_battery" in mqtt_ha.HUB_EVENT_TYPES and "power_cycle" in mqtt_ha.EVENT_TYPES


def test_dashboard_static_has_pr5_controls():
    html = (dashboard.STATIC_DIR / "index.html").read_text()
    for needle in ('id="tlDay"', 'data-mode="diagnose"', 'id="wakeLimit"', 'id="priceSensor"', 'id="upsEntity"',
                   'data-f="power_cycle.entity_id"', 'class="small ghost test-sleep"', 'data-n="on_ups"',
                   'value="audit"'):
        assert needle in html, needle
