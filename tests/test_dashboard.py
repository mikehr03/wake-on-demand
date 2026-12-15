import threading
import time
from pathlib import Path

import pytest
import yaml

import app as wake
from test_app import Listener, free_port

LEGACY = """
server:
  name: Media Server
  mac: AA:BB:CC:DD:EE:FF
  ip: 127.0.0.1
  broadcast: 127.255.255.255
  timeout: 0.3
  check_interval: 0.05
  wake_packets: 1
services:
  jellyfin: {name: Jellyfin, port: PORT}
host_service_map:
  jellyfin.example.com: jellyfin
forward_auth:
  ignore_wake_paths: [/users/me]
api_token: keep-me
"""

H = {"X-Requested-With": "wake-dashboard"}


@pytest.fixture
def setup(tmp_path: Path):
    port = free_port()
    path = tmp_path / "config.yaml"
    path.write_text(LEGACY.replace("PORT", str(port)))
    app = wake.create_app(wake.load_config(path), config_path=path, data_dir=tmp_path,
                          dashboard_password="pw")
    for w in app.config["STATE"].wakers.values():
        w.send_magic_packets = lambda: None
    return app, path, port


def login(client):
    r = client.post("/api/login", json={"password": "pw"}, headers=H)
    assert r.status_code == 200


