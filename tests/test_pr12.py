"""After 1.5, part 2: job templates and chains, sleep prediction, wake on a DNS lookup and the
Lovelace card."""

import shutil
import subprocess
import time
from pathlib import Path

import pytest
import yaml

import app as wake
import dnswake
import jobs
import predict
from test_dashboard import H, login
from test_pr3 import SSH_SLEEP, make_app, slept  # noqa: F401 - fixture
from test_pr8 import reconfigure

ROOT = Path(__file__).resolve().parent.parent


def at(days_ago, hour, minute=0, now=None):
    """A timestamp `days_ago` days before now at hour:minute local time."""
    now = now or time.time()
    lt = time.localtime(now - days_ago * 86400)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, minute, 0, 0, 0, -1))


# -- job templates and chains --------------------------------------------------------------- #
def test_templates_parse_for_a_server():
    servers = wake.parse_config({"servers": {"big": {
        "mac": "aa:bb:cc:dd:ee:ff", "ip": "127.0.0.1", "services": {"jf": {"port": 8096}}, "sleep": SSH_SLEEP,
        "busy_checks": [{"type": "sonarr", "url": "http://x:8989", "api_key": "k"}]}}}).servers
    for tp in jobs.templates("big"):
        raw = yaml.safe_load(tp["yaml"])
        assert list(raw) == [tp["key"]] and raw[tp["key"]]["server"] == "big"
        parsed = jobs.parse_jobs(raw, servers)
        assert parsed[tp["key"]].steps[0].type == "wake"


def test_chain_validation():
    servers = wake.parse_config({"servers": {"big": {"mac": "aa:bb:cc:dd:ee:ff", "ip": "127.0.0.1",
                                                     "services": {"jf": {"port": 8096}}}}}).servers
    ok = jobs.parse_jobs({"a": {"server": "big", "steps": ["wake"], "then": "b"},
                          "b": {"server": "big", "steps": [{"wait": 1}]}}, servers)
    assert ok["a"].then == ("b",) and ok["b"].then == ()
    with pytest.raises(jobs.JobError, match="unknown job"):
        jobs.parse_jobs({"a": {"server": "big", "steps": ["wake"], "then": ["x"]}}, servers)
    with pytest.raises(jobs.JobError, match="loop"):
        jobs.parse_jobs({"a": {"server": "big", "steps": ["wake"], "then": ["b"]},
                         "b": {"server": "big", "steps": ["wake"], "then": ["a"]}}, servers)


def test_chain_starts_the_next_job(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"jobs": {"imp": {"server": "big", "steps": [{"wait": 1}], "then": ["bak"]},
                                         "bak": {"server": "big", "steps": [{"wait": 1}]},
                                         "bad": {"server": "big", "steps": [{"http": "http://127.0.0.1:1/x"}],
                                                 "then": ["bak"]}}})
    state = app.config["STATE"]
    state.jobs.sleep = lambda s: None
    state.jobs.start("imp", "dashboard", wait=True)
    for _ in range(100):
        if state.jobs.last("bak"):
            break
        time.sleep(0.02)
    bak = state.jobs.last("bak")
    assert bak and bak["source"] == "after imp"
    state.jobs.runs.pop("bak")
    state.events.kv_delete("job:bak")
    state.jobs.start("bad", "dashboard", wait=True)
    time.sleep(0.1)
    assert state.jobs.last("bad")["status"] == "error" and state.jobs.last("bak") is None
    assert state.jobs.info()["imp"]["then"] == ["bak"]


