"""After 1.5: quarantine, cheapest hour, ntfy buttons, family page, SMART, cost per client,
config backup to Git, more metrics, and the self-check with large Home Assistant installs."""

import base64
import json
import time

import pytest
import yaml

import app as wake
import gitbackup
import notify
import power
import prices
import smart
import timeplan
from history import EventStore
from test_dashboard import H, login
from test_pr3 import SSH_SLEEP, make_app, slept  # noqa: F401 - fixture
from test_pr8 import TOK, reconfigure


def midnight(days=0):
    lt = time.localtime()
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + days, 0, 0, 0, 0, 0, -1))


# -- price forecast and cheapest hour ---------------------------------------------------- #
def test_forecast_shapes():
    m = midnight()
    nordpool = {"attributes": {"raw_today": [
        {"start": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(m + h * 3600)),
         "end": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(m + (h + 1) * 3600)), "value": 0.30 - h / 100}
        for h in range(24)]}}
    slots = prices.forecast(nordpool, now=m + 60)
    assert len(slots) == 24 and slots[0][0] == m and slots[0][2] == pytest.approx(0.30)
    plain = prices.forecast({"attributes": {"today": [0.2] * 24, "tomorrow": [0.1] * 24}}, now=m + 60)
    assert len(plain) == 48 and plain[24][0] == midnight(1) and plain[24][2] == 0.1
    epex = prices.forecast({"attributes": {"data": [
        {"start_time": "2026-12-20T00:00:00+00:00", "end_time": "2026-12-20T01:00:00+00:00", "price_per_kwh": 0.12},
        {"start_time": "2026-12-20T01:00:00+00:00", "price_per_kwh": 0.11}]}})
    assert epex[0][2] == 0.12 and epex[1][1] - epex[1][0] == 3600
    tibber = prices.forecast({"attributes": {"today": [{"startsAt": "2026-12-20T03:00:00+01:00", "total": 0.25}]}})
    assert tibber == [(tibber[0][0], tibber[0][0] + 3600, 0.25)]
    assert prices.forecast({"attributes": {"friendly_name": "x"}}) == []


def test_cheapest_start_and_plan():
    m = midnight(1)
    # cheapest 2 h between 00:00 and 06:00: 03:00-05:00
    slots = [(m + h * 3600, m + (h + 1) * 3600, p) for h, p in enumerate([0.3, 0.28, 0.25, 0.1, 0.12, 0.3, 0.4])]
    assert prices.cheapest_start(slots, m, m + 6 * 3600, 2) == m + 3 * 3600
    assert prices.cheapest_start([], m, m + 6 * 3600, 2) is None          # no prices -> caller starts at ws
    cheap = prices.parse_cheapest({"window": "00:00-06:00", "hours": 2}, "x")
    start, ws, we, fc = prices.plan(cheap, slots, m - 3600)
    assert (start, ws, we, fc) == (m + 3 * 3600, m, m + 6 * 3600, True)
    with pytest.raises(prices.PriceError):
        prices.parse_cheapest({"window": "00:00-01:00", "hours": 2}, "x")


def test_window_instance_overnight():
    w = timeplan.parse_windows("22:00-02:00", "x")[0]
    ws, we = prices.window_instance(w, midnight() + 23 * 3600)
    assert ws == midnight() + 22 * 3600 and we == midnight(1) + 2 * 3600


def test_job_runs_once_in_the_cheapest_hour(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"jobs": {"imp": {"server": "big", "steps": [{"wait": 1}],
                                                 "cheapest": {"window": "00:00-06:00", "hours": 1}}}})
    state = app.config["STATE"]
    started = []
    state.jobs.start = lambda key, source, wait=False: started.append(source) or (True, "")
    m = midnight(1)
    slots = [(m + h * 3600, m + (h + 1) * 3600, p) for h, p in enumerate([0.3, 0.2, 0.05, 0.3, 0.3, 0.3])]
    state.jobs.forecast = lambda: slots
    state.jobs.maybe_scheduled(m, m + 3600)            # 01:00 – not the cheapest
    assert started == []
    info = state.jobs.info()["imp"]
    assert info["next_run"] == m + 2 * 3600 and info["cheapest"]["price"] == 0.05
    state.jobs.maybe_scheduled(m + 2 * 3600, m + 2 * 3600 + 30)
    state.jobs.maybe_scheduled(m + 2 * 3600 + 30, m + 2 * 3600 + 60)
    assert started == ["cheapest hour"]
    assert state.jobs.info()["imp"]["next_run"] >= m + 86400       # the next window