# -- config format ------------------------------------------------------- #
def test_legacy_config_becomes_one_server(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(LEGACY.replace("PORT", "8096"))
    cfg = wake.load_config(p)
    assert list(cfg.servers) == ["media-server"]
    assert cfg.services["jellyfin"].server == "media-server"
    assert cfg.host_service_map == {"jellyfin.example.com": "jellyfin"}


def test_multi_server_config():
    cfg = wake.parse_config({
        "servers": {
            "nas": {"mac": "aa:bb:cc:dd:ee:01", "ip": "10.0.0.2",
                    "services": {"jellyfin": {"port": 8096, "hosts": ["JF.example.com"]}}},
            "gpu": {"mac": "aa:bb:cc:dd:ee:02", "ip": "10.0.0.3", "timeout": 60,
                    "services": {"ollama": {"port": 11434, "hosts": ["ai.example.com"]}}},
        }
    })
    assert cfg.services["ollama"].server == "gpu"
    assert cfg.servers["gpu"].timeout == 60 and cfg.servers["nas"].timeout == 120
    assert cfg.host_service_map == {"jf.example.com": "jellyfin", "ai.example.com": "ollama"}


@pytest.mark.parametrize("raw, msg", [
    ({"servers": {"a": {"mac": "aa:bb:cc:dd:ee:01", "ip": "1.1.1.1", "services": {"x": {"port": 1}}},
                  "b": {"mac": "aa:bb:cc:dd:ee:02", "ip": "1.1.1.2", "services": {"x": {"port": 2}}}}},
     "used twice"),
    ({"servers": {"a": {"mac": "aa:bb:cc:dd:ee:01", "ip": "1.1.1.1", "services": {
        "x": {"port": 1, "hosts": ["h"]}, "y": {"port": 2, "hosts": ["h"]}}}}}, "two services"),
    ({"servers": {"a": {"mac": "nope", "ip": "1.1.1.1", "services": {"x": {"port": 1}}}}}, "MAC"),
    ({"server": {"mac": "aa:bb:cc:dd:ee:01", "ip": "1"}, "servers": {}}, "not both"),
])
def test_config_errors(raw, msg):
    with pytest.raises(wake.ConfigError, match=msg):
        wake.parse_config(raw)


def test_wake_targets_the_right_server():
    app = wake.create_app(wake.parse_config({
        "servers": {
            "a": {"mac": "aa:bb:cc:dd:ee:01", "ip": "127.0.0.1", "timeout": 0.2, "check_interval": 0.05,
                  "services": {"one": {"port": free_port(), "hosts": ["one.test"]}}},
            "b": {"mac": "aa:bb:cc:dd:ee:02", "ip": "127.0.0.1", "timeout": 0.2, "check_interval": 0.05,
                  "services": {"two": {"port": free_port(), "hosts": ["two.test"]}}},
        }
    }))
    sent = []
    for key, w in app.config["STATE"].wakers.items():
        w.send_magic_packets = lambda key=key: sent.append(key)
    app.test_client().get("/forward-auth", headers={"X-Forwarded-Host": "two.test"})
    assert sent == ["b"]


# -- dashboard auth ------------------------------------------------------ #
def test_dashboard_disabled_without_password():
    client = wake.create_app(wake.parse_config({"servers": {"a": {
        "mac": "aa:bb:cc:dd:ee:01", "ip": "127.0.0.1", "services": {"x": {"port": 1}}}}})).test_client()
    assert client.get("/").status_code == 200  # static page explains it
    assert client.get("/api/overview").status_code == 503


def test_login_required_and_csrf(setup):
    app, _, _ = setup
    c = app.test_client()
    assert c.get("/api/overview").status_code == 401
    assert c.post("/api/login", json={"password": "pw"}).status_code == 403  # no CSRF header
    assert c.post("/api/login", json={"password": "wrong"}, headers=H).status_code == 401
    login(c)
    assert c.get("/api/overview").status_code == 200
    assert c.put("/api/config", json={}).status_code == 403


def test_login_rate_limit(setup, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    c = setup[0].test_client()
    for _ in range(5):
        c.post("/api/login", json={"password": "x"}, headers=H)
    assert c.post("/api/login", json={"password": "pw"}, headers=H).status_code == 429


# -- history ------------------------------------------------------------- #
def test_wake_and_suppressed_are_recorded(setup):
    app, _, port = setup
    c = app.test_client()
    for _ in range(3):
        c.get("/forward-auth", headers={"X-Forwarded-Host": "jellyfin.example.com", "X-Forwarded-Uri": "/Users/Me"})
    holder = {}
    threading.Timer(0.1, lambda: holder.setdefault("l", Listener(port))).start()
    assert c.get("/forward-auth", headers={"X-Forwarded-Host": "jellyfin.example.com",
                                           "X-Forwarded-Uri": "/web/index.html",
                                           "User-Agent": "Firefox"}).status_code == 200
    holder["l"].close()

    login(c)
    events = c.get("/api/events").json["events"]
    wake_ev = [e for e in events if e["kind"] == "wake"][0]
    assert wake_ev["status"] == "ok" and wake_ev["path"] == "/web/index.html" and wake_ev["user_agent"] == "Firefox"
    sup = [e for e in events if e["kind"] == "suppressed"]
    assert len(sup) == 1 and sup[0]["count"] == 3  # merged into one row

    ov = c.get("/api/overview").json
    assert ov["history_persistent"] is True
    assert ov["stats"]["servers"]["media-server"]["wakes_24h"] == 1
    assert ov["stats"]["top_triggers_7d"][0]["path"] == "/web/index.html"


def test_logs_endpoint(setup):
    app, _, _ = setup
    c = app.test_client()
    login(c)
    lines = c.get("/api/logs").json["lines"]
    assert any("Dashboard login" in ln["msg"] for ln in lines)
    last = lines[-1]["seq"]
    assert c.get(f"/api/logs?after={last}").json["lines"] == []


# -- config editing ------------------------------------------------------ #
def test_config_roundtrip_and_hot_reload(setup):
    app, path, port = setup
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    assert "api_token" not in cfg
    svc = cfg["servers"]["media-server"]["services"]["jellyfin"]
    assert svc["hosts"] == ["jellyfin.example.com"]

    svc["hosts"].append("jf2.example.com")
    cfg["servers"]["media-server"]["timeout"] = 42
    cfg["servers"]["gpu"] = {"name": "GPU", "mac": "aa:bb:cc:dd:ee:02", "ip": "127.0.0.2",
                             "services": {"ollama": {"name": "Ollama", "port": 11434, "hosts": ["ai.example.com"]}}}
    r = c.put("/api/config", json=cfg, headers=H)
    assert r.status_code == 200, r.json

    state = app.config["STATE"]
    assert state.cfg.servers["media-server"].timeout == 42
    assert state.cfg.host_service_map["jf2.example.com"] == "jellyfin"
    assert state.cfg.services["ollama"].server == "gpu"
    assert state.cfg.api_token == "keep-me"  # not exposed, but kept

    written = yaml.safe_load(path.read_text())
    assert written["api_token"] == "keep-me"
    assert "broadcast" in written["servers"]["media-server"]
    assert "check_interval" in written["servers"]["media-server"]
    assert Path(str(path) + ".bak").exists()
    assert wake.load_config(path).servers.keys() == {"media-server", "gpu"}


def test_invalid_config_is_rejected_and_file_untouched(setup):
    app, path, _ = setup
    before = path.read_text()
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    cfg["servers"]["media-server"]["mac"] = "zz"
    r = c.put("/api/config", json=cfg, headers=H)
    assert r.status_code == 400 and "MAC" in r.json["error"]
    assert path.read_text() == before


def test_add_ignore_rule(setup):
    app, _, _ = setup
    c = app.test_client()
    login(c)
    r = c.post("/api/ignore", json={"type": "path", "value": "/Sessions/Playing?x=1"}, headers=H)
    assert r.status_code == 200
    assert "/sessions/playing" in app.config["STATE"].cfg.ignore_wake_paths


def test_readonly_config(setup):
    app, path, _ = setup
    path.chmod(0o444)
    try:
        c = app.test_client()
        login(c)
        cfg = c.get("/api/config").json
        if cfg["writable"]:
            pytest.skip("running as root – file permissions are not enforced")
        assert c.put("/api/config", json=cfg["config"], headers=H).status_code == 409
    finally:
        path.chmod(0o644)


# -- port split ---------------------------------------------------------- #
def test_dashboard_port_separation(tmp_path):
    port = free_port()
    app = wake.create_app(make_simple(port), dashboard_password="pw", dashboard_port=8081)
    api = app.test_client()  # default SERVER_PORT 80 = API port
    dash = app.test_client()
    assert api.get("/api/session").status_code == 404
    assert api.get("/").status_code == 404
    assert api.get("/forward-auth", headers={"X-Forwarded-Host": "unknown.test"}).status_code == 403
    base = "http://localhost:8081"
    assert dash.get("/api/session", base_url=base).status_code == 200
    assert dash.get("/forward-auth", base_url=base).status_code == 404
    assert dash.get("/health", base_url=base).status_code == 200


def make_simple(port):
    return wake.parse_config({"servers": {"a": {"mac": "aa:bb:cc:dd:ee:01", "ip": "127.0.0.1",
                                                "services": {"x": {"port": port, "hosts": ["x.test"]}}}}})


def test_manual_wake_via_dashboard(setup):
    app, _, port = setup
    c = app.test_client()
    login(c)
    assert c.post("/api/wake/jellyfin", headers=H).status_code == 202
    time.sleep(0.6)  # timeout is 0.3s
    ev = c.get("/api/events?kind=wake").json["events"][0]
    assert ev["source"] == "dashboard" and ev["status"] == "timeout"
