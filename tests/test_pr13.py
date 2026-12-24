"""Before 1.6: more self-checks, connected plugins, Pi-hole, prediction in Home Assistant, the
Jellyfin template, the card editor and progress on the family page."""

import io
import json
import shutil
import subprocess
import time
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import app as wake
import dnswake
import family
import gitbackup
import jobs
import mqtt_ha
import predict
import smart
from test_dashboard import H, login
from test_pr3 import SSH_SLEEP, make_app, slept  # noqa: F401 - fixture
from test_pr8 import TOK, reconfigure
from test_pr12 import _seed_usage, at

ROOT = Path(__file__).resolve().parent.parent


# -- Pi-hole 6 -------------------------------------------------------------------------------- #
def test_pihole_config_and_lookups():
    cfg = dnswake.parse_dns({"type": "pihole", "url": "http://192.168.7.5/", "password": "app-pw"})
    assert cfg.kind == "pihole" and dnswake.source_name(cfg) == "Pi-hole"
    assert dnswake.source_name(dnswake.parse_dns({"url": "http://a:3000"})) == "AdGuard Home"
    with pytest.raises(dnswake.DnsError):
        dnswake.parse_dns({"type": "bind", "url": "http://a"})
    now = time.time()
    entries = [{"time": now - 1, "domain": "jf.example.com", "client": {"ip": "192.168.7.40", "name": "tv"}},
               {"time": now - 2, "domain": "x.org", "client": {"ip": "192.168.7.41"}}]
    assert dnswake.lookups(entries) == [(now - 2, "x.org", "192.168.7.41"),
                                        (now - 1, "jf.example.com", "192.168.7.40")]


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_pihole_fetch_logs_in_and_retries(monkeypatch):
    dnswake._PIHOLE_SID.clear()
    cfg = dnswake.parse_dns({"type": "pihole", "url": "http://ph", "password": "pw"})
    calls = []
    expired = {"once": True}

    def urlopen(req, timeout=5):
        calls.append((req.get_method(), req.full_url, req.headers.get("X-ftl-sid")))
        if req.full_url.endswith("/api/auth"):
            assert json.loads(req.data) == {"password": "pw"}
            sid = "sid1" if len([c for c in calls if c[1].endswith("/api/auth")]) == 1 else "sid2"
            return _Resp(json.dumps({"session": {"valid": True, "sid": sid, "validity": 300}}).encode())
        if expired["once"]:
            expired["once"] = False
            raise urllib.error.HTTPError(req.full_url, 401, "expired", {}, None)
        return _Resp(json.dumps({"queries": [{"time": 1, "domain": "a.b"}]}).encode())

    monkeypatch.setattr(dnswake.urllib.request, "urlopen", urlopen)
    assert dnswake.fetch(cfg, 50) == [{"time": 1, "domain": "a.b"}]
    assert [c[0] for c in calls] == ["POST", "GET", "POST", "GET"]
    assert "length=50" in calls[1][1] and calls[1][2] == "sid1" and calls[3][2] == "sid2"
    # the session is cached
    calls.clear()
    dnswake.fetch(cfg)
    assert [c[0] for c in calls] == ["GET"]

    def refused(req, timeout=5):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)
    dnswake._PIHOLE_SID.clear()
    monkeypatch.setattr(dnswake.urllib.request, "urlopen", refused)
    with pytest.raises(dnswake.DnsError, match="password"):
        dnswake.fetch(cfg)


def test_pihole_round_trip(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"dns_prewake": {"type": "pihole", "url": "http://192.168.7.5", "password": "ph-pw"}})
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    assert cfg["dns_prewake"]["type"] == "pihole" and cfg["dns_prewake"]["password"] == "********"
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    assert raw["dns_prewake"] == {"type": "pihole", "url": "http://192.168.7.5", "password": "ph-pw"}