def test_job_without_prices_starts_at_window_begin(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"jobs": {"imp": {"server": "big", "steps": ["wake"], "cheapest": "01:00-05:00"}}})
    state = app.config["STATE"]
    started = []
    state.jobs.start = lambda key, source, wait=False: started.append(source) or (True, "")
    m = midnight(1)
    state.jobs.maybe_scheduled(m + 3600, m + 3600 + 10)
    assert started == ["window start"]


# -- quarantine ------------------------------------------------------------------------- #
class FakeSvc:
    server, key, name = "big", "jf", "Jellyfin"


def false_wake(state, client="10.0.0.5", ua="Infuse/7"):
    eid = state.events.start_wake(FakeSvc(), path="/System/Info/Public", user_agent=ua, client=client)
    now = time.time()
    state.ledger.begin("big", eid, source="request", path="/System/Info/Public", now=now - 100)
    state.ledger.tick("big", True, False, now - 50)
    state.ledger.tick("big", False, False, now)       # nothing happened -> false wake
    return eid


def test_quarantine_blocks_and_releases(tmp_path, slept, monkeypatch):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    raw["servers"]["big"]["services"]["jf"]["hosts"] = ["jellyfin.example.com"]
    reconfigure(app, tmp_path, {"forward_auth": {"quarantine": {"after": 3, "hours": 12}}},
                services=raw["servers"]["big"]["services"])
    state = app.config["STATE"]
    sent = []
    monkeypatch.setattr(state.notifier, "notify", lambda ev, **kw: sent.append((ev, kw)))
    for _ in range(3):
        false_wake(state)
    n, until = state.quarantine_status("10.0.0.5", "Infuse/7")
    assert n == 3 and until > time.time() + 11 * 3600
    assert [e for e, _ in sent].count("quarantine") == 1
    assert state.quarantine_status("10.0.0.6", "Infuse/7") == (0, None)

    c = app.test_client()
    r = c.get("/forward-auth", headers={"X-Forwarded-Host": "jellyfin.example.com", "User-Agent": "Infuse/7",
                                        "X-Forwarded-For": "10.0.0.5"})
    assert r.json.get("wake_ignored") is True
    assert state.events.recent(kind="suppressed")[0]["reason"].startswith("quarantine")

    login(c)
    q = c.get("/api/quarantine").json
    assert q["clients"][0]["client"] == "10.0.0.5" and q["config"]["after"] == 3
    assert c.get("/api/overview").json["quarantine"][0]["count"] == 3
    assert c.post("/api/quarantine/release", json={"client": "10.0.0.5", "user_agent": "Infuse/7"},
                  headers=H).status_code == 200
    assert state.quarantine_status("10.0.0.5", "Infuse/7")[1] is None


