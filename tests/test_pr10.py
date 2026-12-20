"""Wake ledger (energy and cost per wake, false wakes) and jobs (e.g. the night import)."""

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import yaml

import app as wake
import automation as automation_mod
import busy
import jobs as jobs_mod
import mqtt_ha
from history import EventStore
from ledger import Ledger
from test_app import free_port
from test_dashboard import H, login
from test_pr3 import SSH_SLEEP, base_raw, make_app, slept  # noqa: F401 - fixture
from test_pr8 import TOK, reconfigure


class FakeSvc:
    def __init__(self, server="big", key="jf"):
        self.server, self.key = server, key


def wait_until(fn, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


def listen(port):
    """Something answering on a service port, so the service counts as up."""
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    s.listen(16)
    stop = threading.Event()

    def run():
        s.settimeout(0.1)
        while not stop.is_set():
            try:
                c, _ = s.accept()
                c.close()
            except OSError:
                pass
        s.close()
    threading.Thread(target=run, daemon=True).start()
    return stop


# -- ledger ----------------------------------------------------------------------------- #
def session(store, ledger, *, source="request", path="/System/Info/Public", t0=1000.0):
    eid = store.start_wake(FakeSvc(), path=path, source=source)
    ledger.begin("big", eid, source=source, path=path, now=t0)
    ledger.tick("big", True, False, t0 + 30)
    return eid


def row(store, eid):
    return next(r for r in store.ledger(100000, now=10 ** 10) if r["id"] == eid)


def test_poll_wake_is_a_false_wake_and_costs_are_counted():
    store = EventStore(":memory:")
    store.fixed_price = 0.30
    led = Ledger(store)
    eid = session(store, led)
    led.request("big", "/System/Info/Public?x=1")      # the app asks again – same path
    led.energy("big", 20.0, None)                       # 20 Wh at the fixed price
    led.energy("big", 10.0, 0.50)                       # 10 Wh at a dynamic price
    led.tick("big", True, False, 1600)
    assert row(store, eid)["wh"] == 30 and row(store, eid)["verdict"] is None   # live values, still open
    led.tick("big", False, False, 1900)
    r = row(store, eid)
    assert r["verdict"] == "false" and r["requests"] == 1 and r["awake_s"] == 900
    assert r["cost"] == pytest.approx(0.02 * 0.30 + 0.01 * 0.50)
    assert store.kv_keys("ledger:") == []


def test_real_use_kept_awake_and_planned_wakes():
    store = EventStore(":memory:")
    led = Ledger(store)
    used = session(store, led, path="/")
    for p in ("/web/index.html", "/Users/1/Items", "/Videos/1/stream", "/Sessions/Playing"):
        led.request("big", p)
    led.tick("big", False, False, 2000)
    assert row(store, used)["verdict"] == "used" and row(store, used)["wh"] is None   # no power sensor

    held = session(store, led, t0=3000)
    led.tick("big", True, True, 3100)                   # keep-awake / job / backup window
    led.tick("big", False, False, 4000)
    assert row(store, held)["verdict"] == "used"

    planned = session(store, led, source="schedule", t0=5000)
    led.tick("big", False, False, 6000)
    assert row(store, planned)["verdict"] == ""

    led.threshold = 0                                   # detection off
    off = session(store, led, t0=7000)
    led.tick("big", False, False, 8000)
    assert row(store, off)["verdict"] == ""


def test_open_session_survives_a_restart_and_gives_up_when_never_up():
    store = EventStore(":memory:")
    led = Ledger(store)
    eid = session(store, led)
    led.request("big", "/a")
    led.tick("big", True, False, 1100)
    again = Ledger(store)                               # new process, same database
    again.request("big", "/b")
    assert again.open["big"].requests == 2
    again.tick("big", False, False, 1200)
    assert row(store, eid)["verdict"] == "false" and row(store, eid)["requests"] == 2

    never = store.start_wake(FakeSvc(), path="/x", source="request")
    led2 = Ledger(store)
    led2.begin("big", never, source="request", path="/x", now=0)
    led2.tick("big", False, False, 100)
    assert "big" in led2.open                           # still booting
    led2.tick("big", False, False, 2000)
    assert "big" not in led2.open and row(store, never)["verdict"] == ""


def test_weeks_summary():
    store = EventStore(":memory:")
    led = Ledger(store)
    now = time.time()
    for i in range(3):
        eid = session(store, led, t0=now - 3600 * (i + 1))
        led.energy("big", 50, None)
        led.tick("big", False, False, now - 3600 * (i + 1) + 600)
    weeks = store.ledger_weeks(2, now + 60)
    assert weeks[0]["wakes"] == 3 and weeks[0]["false"] == 3 and weeks[0]["wh_per_wake"] == 50
    assert weeks[0]["false_wh"] == 150


def test_forward_auth_feeds_the_ledger_and_suggests_an_ignore_rule(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP, timeout=3, check_interval=0.05)
    state, auto, ev = app.config["STATE"], app.config["AUTOMATION"], app.config["EVENTS"]
    state.cfg.host_service_map["jf.test"] = "jf"
    port = state.cfg.services["jf"].port
    c = app.test_client()
    hdr = {"X-Forwarded-Host": "jf.test", "X-Forwarded-Uri": "/System/Info/Public",
           "User-Agent": "Jellyfin-Android/2.6", "X-Forwarded-For": "10.0.0.9"}
    for _ in range(3):
        stop = None
        state.wakers["big"].send_magic_packets = lambda: None
        state.wakers["big"]._last_wake = 0.0

        def come_up():
            nonlocal stop
            stop = listen(port)
        threading.Timer(0.2, come_up).start()
        assert c.get("/forward-auth", headers=hdr).status_code == 200      # woke and came up
        c.get("/forward-auth", headers=hdr)                                  # the app polls again
        now = time.time()
        auto.tick(now, up={"big": True, "nas": False})
        stop.set()
        time.sleep(0.15)
        state.wakers["big"].forget_reachable()
        auto.tick(now + 1, up={"big": False, "nas": False})
    rows = ev.ledger(1)
    assert len(rows) == 3 and all(r["verdict"] == "false" and r["requests"] == 1 for r in rows)
    login(c)
    fw = c.get("/api/overview").get_json()["false_wakes"]
    assert fw and fw[0]["type"] == "path" and fw[0]["value"] == "/system/info/public" and fw[0]["false"] == 3
    led = c.get("/api/ledger").get_json()
    assert led["weeks"][0]["false"] == 3 and led["wakes"][0]["verdict"] == "false"
    assert c.post("/api/ignore", json={"type": "path", "value": fw[0]["value"]}, headers=H).status_code == 200
    assert c.get("/api/overview").get_json()["false_wakes"] == []       # rule exists now
    assert c.post("/api/false-wakes/dismiss", json=fw[0], headers=H).status_code == 200
    st = c.get("/v1/state").get_json()["servers"]["big"]
    assert st["last_wake_verdict"] == "false"
    rep = automation_mod.build_report(state, "week", 7, time.time() + 86400)
    assert rep["false_wakes"] == 3


def test_false_wake_threshold_option(tmp_path):
    raw = base_raw()
    raw["forward_auth"] = {"false_wake_requests": 0}
    assert wake.parse_config(raw).false_wake_requests == 0
    assert wake.parse_config(base_raw()).false_wake_requests == 3
    raw["forward_auth"] = {"false_wake_requests": -1}
    with pytest.raises(wake.ConfigError, match="false_wake_requests"):
        wake.parse_config(raw)


# -- jobs: config ------------------------------------------------------------------------ #
def job_raw(**job):
    raw = base_raw(sleep=SSH_SLEEP)
    raw["jobs"] = {"import": {"name": "Night import", "server": "big", "steps": ["wake", "sleep"], **job}}
    return raw


def test_jobs_parse():
    raw = job_raw(schedule="daily 03:00", on_error="sleep", steps=[
        "wake",
        {"command": "mountpoint -q /mnt/media", "name": "Mount da?"},
        {"sabnzbd": {"url": "http://sab:8080/", "api_key": "k", "action": "resume_pp"}},
        {"http": {"url": "http://x/hook", "method": "post", "body": {"a": 1}}, "optional": True},
        {"homeassistant": {"service": "script.turn_on", "entity_id": "script.x"}},
        {"wait": 30},
        {"wait_idle": {"checks": [{"type": "sabnzbd", "url": "http://sab:8080", "api_key": "k"}],
                       "timeout_minutes": 120}},
        "sleep"])
    raw["homeassistant"] = {"url": "http://ha:8123", "token": "t"}
    job = wake.parse_config(raw).jobs["import"]
    assert [s.type for s in job.steps] == ["wake", "command", "sabnzbd", "http", "homeassistant", "wait",
                                           "wait_idle", "sleep"]
    assert job.steps[1].describe() == "Mount da?" and job.steps[3].optional
    assert job.steps[2].args["url"] == "http://sab:8080" and job.steps[3].args["method"] == "POST"
    assert job.steps[6].args["checks"][0].type == "sabnzbd" and job.on_error == "sleep"
    assert str(job.schedule[0]) == "03:00"


@pytest.mark.parametrize("change,msg", [
    ({"server": "nope"}, "server must be one of"),
    ({"steps": []}, "steps must be a list"),
    ({"steps": ["explode"]}, "exactly one of"),
    ({"steps": [{"sabnzbd": {"url": "http://s", "api_key": "k", "action": "boom"}}]}, "action must be"),
    ({"steps": [{"http": {"url": "ftp://x"}}]}, "http://"),
    ({"steps": [{"wait_idle": {}}]}, "needs checks"),
    ({"steps": [{"homeassistant": {"service": "script.turn_on"}}]}, "Home Assistant"),
    ({"on_error": "panic"}, "on_error"),
    ({"schedule": "sometimes"}, "must look like"),
])
def test_job_errors(change, msg):
    with pytest.raises(wake.ConfigError, match=msg):
        wake.parse_config(job_raw(**change))


def test_command_and_sleep_steps_need_ssh():
    raw = base_raw()
    raw["jobs"] = {"x": {"server": "big", "steps": [{"command": "true"}]}}
    with pytest.raises(wake.ConfigError, match="needs sleep.method ssh"):
        wake.parse_config(raw)
    raw["jobs"] = {"x": {"server": "big", "steps": ["sleep"]}}
    with pytest.raises(wake.ConfigError, match="needs a sleep method"):
        wake.parse_config(raw)


# -- jobs: running ----------------------------------------------------------------------- #
class Recorder(BaseHTTPRequestHandler):
    calls: list = []

    def do_GET(self):  # noqa: N802
        Recorder.calls.append(self.path)
        body = b'{"status": true}'
        if "mode=queue" in self.path:
            body = json.dumps({"queue": {"slots": [], "paused": False}}).encode()
        elif "mode=history" in self.path:
            busy_left = sum(1 for c in Recorder.calls if "mode=history" in c) <= 2
            slots = [{"name": "Show.S01E01", "status": "Extracting"}] if busy_left else []
            body = json.dumps({"history": {"slots": slots}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET

    def log_message(self, *a):
        pass


@pytest.fixture
def sab():
    Recorder.calls = []
    srv = HTTPServer(("127.0.0.1", 0), Recorder)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def job_app(tmp_path, steps, **job):
    app = make_app(tmp_path, sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 1})
    reconfigure(app, tmp_path, {"jobs": {"import": {"name": "Night import", "server": "big", "steps": steps, **job}},
                                "api_tokens": {"ha": {"token": TOK, "scopes": ["status", "control"]}}})
    runner = app.config["STATE"].jobs
    clock = [time.time()]                             # no real waiting in tests: sleeping moves the clock
    runner.clock = lambda: clock[0]

    def fake_sleep(secs):
        time.sleep(0.005)
        clock[0] += secs
    runner.sleep = fake_sleep
    return app, runner


def test_import_job_runs_every_step(tmp_path, sab, slept, monkeypatch):
    app, runner = job_app(tmp_path, [
        "wake",
        {"sabnzbd": {"url": sab, "api_key": "k", "action": "resume_pp"}},
        {"wait_idle": {"checks": [{"type": "sabnzbd", "url": sab, "api_key": "k"}], "interval_seconds": 5,
                       "idle_checks": 2}},
        {"sabnzbd": {"url": sab, "api_key": "k", "action": "pause_pp"}},
        "sleep"])
    state = app.config["STATE"]
    port = state.cfg.services["jf"].port
    stop = listen(port)                               # already up: wake returns at once
    try:
        ok, _ = runner.start("import", "test", wait=True)
    finally:
        stop.set()
    last = runner.last("import")
    assert ok and last["status"] == "ok", last
    assert any("mode=resume_pp" in c for c in Recorder.calls) and any("mode=pause_pp" in c for c in Recorder.calls)
    assert sum(1 for c in Recorder.calls if "mode=history" in c) == 4    # busy, busy, idle, idle
    assert slept == ["127.0.0.1"]
    assert [l["ok"] for l in last["log"]] == [True] * 5
    jobs_ev = app.config["EVENTS"].recent(kind="job")
    assert jobs_ev[0]["status"] == "ok" and jobs_ev[0]["service"] == "import"
    assert json.loads(app.config["EVENTS"].kv_get("job:import"))["status"] == "ok"


def test_failed_step_stops_and_puts_back_to_sleep(tmp_path, slept):
    app, runner = job_app(tmp_path, [{"http": {"url": f"http://127.0.0.1:{free_port()}/x"}, "optional": True},
                                     {"http": {"url": f"http://127.0.0.1:{free_port()}/y"}},
                                     {"wait": 1}], on_error="sleep")
    runner.start("import", "test", wait=True)
    last = runner.last("import")
    assert last["status"] == "error" and last["message"].startswith("step 2:")
    assert [l["ok"] for l in last["log"]] == [False, False, True]       # optional fail, fail, back to sleep
    assert slept == ["127.0.0.1"]


def test_cancel_and_holds_and_api(tmp_path, slept):
    app, runner = job_app(tmp_path, [{"wait": 3600}])
    state, auto = app.config["STATE"], app.config["AUTOMATION"]
    c = app.test_client()
    h = {"X-Wake-Token": TOK}
    assert c.post("/v1/job/import/run", headers=h).status_code == 202
    assert c.post("/v1/job/import/run", headers=h).status_code == 409          # already running
    assert wait_until(lambda: runner.running("import"))
    st = c.get("/v1/state", headers=h).get_json()
    assert st["jobs"]["import"]["running"] and st["servers"]["big"]["jobs_running"] == ["import"]
    now = time.time()
    auto.tick(now, up={"big": True, "nas": False})
    state.activity["big"] = state.started = auto.awake_since["big"] = now - 3600
    auto.tick(now + 1, up={"big": True, "nas": False})
    time.sleep(0.1)
    assert slept == [] and auto.holds["big"][0]["type"] == "job"           # the job keeps it awake
    assert c.post("/v1/job/import/cancel", headers=h).status_code == 200
    assert wait_until(lambda: not runner.running("import"))
    assert runner.last("import")["status"] == "cancelled"
    assert c.post("/v1/job/nope/run", headers=h).status_code == 404
    assert c.post("/v1/job/import/run").status_code == 401


def test_schedule_starts_the_job(tmp_path):
    app, runner = job_app(tmp_path, [{"wait": 1}], schedule="03:00")
    auto = app.config["AUTOMATION"]
    t0 = time.mktime((2026, 12, 21, 2, 59, 50, 0, 0, -1))
    auto.last_tick = t0
    auto.tick(t0 + 20, up={"big": False, "nas": False})
    assert wait_until(lambda: runner.last("import") and runner.last("import")["source"] == "schedule")


def test_dashboard_jobs_and_yaml_round_trip(tmp_path, slept):
    app, runner = job_app(tmp_path, [{"sabnzbd": {"url": "http://sab:8080", "api_key": "secret-key",
                                                  "action": "pause_pp"}}, {"wait": 1}])
    c = app.test_client()
    login(c)
    jobs = c.get("/api/overview").get_json()["jobs"]
    assert jobs[0]["key"] == "import" and jobs[0]["steps"] == ["SABnzbd pause_pp", "wait 1 s"]
    cfg = c.get("/api/config").get_json()["config"]
    assert "secret-key" not in cfg["jobs_yaml"] and "********" in cfg["jobs_yaml"]
    cfg["jobs_yaml"] = cfg["jobs_yaml"].replace("name: Night import", "name: Nachtimport")
    cfg["forward_auth"]["false_wake_requests"] = 5
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    assert raw["jobs"]["import"]["name"] == "Nachtimport"
    assert raw["jobs"]["import"]["steps"][0]["sabnzbd"]["api_key"] == "secret-key"
    assert raw["forward_auth"]["false_wake_requests"] == 5
    cfg = c.get("/api/config").get_json()["config"]
    cfg["jobs_yaml"] = "import: [broken"
    r = c.put("/api/config", json=cfg, headers=H)
    assert r.status_code == 400 and "Jobs" in r.get_json()["error"]
    cfg["jobs_yaml"] = ""
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    assert "jobs" not in yaml.safe_load((tmp_path / "config.yaml").read_text())


def test_dashboard_run_and_cancel(tmp_path):
    app, runner = job_app(tmp_path, [{"wait": 3600}])
    c = app.test_client()
    login(c)
    assert c.post("/api/jobs/import/run", headers=H).status_code == 200
    assert wait_until(lambda: runner.running("import"))
    assert c.post("/api/jobs/import/cancel", headers=H).status_code == 200
    assert wait_until(lambda: not runner.running("import"))
    assert c.post("/api/jobs/import/cancel", headers=H).status_code == 409
    audit = [e["source"] for e in app.config["EVENTS"].recent(kind="audit")]
    assert "job" in audit and "job_cancel" in audit


def test_mqtt_has_job_entities_and_commands(tmp_path):
    app, runner = job_app(tmp_path, [{"wait": 1}])
    auto = app.config["AUTOMATION"]
    bridge = mqtt_ha.MQTTBridge.__new__(mqtt_ha.MQTTBridge)
    bridge.auto, bridge.cfg = auto, mqtt_ha.MQTTConfig(enabled=True, host="x")
    bridge.base, bridge.connected = "wake-on-demand", False
    topics = bridge.discovery()
    assert "homeassistant/sensor/wod_big/job_import/config" in topics
    assert topics["homeassistant/button/wod_big/job_import_run/config"]["command_topic"] == \
        "wake-on-demand/job/import/run/set"
    bridge.publish_job = lambda key: None
    bridge.handle_command("wake-on-demand/job/import/run/set", "")
    assert wait_until(lambda: runner.last("import") and runner.last("import")["source"] == "homeassistant")


# -- SABnzbd busy check -------------------------------------------------------------- #
def test_sabnzbd_busy_check(monkeypatch):
    answers = {}
    monkeypatch.setattr(busy, "sab_api", lambda url, key, mode, **p: answers[mode])
    c = busy.parse_busy([{"type": "sabnzbd", "url": "http://sab:8080", "api_key": "k"}], "b")[0]
    answers.update(queue={"queue": {"slots": [{"filename": "Film", "percentage": "42", "status": "Downloading"}]}},
                   history={"history": {"slots": []}})
    assert busy.run_check(c, None, None) == "SABnzbd: Film (42 %)"
    answers.update(queue={"queue": {"slots": []}}, history={"history": {"slots": [{"name": "S1", "status": "Queued"}]}})
    assert busy.run_check(c, None, None) == "SABnzbd: S1 (queued)"
    c2 = busy.parse_busy([{"type": "sabnzbd", "url": "http://sab:8080", "api_key": "k", "queued": False}], "b")[0]
    assert busy.run_check(c2, None, None) is None
    answers.update(history={"history": {"slots": [{"name": "S1", "status": "Completed"}]}})
    assert busy.run_check(c, None, None) is None


def test_notification_texts_for_jobs():
    import notify
    for lang in ("en", "de"):
        title, body = notify.TEXTS[lang]["job_failed"]
        assert "{job}" in title and "{error}" in body
    assert "job_failed" in notify.DEFAULT_ON and "job_done" not in notify.DEFAULT_ON
    assert jobs_mod.STEP_TYPES


def test_wake_step_waits_for_boot_and_can_be_cancelled(tmp_path):
    app, runner = job_app(tmp_path, ["wake"])
    state = app.config["STATE"]
    sent = []
    state.wakers["big"].send_magic_packets = lambda: sent.append(1)
    port = state.cfg.services["jf"].port
    real_sleep = runner.sleep
    stop = []

    def boot_after_a_while(secs):            # the server comes up during the job's wait
        real_sleep(secs)
        if len(sent) and not stop:
            stop.append(listen(port))
    runner.sleep = boot_after_a_while
    runner.start("import", "test", wait=True)
    stop[0].set()
    assert sent and runner.last("import")["status"] == "ok"
    assert runner.last("import")["log"][0]["text"].startswith("wake: up after")

    time.sleep(0.2)
    state.wakers["big"].forget_reachable()
    runner.sleep = real_sleep
    runner.start("import", "test")
    assert wait_until(lambda: runner.running("import"))
    runner.cancel("import")
    assert wait_until(lambda: not runner.running("import"), 3)
    assert runner.last("import")["status"] == "cancelled"