def test_template_endpoint(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    c = app.test_client()
    login(c)
    d = c.get("/api/job-templates?server=big").json
    keys = [x["key"] for x in d["templates"]]
    assert "night_import" in keys and "server: big" in d["templates"][0]["yaml"]
    assert c.get("/api/job-templates?server=nope").status_code == 400


# -- prediction --------------------------------------------------------------------------------- #
def test_model_shares_and_next_use():
    now = at(0, 12)
    # Fridays 19:05 in 3 of the last 4 weeks, plus a single Tuesday
    fri = (4 - time.localtime(now).tm_wday) % 7  # days until Friday
    wakes = [at(7 * w - fri, 19, 5, now) for w in (1, 2, 3)] + [at(10, 9, 0, now)]
    model = predict.build(wakes, 4, now, first_seen=now - 40 * 86400)
    assert model.weeks == 4
    assert model.share(4, 19) == 0.75
    nxt = predict.next_use(model, now, 0.5, horizon_hours=24 * 7)
    assert nxt and time.localtime(nxt["at"]).tm_wday == 4 and time.localtime(nxt["at"]).tm_hour == 19
    assert time.localtime(nxt["at"]).tm_min == 5
    assert predict.usual_times(model, 0.5) == ["fri 19–20"]
    assert len(model.grid()) == 7 and len(model.grid()[0]) == 24
    # too little history: no prediction
    young = predict.build(wakes, 4, now, first_seen=now - 3 * 86400)
    assert young.weeks == 1 and predict.next_use(young, now, 0.5) is None
    assert not predict.quiet_ahead(young, now)


def test_parse_predict():
    assert predict.parse_predict(True, "x") == predict.PredictConfig(prewake=True)
    assert predict.parse_predict(None, "x") is None
    p = predict.parse_predict({"prewake": False, "early_sleep_minutes": 15, "min_share": 0.6}, "x")
    assert not p.prewake and p.early_sleep_minutes == 15 and p.min_share == 0.6
    with pytest.raises(predict.PredictError):
        predict.parse_predict({"weeks": 1}, "x")
    with pytest.raises(wake.ConfigError, match="sleep method"):
        wake.parse_config({"servers": {"big": {"mac": "aa:bb:cc:dd:ee:ff", "ip": "127.0.0.1",
                                               "services": {"jf": {"port": 8096}},
                                               "predict": {"early_sleep_minutes": 10}}}})


def _seed_usage(state, now, hour, weeks=4, false_too=True):
    svc = state.cfg.services["jf"]
    for w in range(1, weeks + 1):
        eid = state.events.start_wake(svc, host="jf.example.com", source="request")
        state.events._db.execute("UPDATE events SET ts = ?, verdict = 'used' WHERE id = ?",
                                 (now - w * 7 * 86400 + hour * 0, eid))
    if false_too:
        eid = state.events.start_wake(svc, source="request")
        state.events._db.execute("UPDATE events SET ts = ?, verdict = 'false' WHERE id = ?", (now - 86400, eid))
    state.events._db.execute("INSERT INTO events (ts, last_ts, kind) VALUES (?, ?, 'config')",
                             (now - 60 * 86400, now - 60 * 86400))


def test_prewake_before_the_usual_time(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, predict={"lead_minutes": 10})
    state, auto = app.config["STATE"], app.config["AUTOMATION"]
    usual = time.time() + 5 * 60          # in 5 minutes, same weekday as the last 4 weeks
    _seed_usage(state, usual, 0)
    woken = []
    state.wake_server = lambda key, **kw: woken.append((key, kw["source"])) or True
    info = state.prediction("big")
    assert info["weeks"] >= 4 and abs(info["next_use"] - usual) < 120
    auto.tick(time.time(), up={"big": False, "nas": False})
    assert woken == [("big", "prediction")]
    auto.tick(time.time() + 1, up={"big": False, "nas": False})
    assert len(woken) == 1                 # once per slot
    # the overview and /v1 show it
    c = app.test_client()
    login(c)
    big = next(s for s in c.get("/api/overview").json["servers"] if s["key"] == "big")
    assert big["prediction"]["next_use"] and len(big["prediction"]["grid"]) == 7


def test_early_sleep_when_usually_not_needed(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 60})
    reconfigure(app, tmp_path, predict={"prewake": False, "early_sleep_minutes": 10})
    state, auto = app.config["STATE"], app.config["AUTOMATION"]
    _seed_usage(state, time.time() + 12 * 3600, 0, false_too=False)    # used half a day from now only
    server = state.cfg.servers["big"]
    assert auto.idle_limit(server) == 600
    state._models.clear()
    reconfigure(app, tmp_path, predict={"prewake": False, "early_sleep_minutes": 10, "min_share": 0.5},
                auto_sleep={"idle_minutes": 60})
    _seed_usage(state, time.time() + 1800, 0, false_too=False)         # used in half an hour
    state._models.clear()
    assert auto.idle_limit(state.cfg.servers["big"]) == 3600


def test_false_wakes_do_not_count(tmp_path):
    app = make_app(tmp_path)
    state = app.config["STATE"]
    svc = state.cfg.services["jf"]
    eid = state.events.start_wake(svc, source="request")
    state.events._db.execute("UPDATE events SET verdict = 'false' WHERE id = ?", (eid,))
    state.events.start_wake(svc, source="dns")
    state.events.start_wake(svc, source="schedule")
    assert len(state.events.used_wakes(4)["big"]) == 1


# -- DNS pre-wake ----------------------------------------------------------------------------- #
def test_parse_dns_and_times():
    cfg = dnswake.parse_dns({"url": "http://192.168.7.4:3000/", "username": "a", "password": "b",
                             "clients": "192.168.7.40, 10.0.0.0/8", "interval_seconds": 3})
    assert cfg.url == "http://192.168.7.4:3000" and len(cfg.clients) == 2 and cfg.interval == 3
    assert dnswake.parse_dns(None) is None
    with pytest.raises(dnswake.DnsError):
        dnswake.parse_dns({"url": "192.168.7.4"})
    ts = dnswake.parse_time("2026-12-20T19:20:46.123456789+01:00")
    assert ts == pytest.approx(dnswake.parse_time("2026-12-20T18:20:46Z") + 0.123456, abs=1e-5)
    assert dnswake.parse_time("nonsense") is None
    assert dnswake.client_ok(cfg, "192.168.7.40") and dnswake.client_ok(cfg, "10.1.2.3")
    assert not dnswake.client_ok(cfg, "192.168.7.41")