def test_quarantine_off_by_default(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    state = app.config["STATE"]
    for _ in range(5):
        false_wake(state)
    assert state.cfg.quarantine is None and state.quarantine_status("10.0.0.5", "Infuse/7") == (0, None)


def test_cost_per_client():
    store = EventStore(":memory:")
    for client, wh in (("10.0.0.5", 40), ("10.0.0.5", 20), ("10.0.0.9", 5)):
        eid = store.start_wake(FakeSvc(), client=client, user_agent="Infuse/7", source="request")
        store.update_session(eid, wh=wh, cost=wh / 1000 * 0.3, requests=1, awake_s=600, verdict="false")
    rows = store.ledger_clients(30)
    assert rows[0]["client"] == "10.0.0.5" and rows[0]["wakes"] == 2 and rows[0]["wh"] == 60
    assert rows[0]["false"] == 2 and rows[0]["app"] == "Infuse" and rows[1]["client"] == "10.0.0.9"


# -- ntfy buttons ------------------------------------------------------------------------ #
def test_ntfy_actions(monkeypatch):
    cfg = notify.parse_notifications({"targets": [{"type": "ntfy", "url": "https://ntfy.sh/x"}],
                                      "actions": {"url": "https://wake.example.com/", "token": "abc"},
                                      "language": "de"})
    head = notify.ntfy_actions(cfg, "ready", {"server_key": "big", "can_sleep": True})
    assert head.count("http, ") == 2 and "https://wake.example.com/v1/server/big/keep-awake" in head
    assert "body='{\"hours\": 2}'" in head and "Authorization=Bearer abc" in head and "Jetzt schlafen" in head
    assert notify.ntfy_actions(cfg, "job_started", {"job_key": "imp", "server_key": "big"}).endswith(
        "/v1/job/imp/cancel, method=POST, headers.Authorization=Bearer abc, clear=true")
    assert notify.ntfy_actions(cfg, "timeout", {"server_key": "big"}) == ""
    posted = []
    monkeypatch.setattr(notify, "_post", lambda url, body, headers: posted.append((url, headers)))
    notify.Notifier._send_all(cfg, "wake", "t", "m", {"server_key": "big", "can_sleep": False})
    assert "keep-awake" in posted[0][1]["Actions"] and "sleep, method" not in posted[0][1]["Actions"]
    with pytest.raises(notify.NotifyError):
        notify.parse_notifications({"actions": {"url": "https://x"}})


# -- SMART --------------------------------------------------------------------------------- #
def disk_json(dev, passed=True, pending=0, temp=35, nvme=None):
    doc = {"device": {"name": dev}, "model_name": "WDC WD80", "smart_status": {"passed": passed},
           "temperature": {"current": temp},
           "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 0}}, {"id": 197, "raw": {"value": pending}}]}}
    if nvme:
        doc.pop("ata_smart_attributes")
        doc["nvme_smart_health_information_log"] = nvme
    return json.dumps(doc)


def test_smart_evaluate():
    out = "\n@@wod@@\n".join([disk_json("/dev/sda"), disk_json("/dev/sdb", pending=8, temp=63),
                              disk_json("/dev/nvme0", nvme={"percentage_used": 95, "critical_warning": 0,
                                                            "media_errors": 0})]) + "\n@@wod@@\n"
    disks = smart.parse_output(out)
    assert [d["device"] for d in disks] == ["/dev/sda", "/dev/sdb", "/dev/nvme0"]
    assert disks[0]["warnings"] == []
    assert disks[1]["warnings"] == ["8 pending sectors", "63 °C"]
    assert disks[2]["warnings"] == ["95 % worn"]
    again = smart.parse_output(disk_json("/dev/sdb", pending=12), previous=disks)
    assert again[0]["warnings"] == ["pending sectors 8 → 12"]
    failed = smart.parse_output(disk_json("/dev/sda", passed=False))
    assert failed[0]["warnings"] == ["SMART status FAILED"]
    assert "smartctl --scan" in smart.remote_command(smart.SmartConfig())
    assert "for d in /dev/sda; do sudo -n smartctl" in smart.remote_command(smart.SmartConfig(("/dev/sda",), sudo=True))


def test_smart_config_needs_ssh():
    with pytest.raises(smart.SmartError):
        smart.parse_smart(True, "servers.big.smart", None)
    with pytest.raises(smart.SmartError):
        smart.parse_smart({"devices": ["/dev/sda; rm -rf /"]}, "x.smart", power.SleepConfig("ssh"))
    assert smart.parse_smart(True, "x.smart", power.SleepConfig("ssh")).min_hours == 12


def test_disk_check_after_wake_and_api(tmp_path, slept, monkeypatch):
    app = make_app(tmp_path, sleep=SSH_SLEEP, smart={"min_hours": 12})
    state = app.config["STATE"]
    sent = []
    monkeypatch.setattr(state.notifier, "notify", lambda ev, **kw: sent.append((ev, kw)))

    class Res:
        returncode = 0
        stdout = disk_json("/dev/sda", pending=4) + "\n@@wod@@\n"
        stderr = ""
    calls = []
    monkeypatch.setattr(smart.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or Res())
    res = state.maybe_check_disks("big", wait=True)
    assert res["ok"] is False and res["warnings"] == ["/dev/sda: 4 pending sectors"]
    assert calls[0][calls[0].index("-p") + 1] == "2220"
    assert sent[0][0] == "disk_warning"
    assert state.maybe_check_disks("big", wait=True) is None             # min_hours not over yet
    c = app.test_client()
    login(c)
    big = next(s for s in c.get("/api/overview").json["servers"] if s["key"] == "big")
    assert big["disks"]["disks"] == 1 and big["disks"]["warnings"]
    r = c.post("/api/server/big/disks", headers=H)
    assert r.status_code == 200 and len(sent) == 1                       # same warning: no new message
    metrics = app.test_client().get("/metrics").data.decode()
    assert 'wake_on_demand_disk_healthy{server="big",device="/dev/sda"} 0' in metrics
    assert c.post("/api/server/nas/disks", headers=H).status_code == 400


# -- config backup to Git --------------------------------------------------------------- #
def test_gitbackup_github(monkeypatch):
    cfg = gitbackup.parse_backup({"repo": "https://github.com/me/wake-config", "token": "x"})
    assert cfg.contents_url() == "https://api.github.com/repos/me/wake-config/contents/config.yaml"
    calls = []
    store = {}

    def fake(c, method, url, body=None):
        calls.append((method, url, body))
        if method == "GET":
            return (200, store) if store else (404, {"message": "Not Found"})
        store.update(sha="s1", content=body["content"])
        return 201, {"commit": {"sha": "abcdef1234567890"}}
    monkeypatch.setattr(gitbackup, "_call", fake)
    assert gitbackup.push(cfg, "a: 1\n", "m") == "abcdef123456"
    assert calls[1][0] == "PUT" and "sha" not in calls[1][2]
    assert gitbackup.push(cfg, "a: 1\n", "m") == "unchanged"
    gitbackup.push(cfg, "a: 2\n", "m")
    assert calls[-1][2]["sha"] == "s1" and base64.b64decode(calls[-1][2]["content"]) == b"a: 2\n"


def test_gitbackup_gitea_creates_with_post(monkeypatch):
    cfg = gitbackup.parse_backup({"repo": "https://git.home/me/cfg.git", "token": "x", "path": "wake/config.yaml"})
    assert cfg.contents_url() == "https://git.home/api/v1/repos/me/cfg/contents/wake/config.yaml"
    calls = []
    monkeypatch.setattr(gitbackup, "_call", lambda c, m, u, b=None: calls.append(m) or
                        ((404, None) if m == "GET" else (201, {"commit": {"sha": "1"}})))
    gitbackup.push(cfg, "x", "m")
    assert calls == ["GET", "POST"]
    with pytest.raises(gitbackup.BackupError):
        gitbackup.parse_backup({"repo": "https://github.com/only-owner", "token": "x"})


def test_backup_after_save_masks_secrets(tmp_path, slept, monkeypatch):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"config_backup": {"repo": "https://github.com/me/cfg", "token": "gh-secret"},
                                "homeassistant": {"url": "http://ha:8123", "token": "ha-secret"}})
    pushed = []
    monkeypatch.setattr(gitbackup, "push", lambda cfg, text, msg: pushed.append((text, msg)) or "abc")
    c = app.test_client()
    login(c)
    r = c.post("/api/config/backup", headers=H)
    assert r.status_code == 200 and r.json["result"] == "abc"
    assert "gh-secret" not in pushed[0][0] and "ha-secret" not in pushed[0][0] and "********" in pushed[0][0]
    cfg = c.get("/api/config").json
    assert cfg["backup"]["ok"] is True and cfg["config"]["config_backup"]["token"] == "********"


