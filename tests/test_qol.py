import dataclasses
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

import app as wake
import notify
from test_app import Listener, free_port
from test_dashboard import H, LEGACY, login

BROWSER = {"X-Forwarded-Host": "jellyfin.example.com", "X-Forwarded-Uri": "/web/",
           "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document",
           "Accept": "text/html", "Accept-Language": "de-DE,de;q=0.9"}


def build(tmp_path: Path, extra: str = "", password="pw"):
    port = free_port()
    path = tmp_path / "config.yaml"
    path.write_text(LEGACY.replace("PORT", str(port)) + extra)
    app = wake.create_app(wake.load_config(path), config_path=path, data_dir=tmp_path,
                          dashboard_password=password)
    for w in app.config["STATE"].wakers.values():
        w.send_magic_packets = lambda: None
    return app, path, port


# -- quiet hours ----------------------------------------------------------- #
@pytest.mark.parametrize("hours, hh, mm, expected", [
    ("01:00-07:00", 3, 0, True), ("01:00-07:00", 7, 0, False),
    ("22:30-06:00", 23, 0, True), ("22:30-06:00", 5, 59, True), ("22:30-06:00", 12, 0, False),
])
def test_quiet_hours(hours, hh, mm, expected):
    server = wake.Server("a", "A", "aa:bb:cc:dd:ee:ff", "1.1.1.1",
                         quiet_hours=wake.parse_quiet_hours(hours, "x"))
    now = time.struct_time((2026, 1, 1, hh, mm, 0, 0, 1, -1))
    assert server.in_quiet_hours(now) is expected


def test_quiet_hours_invalid():
    with pytest.raises(wake.ConfigError, match="quiet_hours"):
        wake.parse_quiet_hours("late", "servers.a")


def test_quiet_hours_suppress_wake(tmp_path, monkeypatch):
    app, _, _ = build(tmp_path)
    monkeypatch.setattr(wake.Server, "in_quiet_hours", lambda self, now=None: True)
    c = app.test_client()
    r = c.get("/forward-auth", headers={"X-Forwarded-Host": "jellyfin.example.com"})
    assert r.status_code == 200 and r.json["wake_ignored"] is True
    r = c.get("/forward-auth", headers=BROWSER)
    assert r.status_code == 503 and "schläft" in r.get_data(as_text=True)


# -- waiting page -------------------------------------------------------- #
def test_browser_gets_waiting_page_and_wake_runs_in_background(tmp_path):
    app, _, port = build(tmp_path)
    c = app.test_client()
    start = time.monotonic()
    r = c.get("/forward-auth", headers=BROWSER)
    assert time.monotonic() - start < 0.5          # not held
    assert r.status_code == 503 and r.mimetype == "text/html"
    assert "wird geweckt" in r.get_data(as_text=True)
    assert r.headers["Cache-Control"] == "no-store"
    time.sleep(0.15)  # let the background wake send its packets first
    lst = Listener(port)
    try:
        time.sleep(0.3)
        assert c.get("/forward-auth", headers=BROWSER).status_code == 200
    finally:
        lst.close()
    login(c)
    ev = c.get("/api/events?kind=wake").json["events"]
    assert len(ev) == 1 and ev[0]["status"] == "ok"


def test_apps_are_still_held(tmp_path):
    app, _, port = build(tmp_path)
    threading.Timer(0.1, lambda: Listener(port)).start()
    r = app.test_client().get("/forward-auth", headers={"X-Forwarded-Host": "jellyfin.example.com",
                                                         "Accept": "application/json"})
    assert r.status_code == 200 and r.headers["X-Wake-Sent"] == "true"


def test_waiting_page_can_be_disabled(tmp_path):
    app, _, _ = build(tmp_path)
    state = app.config["STATE"]
    state.apply(dataclasses.replace(state.cfg, waiting_page=False))
    r = app.test_client().get("/forward-auth", headers=BROWSER)
    assert r.status_code == 503 and r.mimetype == "application/json"  # held until timeout (0.3s)


