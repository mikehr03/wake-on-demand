"""1.5: two instances, API tokens, integration API, webhook, backup, update hint, suggested
wakes, Sonarr/Radarr, waiting page, notes, rights per server and passkeys."""

import io
import json
import threading
import time
import zipfile

import pytest
import yaml
from werkzeug.serving import make_server

import app as wake
import busy
import dashboard
import tokens
import updates
from test_app import free_port
from test_dashboard import H, login
from test_pr3 import SSH_SLEEP, base_raw, make_app, slept  # noqa: F401 - fixture

TOK = "t" * 20


def reconfigure(app, tmp_path, extra=None, **server):
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["servers"]["big"].update(server)
    raw.update(extra or {})
    path.write_text(yaml.safe_dump(raw))
    app.config["STATE"].apply(wake.load_config(path))
    return raw


# -- config ------------------------------------------------------------------------ #
def test_new_options_parse():
    raw = base_raw()
    raw.update({
        "api_tokens": {"ha": {"token": TOK, "scopes": "status, control"}, "all": "a" * 20},
        "primary": {"url": "http://10.0.0.1:8080/", "token": "x", "name": "dmz"},
        "update_check": True,
        "forward_auth": {"waiting_page_title": "Moment…", "waiting_page_logo": "https://x/logo.png"},
        "dashboard": {"group_servers": {"Familie": "big"}},
    })
    cfg = wake.parse_config(raw)
    assert cfg.api_tokens[0] == tokens.ApiToken("ha", TOK, frozenset({"status", "control"}))
    assert cfg.api_tokens[1].scopes == frozenset(tokens.SCOPES)
    assert cfg.primary.url == "http://10.0.0.1:8080" and cfg.primary.name == "dmz"
    assert cfg.update_check and cfg.waiting_title == "Moment…"
    assert cfg.group_servers == {"familie": ("big",)}
    assert wake.parse_config(base_raw()).primary is None


@pytest.mark.parametrize("top,msg", [
    ({"api_tokens": {"x": {"token": "short", "scopes": ["status"]}}}, "at least 16"),
    ({"api_tokens": {"x": {"token": TOK, "scopes": ["root"]}}}, "scopes must be"),
    ({"api_tokens": {"x": TOK, "y": TOK}}, "used twice"),
    ({"primary": {"url": "10.0.0.1"}}, "http://"),
    ({"primary": {"url": "http://10.0.0.1"}}, "primary.token"),
    ({"dashboard": {"group_servers": {"f": ["nope"]}}}, "unknown server"),
    ({"forward_auth": {"waiting_page_logo": "javascript:alert(1)"}}, "waiting_page_logo"),
])
def test_option_errors(top, msg):
    with pytest.raises(wake.ConfigError, match=msg):
        wake.parse_config({**base_raw(), **top})


def test_dashboard_round_trip_keeps_new_options():
    raw = {**base_raw(busy_checks=[{"type": "sonarr", "url": "http://s:8989", "api_key": "k"}]),
           "primary": {"url": "http://p:8080", "token": "secret"}, "update_check": True,
           "dashboard": {"group_servers": {"family": ["big"]}},
           "forward_auth": {"waiting_page_text": "Big startet"}}
    edit = dashboard.config_for_editing(raw)
    assert edit["primary"]["token"] == dashboard.MASK
    restored = dashboard._restore_secrets(edit, raw)
    out = dashboard._clean_for_file(restored)
    assert out["primary"] == {"url": "http://p:8080", "token": "secret"}
    assert out["update_check"] is True and out["dashboard"] == {"group_servers": {"family": ["big"]}}
    assert out["forward_auth"]["waiting_page_text"] == "Big startet"
    assert out["servers"]["big"]["busy_checks"] == [{"type": "sonarr", "url": "http://s:8989", "api_key": "k"}]
    wake.parse_config(out)