# -- family page ----------------------------------------------------------------------------- #
def test_family_page(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"family_page": {"enabled": True, "servers": ["big"], "title": "Kino"}})
    state = app.config["STATE"]
    woken = []
    state.wake_server = lambda key, **kw: woken.append((key, kw["source"])) or True
    c = app.test_client()
    page = c.get("/family", environ_base={"REMOTE_ADDR": "192.168.7.20"})
    assert page.status_code == 200 and b"Kino" in page.data
    st = c.get("/family/state", environ_base={"REMOTE_ADDR": "192.168.7.20"}).json
    assert [s["key"] for s in st["servers"]] == ["big"] and "ip" not in st["servers"][0]
    assert c.get("/family", environ_base={"REMOTE_ADDR": "8.8.8.8"}).status_code == 403
    assert c.post("/family/wake/big", environ_base={"REMOTE_ADDR": "192.168.7.20"}).status_code == 403   # no header
    r = c.post("/family/wake/big", environ_base={"REMOTE_ADDR": "192.168.7.20"},
               headers={"X-Requested-With": "wake-family"})
    assert r.status_code == 202 and woken == [("big", "family")]
    assert c.post("/family/wake/nas", environ_base={"REMOTE_ADDR": "192.168.7.20"},
                  headers={"X-Requested-With": "wake-family"}).status_code == 403
    assert state.events.recent(kind="audit")[0]["client"] == "family:192.168.7.20"


def test_family_page_awake_when_any_service_answers(tmp_path, slept, monkeypatch):
    app = make_app(tmp_path)
    reconfigure(app, tmp_path, {"family_page": {"enabled": True, "servers": ["big"]}}, services={
        "first": {"port": 1001, "hostnames": ["first.example.com"]},
        "second": {"port": 1002, "hostnames": ["second.example.com"]}})
    answering = set()
    monkeypatch.setattr(wake.Waker, "service_up", lambda self, svc, timeout=1.0: svc.key in answering)
    c = app.test_client()

    def shown():
        return c.get("/family/state", environ_base={"REMOTE_ADDR": "192.168.7.20"}).json["servers"][0]["state"]

    assert shown() == "down"
    answering.add("second")
    assert shown() == "up"
    answering.add("first")
    assert shown() == "up"