# -- connected plugins and instances -------------------------------------------------------- #
def test_zoraxy_plugin_shows_up(tmp_path):
    app = make_app(tmp_path)
    reconfigure(app, tmp_path, {"api_tokens": {"dmz": {"token": TOK, "scopes": ["peer"]}}})
    for w in app.config["STATE"].wakers.values():
        w.send_magic_packets = lambda: None
    c = app.test_client()
    r = c.post("/peer/wake", json={"server": "big", "service": "jf"},
               headers={"X-Wake-Token": TOK, "X-Wake-Instance": "zoraxy-dmz",
                        "User-Agent": "zoraxy-wake-on-demand/1.6.0"})
    assert r.status_code in (200, 202)
    c.post("/peer/activity", json={"server": "big"},
           headers={"X-Wake-Token": TOK, "X-Wake-Instance": "intern", "User-Agent": "python-urllib/3"})
    peers = {p["name"]: p for p in wake.peer_list(app.config["EVENTS"])}
    assert peers["zoraxy-dmz"]["kind"] == "zoraxy" and peers["zoraxy-dmz"]["version"] == "1.6.0"
    assert peers["zoraxy-dmz"]["asks"] == 1 and peers["zoraxy-dmz"]["last_ask"]
    if "intern" in peers:
        assert peers["intern"]["kind"] == "instance" and peers["intern"]["asks"] == 0
    login(c)
    ov = c.get("/api/overview").json
    assert any(p["name"] == "zoraxy-dmz" for p in ov["peers"])
    checks = c.get("/api/diagnose").json["checks"]
    assert any(ch["name"].startswith("Zoraxy plugin zoraxy-dmz") for ch in checks)


# -- self-check ------------------------------------------------------------------------------ #
def test_gitbackup_check(monkeypatch):
    cfg = gitbackup.parse_backup({"repo": "https://github.com/mike/wake-config", "token": "t", "secrets": True})
    answers = iter([(200, {"private": True, "permissions": {"push": True}}),
                    (200, {"private": False, "permissions": {"push": True}}),
                    (200, {"private": True, "permissions": {"push": False}}),
                    (404, {"message": "Not Found"}), (401, {})])
    monkeypatch.setattr(gitbackup, "_call", lambda cfg, m, url, body=None: next(answers))
    assert gitbackup.check(cfg)[0] == "ok"
    status, detail = gitbackup.check(cfg)
    assert status == "warn" and "public" in detail
    assert "not write" in gitbackup.check(cfg)[1]
    assert gitbackup.check(cfg)[0] == "error"
    assert "rejected" in gitbackup.check(cfg)[1]


def test_smartctl_probe(monkeypatch):
    server = SimpleNamespace(ip="10.0.0.9", smart=smart.SmartConfig(sudo=True),
                             sleep=wake.parse_config({"servers": {"big": {
                                 "mac": "aa:bb:cc:dd:ee:ff", "ip": "10.0.0.9", "services": {"jf": {"port": 1}},
                                 "sleep": SSH_SLEEP}}}).servers["big"].sleep)
    seen = []

    def run(cmd, **kw):
        seen.append(cmd)
        return SimpleNamespace(returncode=out[0], stdout=out[1], stderr=out[2])
    monkeypatch.setattr(smart.subprocess, "run", run)
    out = (0, "smartctl 7.4 2023-08-01 r5530 [x86_64-linux] (local build)\n", "")
    assert smart.probe(server) == ("ok", out[1].strip()[:80])
    assert "sudo -n smartctl --version" in " ".join(seen[0])
    out = (0, "smartctl 6.6 2017-11-05\n", "")
    assert smart.probe(server)[0] == "warn"
    out = (1, "", "sudo: a password is required\n")
    status, detail = smart.probe(server)
    assert status == "error" and "NOPASSWD" in detail
    out = (127, "", "bash: smartctl: command not found\n")
    assert "smartmontools" in smart.probe(server)[1]