# -- tokens ------------------------------------------------------------------------- #
def test_token_scopes(tmp_path):
    app = make_app(tmp_path)
    reconfigure(app, tmp_path, {"api_tokens": {"prom": {"token": TOK, "scopes": ["metrics"]}}})
    c = app.test_client()
    assert c.get("/metrics").status_code == 401                     # a token is configured now
    assert c.get("/metrics", headers={"Authorization": f"Bearer {TOK}"}).status_code == 200
    assert c.get("/status", headers={"X-Wake-Token": TOK}).status_code == 401   # wrong scope
    assert c.get(f"/metrics?token={TOK}").status_code == 200
    assert app.config["EVENTS"].kv_get("token_used:prom")


def test_without_tokens_old_endpoints_stay_open_new_ones_not(tmp_path):
    c = make_app(tmp_path).test_client()
    assert c.get("/status").status_code == 200
    assert c.get("/v1/state").status_code == 200                    # read-only, like /status
    assert c.post("/v1/server/big/wake").status_code == 401
    assert c.post("/hook/wake/big").status_code == 401
    assert c.post("/peer/wake", json={}).status_code == 401


def test_basic_auth_password_is_a_token():
    import base64
    hdr = {"Authorization": "Basic " + base64.b64encode(f"sonarr:{TOK}".encode()).decode()}
    assert tokens.supplied_token(hdr, {}) == TOK


def test_manage_tokens_in_dashboard(tmp_path):
    app = make_app(tmp_path)
    c = app.test_client()
    login(c)
    r = c.post("/api/tokens", json={"name": "grafana", "scopes": ["metrics"]}, headers=H)
    assert r.status_code == 200
    value = r.get_json()["token"]
    assert c.get("/metrics", headers={"X-Wake-Token": value}).status_code == 200
    listed = c.get("/api/tokens").get_json()["tokens"]
    assert listed[0]["name"] == "grafana" and "token" not in listed[0]
    # a normal settings save keeps the tokens
    cfg = c.get("/api/config").get_json()["config"]
    assert "api_tokens" not in cfg
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    assert c.get("/metrics", headers={"X-Wake-Token": value}).status_code == 200
    assert c.delete("/api/tokens/grafana", headers=H).status_code == 200
    assert c.get("/metrics", headers={"X-Wake-Token": value}).status_code == 200   # no token left = open
    assert "api_tokens" not in yaml.safe_load((tmp_path / "config.yaml").read_text())


# -- integration API and webhook -------------------------------------------------------- #
def test_v1_state_and_actions(tmp_path, slept):
    app = make_app(tmp_path, sleep=SSH_SLEEP)
    reconfigure(app, tmp_path, {"api_tokens": {"ha": {"token": TOK, "scopes": ["status", "control"]}}})
    c = app.test_client()
    h = {"X-Wake-Token": TOK}
    st = c.get("/v1/state", headers=h).get_json()
    assert set(st["servers"]) == {"big", "nas"} and st["servers"]["big"]["can_sleep"] is True
    assert st["servers"]["big"]["switches"]["auto_sleep"] is True
    assert c.post("/v1/server/big/switch", json={"flag": "auto_sleep", "enabled": False}, headers=h).status_code == 200
    assert c.get("/v1/state", headers=h).get_json()["servers"]["big"]["switches"]["auto_sleep"] is False
    assert c.post("/v1/server/big/keep-awake", json={"hours": 0}, headers=h).status_code == 200
    assert c.post("/v1/server/big/sleep", headers=h).status_code == 200
    assert slept == ["127.0.0.1"]
    assert c.post("/v1/server/nope/wake", headers=h).status_code == 404
    audit = app.config["EVENTS"].recent(kind="audit")
    assert audit[0]["client"] == "token:ha"


def test_webhook_wakes(tmp_path):
    app = make_app(tmp_path)
    reconfigure(app, tmp_path, {"api_tokens": {"sonarr": {"token": TOK, "scopes": ["hook"]}}})
    woke = []
    app.config["STATE"].wake_server = lambda key, **kw: woke.append((key, kw["source"])) or True
    c = app.test_client()
    assert c.post(f"/hook/wake/big?token={TOK}", json={"eventType": "Test"}).get_json()["status"] == "test ok"
    assert c.post(f"/hook/wake/big?token={TOK}&events=download", json={"eventType": "Grab"}).get_json()["status"] \
        == "ignored"
    r = c.post(f"/hook/wake/big?token={TOK}&events=download", json={"eventType": "Download",
                                                                    "series": {"title": "Severance"}})
    assert r.status_code == 202 and woke == [("big", "hook")]
    assert "Severance" in app.config["EVENTS"].recent(kind="audit")[0]["reason"]