def test_family_page_off_and_proxy(tmp_path, slept):
    app = make_app(tmp_path)
    assert app.test_client().get("/family").status_code == 404
    reconfigure(app, tmp_path, {"family_page": {"enabled": True, "trusted_proxies": ["10.0.0.2"],
                                                "networks": ["192.168.7.0/24"]}})
    c = app.test_client()
    via = {"REMOTE_ADDR": "10.0.0.2"}
    assert c.get("/family", environ_base=via, headers={"X-Forwarded-For": "192.168.7.4"}).status_code == 200
    assert c.get("/family", environ_base=via, headers={"X-Forwarded-For": "1.2.3.4"}).status_code == 403
    assert c.get("/family", environ_base={"REMOTE_ADDR": "1.2.3.4"},
                 headers={"X-Forwarded-For": "192.168.7.4"}).status_code == 403


# -- settings round trip ------------------------------------------------------------------- #
def test_settings_round_trip_keeps_new_options(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {
        "forward_auth": {"quarantine": {"after": 4, "hours": 6}, "client_names": {"10.0.0.5": "Apple TV"}},
        "notifications": {"targets": [{"type": "ntfy", "url": "https://ntfy.sh/x"}],
                          "actions": {"url": "https://wake.example.com", "token": "act-secret"}},
        "family_page": {"enabled": True, "servers": ["big"], "allow_wake": False},
        "config_backup": {"repo": "https://github.com/me/cfg", "token": "gh-secret", "branch": "backup"}},
        smart={"devices": ["/dev/sda"], "sudo": True})
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    assert cfg["notifications"]["actions"]["token"] == "********"
    assert cfg["servers"]["big"]["smart"] == {"enabled": True, "devices": ["/dev/sda"], "sudo": True, "min_hours": 12}
    assert cfg["forward_auth"]["quarantine"] == {"after": 4, "days": 7, "hours": 6}
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    assert raw["notifications"]["actions"] == {"url": "https://wake.example.com", "token": "act-secret"}
    assert raw["config_backup"] == {"repo": "https://github.com/me/cfg", "token": "gh-secret", "branch": "backup"}
    assert raw["forward_auth"]["quarantine"] == {"after": 4, "hours": 6.0}
    assert raw["forward_auth"]["client_names"] == {"10.0.0.5": "Apple TV"}
    assert raw["family_page"] == {"enabled": True, "servers": ["big"], "allow_wake": False}
    assert raw["servers"]["big"]["smart"] == {"devices": ["/dev/sda"], "sudo": True}
    cfg["servers"]["big"]["smart"]["enabled"] = False
    cfg["forward_auth"]["quarantine"]["after"] = 0
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    raw = yaml.safe_load((tmp_path / "config.yaml").read_text())
    assert "smart" not in raw["servers"]["big"] and "quarantine" not in raw["forward_auth"]


# -- metrics ----------------------------------------------------------------------------------- #
def test_ledger_and_job_metrics(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"api_tokens": {"p": {"token": TOK, "scopes": ["metrics"]}},
                                "jobs": {"imp": {"server": "big", "steps": [{"wait": 1}]}}})
    state = app.config["STATE"]
    eid = state.events.start_wake(FakeSvc(), client="1.2.3.4", source="request")
    state.events.update_session(eid, wh=12.5, cost=0.004, requests=0, awake_s=100, verdict="false")
    state.events.record_job("big", "imp", "ok", "done")
    text = app.test_client().get("/metrics", headers={"X-Wake-Token": TOK}).data.decode()
    assert 'wake_on_demand_wake_energy_wh_total{server="big"} 12.5' in text
    assert 'wake_on_demand_false_wakes_total{server="big"} 1' in text
    assert 'wake_on_demand_job_runs_total{job="imp",result="ok"} 1' in text
    assert 'wake_on_demand_job_running{job="imp"} 0' in text


def test_dockerfile_and_static_pieces():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    html = (root / "static" / "index.html").read_text()
    for needle in ('id="qAfter"', 'id="clientNames"', 'id="actUrl"', 'id="famEnabled"', 'id="bkRepo"',
                   'data-f="smart.enabled"', 'id="ledgerClients"', 'data-n="on_disk_warning"'):
        assert needle in html, needle
    assert wake.Config.__dataclass_fields__["family_page"]