def _entry(ts, host, client="192.168.7.40"):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts)) + ".5" + time.strftime("%z", time.localtime(ts))
    stamp = stamp[:-2] + ":" + stamp[-2:]
    return {"time": stamp, "question": {"name": host + ".", "type": "A"}, "client": client}


def test_dns_lookup_wakes_the_server(tmp_path):
    app = make_app(tmp_path)
    raw = reconfigure(app, tmp_path, {"dns_prewake": {"url": "http://adguard:3000", "ignore_clients": ["192.168.7.2"]}})
    assert raw
    state = app.config["STATE"]
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["servers"]["big"]["services"]["jf"]["hosts"] = ["jf.example.com"]
    path.write_text(yaml.safe_dump(raw))
    state.apply(wake.load_config(path))
    calls = []
    state.wake_service = lambda svc, **kw: calls.append((svc.key, kw["source"], kw["client"], kw["host"]))
    watcher = app.config["DNS"]
    now = time.time()
    watcher.last_seen = now - 30
    entries = [_entry(now - 100, "jf.example.com"),            # too old
               _entry(now - 5, "other.example.com"),           # not ours
               _entry(now - 4, "jf.example.com", "192.168.7.2"),   # ignored client
               _entry(now - 3, "jf.example.com"),
               _entry(now - 2, "jf.example.com")]              # same server again: once only
    watcher.fetch = lambda cfg: entries
    assert watcher.poll(now) == ["jf"]
    assert calls == [("jf", "dns", "192.168.7.40", "jf.example.com")]
    assert watcher.status["ok"] and watcher.status["last_hit"]["host"] == "jf.example.com"
    # quiet hours stop it, like a request
    state._dns_woken.clear()
    state.quiet_now = lambda server: True
    watcher.last_seen = now - 1
    watcher.fetch = lambda cfg: [_entry(now, "jf.example.com")]
    assert watcher.poll(now + 1) == []
    # AdGuard errors are shown, not raised
    def broken(cfg):
        raise dnswake.DnsError("AdGuard Home not reachable: refused")
    watcher.fetch = broken
    assert watcher.poll(now + 2) == [] and watcher.status["ok"] is False


def test_dns_wake_is_judged_by_the_ledger(tmp_path):
    app = make_app(tmp_path)
    state = app.config["STATE"]
    from ledger import Session
    s = Session(1, "big", time.time(), "dns", "")
    s.seen_up = True
    assert state.ledger.verdict(s) in ("false", "used")


def test_settings_round_trip(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"dns_prewake": {"url": "http://192.168.7.4:3000", "username": "admin",
                                                "password": "dns-secret", "clients": ["192.168.7.40"]}},
                predict={"early_sleep_minutes": 15, "weeks": 8})
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    assert cfg["dns_prewake"]["password"] == "********"
    assert cfg["servers"]["big"]["predict"]["enabled"] and cfg["servers"]["big"]["predict"]["weeks"] == 8
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    assert raw["dns_prewake"] == {"url": "http://192.168.7.4:3000", "username": "admin", "password": "dns-secret",
                                  "clients": ["192.168.7.40"]}
    assert raw["servers"]["big"]["predict"] == {"early_sleep_minutes": 15.0, "weeks": 8}
    cfg["servers"]["big"]["predict"]["enabled"] = False
    cfg["dns_prewake"]["url"] = ""
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    assert "predict" not in raw["servers"]["big"] and "dns_prewake" not in raw


def test_dns_test_endpoint(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    c = app.test_client()
    login(c)
    now = time.time()
    monkeypatch.setattr(dnswake, "fetch", lambda cfg, limit=200: [_entry(now, "jf.example.com"), _entry(now, "x.org")])
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["servers"]["big"]["services"]["jf"]["hosts"] = ["jf.example.com"]
    path.write_text(yaml.safe_dump(raw))
    app.config["STATE"].apply(wake.load_config(path))
    d = c.post("/api/dns/test", json={"url": "http://adguard:3000"}, headers=H).json
    assert d["entries"] == 2 and d["matching"] == 1 and d["hosts"] == ["jf.example.com"]
    assert c.post("/api/dns/test", json={"url": "nope"}, headers=H).status_code == 400


# -- static pieces ---------------------------------------------------------------------------- #
def test_card_and_dashboard_pieces():
    card = ROOT / "custom_components/wake_on_demand/frontend/wake-on-demand-card.js"
    text = card.read_text()
    assert "customElements.define('wake-on-demand-card'" in text and "translation_key" in text
    if shutil.which("node"):
        subprocess.run(["node", "--check", str(card)], check=True)
        table = text[text.index("const TEXT = {"):text.index("const COLORS")]
        script = table + ";const k=(l)=>Object.keys(TEXT[l]).join();if(k('en')!==k('de'))process.exit(1)"
        subprocess.run(["node", "-e", script], check=True)     # every text exists in both languages
    html = (ROOT / "static/index.html").read_text()
    for el in ("tplPick", "tplAdd", "dnsUrl", "dnsTest", "usageCard", 'data-f="predict.enabled"'):
        assert el in html
    assert "predict.py" in (ROOT / "Dockerfile").read_text() and "dnswake.py" in (ROOT / "Dockerfile").read_text()