# -- two instances --------------------------------------------------------------------- #
@pytest.fixture
def primary(tmp_path):
    pdir = tmp_path / "primary"
    pdir.mkdir()
    app = make_app(pdir)
    reconfigure(app, pdir, {"api_tokens": {"dmz": {"token": TOK, "scopes": ["peer"]}}})
    sent = []
    for w in app.config["STATE"].wakers.values():
        w.send_magic_packets = lambda w=w: sent.append(w.server.key)
    port = free_port()
    srv = make_server("127.0.0.1", port, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield app, f"http://127.0.0.1:{port}", sent
    srv.shutdown()


def test_follower_lets_the_primary_wake(tmp_path, primary):
    papp, url, sent = primary
    fdir = tmp_path / "follower"
    fdir.mkdir()
    fapp = make_app(fdir, timeout=0.3, check_interval=0.05)
    reconfigure(fapp, fdir, {"primary": {"url": url, "token": TOK, "name": "dmz"}})
    f_sent = []
    for w in fapp.config["STATE"].wakers.values():
        w.send_magic_packets = lambda: f_sent.append(1)
    jf = fapp.config["STATE"].cfg.services["jf"]
    fapp.config["STATE"].cfg.host_service_map["jf.test"] = "jf"
    r = fapp.test_client().get("/forward-auth", headers={"X-Forwarded-Host": "jf.test", "X-Forwarded-For": "1.2.3.4"})
    assert r.status_code == 503                      # never came up, but:
    assert f_sent == [] and wait_until(lambda: sent == ["big"])
    wakes = papp.config["EVENTS"].recent(kind="wake")
    assert wakes and wakes[0]["host"] == "jf.test" and wakes[0]["client"] == "1.2.3.4"
    assert fapp.config["EVENTS"].recent(kind="wake") == []      # counted once, on the primary
    assert papp.config["EVENTS"].kv_keys("peer_seen:") == ["peer_seen:dmz"]
    assert jf.server == "big"


def test_follower_wakes_itself_when_primary_is_down(tmp_path):
    app = make_app(tmp_path, timeout=0.2, check_interval=0.05)
    reconfigure(app, tmp_path, {"primary": {"url": f"http://127.0.0.1:{free_port()}", "token": TOK}})
    sent = []
    for w in app.config["STATE"].wakers.values():
        w.send_magic_packets = lambda: sent.append(1)
    app.config["STATE"].cfg.host_service_map["jf.test"] = "jf"
    app.test_client().get("/forward-auth", headers={"X-Forwarded-Host": "jf.test"})
    assert sent == [1]
    assert app.config["STATE"].peer.info(app.config["STATE"].cfg.primary)["error"]


def test_follower_reports_activity_and_skips_automation(tmp_path, primary, slept):
    papp, url, _ = primary
    pstate = papp.config["STATE"]
    pstate.activity.pop("big", None)
    fdir = tmp_path / "f2"
    fdir.mkdir()
    fapp = make_app(fdir, sleep=SSH_SLEEP, auto_sleep={"idle_minutes": 1})
    reconfigure(fapp, fdir, {"primary": {"url": url, "token": TOK}})
    fstate = fapp.config["STATE"]
    fstate.peer.activity(fstate.cfg.primary, "big")
    assert wait_until(lambda: "big" in pstate.activity)
    auto = fapp.config["AUTOMATION"]
    now = time.time()
    auto.tick(now, up={"big": True, "nas": False})
    fstate.activity["big"] = fstate.started = now - 3600
    auto.awake_since["big"] = now - 3600
    auto.tick(now + 1, up={"big": True, "nas": False})
    time.sleep(0.2)
    assert slept == []                               # the primary decides about sleeping


def wait_until(fn, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


# -- backup ------------------------------------------------------------------------- #
def test_backup_and_restore(tmp_path):
    app = make_app(tmp_path)
    ev = app.config["EVENTS"]
    ev.record_warning("big", "before backup")
    c = app.test_client()
    login(c)
    r = c.get("/api/backup")
    assert r.status_code == 200 and r.mimetype == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert {"config.yaml", "history.sqlite", "backup.json"} <= set(z.namelist())
    original = (tmp_path / "config.yaml").read_text()
    ev.clear()
    (tmp_path / "config.yaml").write_text(original.replace("big", "big2"))
    r = c.post("/api/restore", data={"file": (io.BytesIO(r.data), "b.zip")}, headers=H,
               content_type="multipart/form-data")
    assert r.status_code == 200 and set(r.get_json()["restored"]) == {"config", "history"}
    assert (tmp_path / "config.yaml").read_text() == original
    assert any(e["reason"] == "before backup" for e in ev.recent(kind="warning"))
    bad = c.post("/api/restore", data={"file": (io.BytesIO(b"nope"), "x.zip")}, headers=H,
                 content_type="multipart/form-data")
    assert bad.status_code == 400


# -- update hint ---------------------------------------------------------------------- #
def test_update_hint(tmp_path, monkeypatch):
    monkeypatch.setenv("WAKE_VERSION", "1.4.0")
    monkeypatch.setattr(updates, "fetch", lambda: {"tag": "v1.5.0", "url": "https://github.com/x", "name": "",
                                                   "published": ""})
    app = make_app(tmp_path)
    ev = app.config["EVENTS"]
    updates.maybe_check(ev, wait=True)
    info = updates.info(ev, True)
    assert info["available"] and info["latest"] == "v1.5.0"
    assert updates.info(ev, False) is None
    assert not updates.is_newer("v1.4.0", "1.4.0") and updates.is_newer("1.10.0", "v1.9.3")


# -- suggested wakes ------------------------------------------------------------------- #
def _request_wake(ev, svc, ts):
    eid = ev.start_wake(svc, host="jf.test")
    ev._db.execute("UPDATE events SET ts = ? WHERE id = ?", (ts, eid))


def test_suggestions_from_pattern(tmp_path):
    app = make_app(tmp_path)
    ev, svc = app.config["EVENTS"], app.config["STATE"].cfg.services["jf"]
    now = time.time()
    lt = time.localtime(now)
    base = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 19, 3, 0, 0, 0, -1)) - 86400
    for week in range(3):
        _request_wake(ev, svc, base - week * 7 * 86400)
        _request_wake(ev, svc, base - week * 7 * 86400 + 600)   # second wake that hour: ignored
    c = app.test_client()
    login(c)
    sug = c.get("/api/suggestions").get_json()["suggestions"]
    assert len(sug) == 1 and sug[0]["server"] == "big" and sug[0]["point"].endswith("18:50")
    assert c.post("/api/suggestions/apply", json=sug[0], headers=H).status_code == 200
    assert str(app.config["STATE"].cfg.servers["big"].wake_schedule[0]) == sug[0]["point"]
    assert c.get("/api/suggestions").get_json()["suggestions"] == []


