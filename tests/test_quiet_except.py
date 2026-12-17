"""Exceptions to quiet hours: requests from the internal proxy or internal clients still wake."""

import pytest
import yaml

import app as wake
from test_dashboard import H, login
from test_pr3 import base_raw, make_app


def test_parse_quiet_except():
    raw = base_raw(quiet_hours="01:00-07:00",
                   quiet_hours_except={"proxies": ["192.168.7.67", "Zoraxy intern"], "clients": "192.168.10.0/24"})
    raw["forward_auth"] = {"quiet_hours_except": ["10.0.0.0/8"]}
    cfg = wake.parse_config(raw)
    qe = cfg.servers["big"].quiet_hours_except
    assert qe.match("192.168.7.67", "", "1.2.3.4") == "proxy 192.168.7.67"
    assert qe.match("10.9.9.9", "zoraxy INTERN", "") == "proxy zoraxy INTERN"
    assert qe.match("192.168.9.3", "DMZ", "192.168.10.44") == "client 192.168.10.44"
    assert qe.match("192.168.9.3", "DMZ", "203.0.113.5") is None
    assert cfg.quiet_hours_except.match("10.1.2.3", "", "") == "proxy 10.1.2.3"
    assert wake.parse_config(base_raw()).servers["big"].quiet_hours_except is None


@pytest.mark.parametrize("value,msg", [
    ({"clients": ["intern"]}, "not an IP address"),
    ({"networks": ["10.0.0.0/8"]}, "takes proxies and clients"),
])
def test_quiet_except_errors(value, msg):
    with pytest.raises(wake.ConfigError, match=msg):
        wake.parse_config(base_raw(quiet_hours_except=value))


def _app(tmp_path, monkeypatch, server_except=None, global_except=None):
    app = make_app(tmp_path, timeout=0.3)
    path = tmp_path / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["servers"]["big"]["services"]["jf"]["hosts"] = ["jf.example.com"]
    raw["servers"]["big"]["quiet_hours"] = "01:00-07:00"
    if server_except:
        raw["servers"]["big"]["quiet_hours_except"] = server_except
    raw["proxies"] = {"192.168.7.67": "Zoraxy intern", "192.168.9.3": "Zoraxy DMZ"}
    if global_except:
        raw["forward_auth"] = {"quiet_hours_except": global_except}
    path.write_text(yaml.safe_dump(raw))
    state = app.config["STATE"]
    state.apply(wake.load_config(path))
    monkeypatch.setattr(state, "quiet_now", lambda server: True)
    return app, state


def _ask(app, proxy, client="203.0.113.5"):
    return app.test_client().get("/forward-auth", environ_base={"REMOTE_ADDR": proxy},
                                 headers={"X-Forwarded-Host": "jf.example.com", "X-Forwarded-For": client})


def test_internal_proxy_wakes_during_quiet_hours(tmp_path, monkeypatch):
    app, state = _app(tmp_path, monkeypatch, server_except={"proxies": ["Zoraxy intern"]})
    r = _ask(app, "192.168.9.3")                        # DMZ proxy: quiet hours apply
    assert r.json.get("wake_ignored")
    assert state.events.recent(kind="suppressed")[0]["reason"] == "quiet hours"
    assert not state.events.recent(kind="wake")
    _ask(app, "192.168.7.67")                           # internal proxy (by name): wakes
    wakes = state.events.recent(kind="wake")
    assert len(wakes) == 1 and wakes[0]["proxy"] == "192.168.7.67"


def test_global_client_exception_and_server_override(tmp_path, monkeypatch):
    app, state = _app(tmp_path, monkeypatch, global_except={"clients": ["192.168.0.0/16"]})
    _ask(app, "192.168.9.3", client="192.168.7.20")     # internal client through the DMZ proxy
    assert len(state.events.recent(kind="wake")) == 1
    (tmp_path / "b").mkdir()
    app, state = _app(tmp_path / "b", monkeypatch, server_except={"proxies": ["10.0.0.1"]},
                      global_except={"clients": ["192.168.0.0/16"]})
    _ask(app, "192.168.9.3", client="192.168.7.20")     # the server's own list replaces the global one
    assert not state.events.recent(kind="wake")


def test_form_roundtrip(tmp_path, monkeypatch):
    app, state = _app(tmp_path, monkeypatch, server_except={"proxies": "192.168.7.67", "clients": ["192.168.7.0/24"]},
                      global_except=["Zoraxy intern"])
    c = app.test_client()
    login(c)
    cfg = c.get("/api/config").json["config"]
    assert cfg["servers"]["big"]["quiet_hours_except"] == {"proxies": ["192.168.7.67"], "clients": ["192.168.7.0/24"]}
    assert cfg["servers"]["nas"]["quiet_hours_except"] == {"proxies": [], "clients": []}
    assert cfg["forward_auth"]["quiet_hours_except"] == {"proxies": ["Zoraxy intern"], "clients": []}
    assert c.put("/api/config", json=cfg, headers=H).status_code == 200
    wb = yaml.safe_load((tmp_path / "config.yaml").read_text())
    assert wb["servers"]["big"]["quiet_hours_except"] == {"proxies": ["192.168.7.67"], "clients": ["192.168.7.0/24"]}
    assert "quiet_hours_except" not in wb["servers"]["nas"]
    assert wb["forward_auth"]["quiet_hours_except"] == {"proxies": ["Zoraxy intern"]}
    ov = c.get("/api/overview").json
    big = next(s for s in ov["servers"] if s["key"] == "big")
    assert big["quiet_hours_except"] == ["192.168.7.67", "192.168.7.0/24"]