@pytest.mark.parametrize("headers, expected", [
    ({"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}, True),
    ({"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty", "Accept": "text/html"}, False),
    ({"Accept": "text/html,application/xhtml+xml"}, True),
    ({"Accept": "application/json"}, False),
    ({"Accept": "text/html", "X-Forwarded-Method": "POST"}, False),
])
def test_browser_detection(headers, expected):
    from waiting_page import is_browser_navigation
    assert is_browser_navigation(headers) is expected


# -- notifications --------------------------------------------------------- #
class Sink(BaseHTTPRequestHandler):
    received: list = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        Sink.received.append((self.path, dict(self.headers), body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


@pytest.fixture
def sink():
    Sink.received = []
    srv = HTTPServer(("127.0.0.1", 0), Sink)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def wait_for(pred, timeout=3):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_notifications_on_wake_and_timeout(tmp_path, sink):
    extra = f"""
notifications:
  on_wake: true
  on_timeout: true
  language: de
  targets:
    - {{type: ntfy, url: "{sink}/topic", token: abc}}
    - {{type: webhook, url: "{sink}/hook"}}
"""
    app, _, _ = build(tmp_path, extra)
    app.test_client().get("/forward-auth", headers={"X-Forwarded-Host": "jellyfin.example.com"})
    assert wait_for(lambda: len(Sink.received) >= 4)
    ntfy = [r for r in Sink.received if r[0] == "/topic"]
    assert ntfy[0][1]["Authorization"] == "Bearer abc"
    assert "Magic Packet" in ntfy[0][2].decode()
    hooks = [json.loads(r[2]) for r in Sink.received if r[0] == "/hook"]
    assert {h["event"] for h in hooks} == {"wake", "timeout"}


def test_rejected_notification_is_rate_limited(tmp_path, sink):
    app, _, _ = build(tmp_path, f"""
notifications:
  on_wake: false
  on_timeout: false
  on_rejected: true
  targets: [{{type: discord, url: "{sink}/d"}}]
proxies: {{"127.0.0.1": "DMZ Zoraxy"}}
""")
    c = app.test_client()
    for _ in range(3):
        c.get("/forward-auth", headers={"X-Forwarded-Host": "evil.test"})
    assert wait_for(lambda: len(Sink.received) >= 1)
    time.sleep(0.2)
    assert len(Sink.received) == 1
    assert "DMZ Zoraxy" in json.loads(Sink.received[0][2])["content"]


def test_notify_config_errors():
    with pytest.raises(notify.NotifyError, match="type"):
        notify.parse_notifications({"targets": [{"type": "sms", "url": "http://x"}]})
    with pytest.raises(notify.NotifyError, match="token"):
        notify.parse_notifications({"targets": [{"type": "gotify", "url": "http://x"}]})


def test_dashboard_test_notification(tmp_path, sink):
    app, _, _ = build(tmp_path)
    c = app.test_client()
    login(c)
    r = c.post("/api/test/notify", json={"notifications": {"targets": [{"type": "gotify", "url": sink, "token": "t"}]}},
               headers=H)
    assert r.status_code == 200 and r.json["ok"] is True
    assert Sink.received[0][0] == "/message?token=t"


# -- proxy names ----------------------------------------------------------- #
def test_proxy_names_in_history(tmp_path):
    app, _, _ = build(tmp_path, '\nproxies: {"127.0.0.1": "Interne Zoraxy"}\n')
    c = app.test_client()
    c.get("/forward-auth", headers={"X-Forwarded-Host": "unknown.test"})
    login(c)
    ev = c.get("/api/events?kind=rejected").json["events"][0]
    assert ev["proxy_name"] == "Interne Zoraxy"


# -- metrics --------------------------------------------------------------- #
def test_metrics(tmp_path):
    app, _, port = build(tmp_path)
    c = app.test_client()
    c.get("/forward-auth", headers={"X-Forwarded-Host": "jellyfin.example.com", "X-Forwarded-Uri": "/users/me"})
    # LEGACY has api_token: keep-me
    assert c.get("/metrics").status_code == 401
    r = c.get("/metrics", headers={"Authorization": "Bearer keep-me"})
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    assert 'wake_on_demand_service_up{server="media-server",service="jellyfin"} 0' in body
    assert "wake_on_demand_suppressed_total 1" in body


# -- test buttons ---------------------------------------------------------- #
def test_server_test_button(tmp_path):
    app, _, port = build(tmp_path)
    c = app.test_client()
    login(c)
    lst = Listener(port)
    try:
        r = c.post("/api/test/server", headers=H, json={"server": {
            "mac": "aa:bb:cc:dd:ee:01", "ip": "127.0.0.1", "broadcast": "127.255.255.255",
            "services": {"jf": {"port": port}}}})
    finally:
        lst.close()
    assert r.status_code == 200 and r.json["packet"] == "sent"
    assert r.json["services"] == [{"key": "jf", "port": port, "reachable": True}]
    bad = c.post("/api/test/server", headers=H, json={"server": {"mac": "nope", "ip": "1.1.1.1"}})
    assert bad.status_code == 400


# -- YAML view -------------------------------------------------------------- #
def test_raw_yaml_masks_token_and_keeps_comments(tmp_path):
    app, path, port = build(tmp_path)
    c = app.test_client()
    login(c)
    text = c.get("/api/config/raw").json["yaml"]
    assert "keep-me" not in text and '"********"' in text
    edited = "# my comment\n" + text.replace("timeout: 0.3", "timeout: 0.4")
    r = c.put("/api/config/raw", json={"yaml": edited}, headers=H)
    assert r.status_code == 200, r.json
    on_disk = path.read_text()
    assert on_disk.startswith("# my comment") and "keep-me" in on_disk
    assert app.config["STATE"].cfg.servers["media-server"].timeout == 0.4
    assert app.config["STATE"].cfg.api_token == "keep-me"
    assert c.put("/api/config/raw", json={"yaml": "servers: [broken"}, headers=H).status_code == 400
    assert path.read_text() == on_disk


def test_form_roundtrip_keeps_new_sections(tmp_path, sink):
    app, path, _ = build(tmp_path, f"""
proxies: {{"10.0.0.2": "DMZ"}}
notifications:
  on_ready: true
  targets: [{{type: ntfy, url: "{sink}/t"}}]
""")
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    cfg["servers"]["media-server"]["quiet_hours"] = "01:00-07:00"
    cfg["forward_auth"]["waiting_page"] = False
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    written = yaml.safe_load(path.read_text())
    assert written["proxies"] == {"10.0.0.2": "DMZ"}
    assert written["notifications"]["on_ready"] is True
    assert written["servers"]["media-server"]["quiet_hours"] == "01:00-07:00"
    assert written["forward_auth"]["waiting_page"] is False
    live = app.config["STATE"].cfg
    assert wake.format_quiet_hours(live.servers["media-server"].quiet_hours) == "01:00-07:00"
    assert live.waiting_page is False