# -- Sonarr / Radarr ---------------------------------------------------------------- #
def test_arr_busy_check(monkeypatch):
    check = busy.parse_busy([{"type": "radarr", "url": "http://r:7878/", "api_key": "k"}], "x")[0]
    payload = {"records": [{"title": "Dune", "trackedDownloadState": "downloading"},
                           {"title": "Old", "trackedDownloadState": "imported"}]}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    seen = []
    monkeypatch.setattr(busy.urllib.request, "urlopen",
                        lambda req, timeout: seen.append(req.full_url) or Resp(json.dumps(payload).encode()))
    assert busy.run_check(check, None, None) == "Radarr: Dune (downloading)"
    assert seen[0].startswith("http://r:7878/api/v3/queue")
    payload["records"] = []
    assert busy.run_check(check, None, None) is None


# -- waiting page -------------------------------------------------------------------- #
def test_waiting_page_own_texts(tmp_path):
    from waiting_page import render_waiting_page
    cfg = wake.parse_config({**base_raw(), "forward_auth": {
        "waiting_page_title": "{server} fährt hoch", "waiting_page_text": "<b>Gleich</b>",
        "waiting_page_logo": "https://example.com/l.png"}})
    page = render_waiting_page({"Accept-Language": "de"}, cfg.services["jf"], cfg.servers["big"],
                               typical=40, cfg=cfg)
    assert "big fährt hoch" in page and "&lt;b&gt;Gleich" in page and 'src="https://example.com/l.png"' in page
    assert "Noch etwa" in page