def test_diagnose_has_the_new_checks(tmp_path, slept, monkeypatch):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"dns_prewake": {"url": "http://adguard:3000"},
                                "config_backup": {"repo": "https://github.com/mike/wake-config", "token": "t"}},
                smart={"sudo": True})
    monkeypatch.setattr(dnswake, "fetch", lambda cfg, limit=200: [])
    monkeypatch.setattr(gitbackup, "check", lambda cfg: ("ok", "mike/wake-config"))
    c = app.test_client()
    login(c)
    checks = {(ch["area"], ch["name"]): ch for ch in c.get("/api/diagnose").json["checks"]}
    assert checks[("DNS pre-wake", "AdGuard Home")]["status"] == "ok"
    assert checks[("app", "Config backup")]["status"] == "ok"
    smartctl = [ch for (area, name), ch in checks.items() if name == "smartctl"]
    assert smartctl and smartctl[0]["status"] in ("ok", "warn", "error")


# -- prediction --------------------------------------------------------------------------------- #
def test_usual_times_merge_days():
    now = time.time()
    lt = time.localtime(now)
    wakes = []
    for w in range(1, 5):
        for d in range(7):
            ts = at(w * 7 + d, 20, 15, now)
            if time.localtime(ts).tm_wday < 5:            # Monday to Friday 20–21
                wakes.append(ts)
    model = predict.build(wakes, 4, now, first_seen=now - 60 * 86400)
    assert predict.usual_times(model, 0.5) == ["mon–fri 20–21"]
    assert predict.usual_times(model, 0.5, "de") == ["Mo–Fr 20–21"]
    assert lt  # keep the local time import used


def test_mqtt_shows_the_prediction(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, predict={"prewake": False})
    state = app.config["STATE"]
    usual = time.time() + 3600
    _seed_usage(state, usual, 0)
    auto = app.config["AUTOMATION"]
    st = mqtt_ha.server_state(auto, "big")
    assert st["predicted_use"] and st["predicted_share"] >= 0.5 and st["usual_times"]
    bridge = mqtt_ha.MQTTBridge.__new__(mqtt_ha.MQTTBridge)
    bridge.auto, bridge.cfg, bridge.base = auto, mqtt_ha.MQTTConfig(enabled=True, host="x"), "wake-on-demand"
    topics = bridge.discovery()
    pred = next(p for t, p in topics.items() if t.endswith("/predicted_use/config"))
    assert pred["device_class"] == "timestamp" and "json_attributes_template" in pred


def test_early_sleep_reason(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, predict={"prewake": False, "early_sleep_minutes": 10},
                auto_sleep={"idle_minutes": 60})
    auto = app.config["AUTOMATION"]
    server = app.config["STATE"].cfg.servers["big"]
    auto.state.prediction_model = lambda key, now=None: predict.Model(4)    # never used: quiet ahead
    assert auto.early_sleep(server)
    assert auto.idle_limit(server) == 10 * 60


# -- jobs, card, family page ------------------------------------------------------------------- #
def test_jellyfin_template():
    tp = next(t for t in jobs.templates("big") if t["key"] == "jellyfin_scan")
    raw = yaml.safe_load(tp["yaml"])["jellyfin_scan"]
    assert raw["steps"][1]["http"]["url"].endswith("/Library/Refresh") and raw["on_error"] == "sleep"


def test_family_page_progress_texts():
    for lang in ("en", "de"):
        assert {"since", "longer", "ready"} <= set(family.TEXTS[lang])
    cfg = family.parse_family({"servers": ["big"]}, {"big": object()})
    page = family.render_page(cfg, "de", [], False)
    assert "indef" in page and "Bereit!" in page


def test_card_has_an_editor():
    card = (ROOT / "custom_components/wake_on_demand/frontend/wake-on-demand-card.js").read_text()
    assert "getConfigElement" in card and "customElements.define('wake-on-demand-card-editor'" in card
    if shutil.which("node"):
        subprocess.run(["node", "--check", str(ROOT / "static/app.js")], check=True)
    html = (ROOT / "static/index.html").read_text()
    assert 'id="dnsType"' in html and 'id="peers"' in html