# -- notes ------------------------------------------------------------------------------ #
def test_notes(tmp_path):
    app = make_app(tmp_path)
    c = app.test_client()
    login(c)
    day = time.strftime("%Y-%m-%d")
    assert c.post("/api/notes", json={"day": day, "text": "neue Platte", "server": "big"}, headers=H).status_code == 200
    assert c.post("/api/notes", json={"day": "gestern", "text": "x"}, headers=H).status_code == 400
    assert c.get("/api/charts?days=7").get_json()["notes"][0]["text"] == "neue Platte"
    tl = c.get(f"/api/timeline?day={day}").get_json()
    assert tl["notes"][0]["server"] == "big"
    nid = tl["notes"][0]["id"]
    assert c.delete(f"/api/notes/{nid}", headers=H).status_code == 200
    assert c.get("/api/notes").get_json()["notes"] == []


# -- rights per server ---------------------------------------------------------------- #
def test_group_may_only_use_its_servers(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_HEADER", "Remote-User")
    monkeypatch.setenv("DASHBOARD_GROUPS_HEADER", "Remote-Groups")
    monkeypatch.setenv("DASHBOARD_TRUSTED_PROXIES", "127.0.0.1")
    monkeypatch.setenv("DASHBOARD_ADMIN_GROUPS", "admins")
    app = make_app(tmp_path)
    reconfigure(app, tmp_path, {"dashboard": {"group_servers": {"family": ["big"]}}})
    app.config["STATE"].wake_service = lambda *a, **k: None
    c = app.test_client()
    fam = {"Remote-User": "kid", "Remote-Groups": "family", **H}
    servers = c.get("/api/overview", headers=fam).get_json()["servers"]
    assert [s["key"] for s in servers] == ["big"]
    assert c.post("/api/wake/smb", headers=fam).status_code == 403
    assert c.post("/api/wake/jf", headers=fam).status_code == 202
    assert c.post("/api/server/nas/keep-awake", json={"hours": 1}, headers=fam).status_code == 403
    other = {"Remote-User": "guest", "Remote-Groups": "guests", **H}
    assert len(c.get("/api/overview", headers=other).get_json()["servers"]) == 2   # no mapping: all
    admin = {"Remote-User": "mike", "Remote-Groups": "admins,family", **H}
    assert len(c.get("/api/overview", headers=admin).get_json()["servers"]) == 2


# -- passkeys --------------------------------------------------------------------------- #
def test_passkey_endpoints_need_password_login(tmp_path):
    app = make_app(tmp_path)
    c = app.test_client()
    assert c.post("/api/passkey/options", headers=H).status_code == 404      # none registered
    assert c.get("/api/session").get_json()["passkeys"] is False
    login(c)
    r = c.post("/api/passkeys/register/options", headers=H)
    assert r.status_code == 200
    opts = r.get_json()
    assert opts["rp"]["id"] == "localhost" and opts["challenge"]
    assert c.post("/api/passkeys/register", json={"credential": {"id": "x"}}, headers=H).status_code == 400


def test_dockerfile_copies_every_module():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    docker = (root / "Dockerfile").read_text()
    for py in root.glob("*.py"):
        assert py.name in docker, f"{py.name} is missing in the Dockerfile COPY"
