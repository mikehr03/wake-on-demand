import socket
import threading
import time

import pytest

import app as wake


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


SERVER_FIELDS = {f for f in wake.Server.__dataclass_fields__}


def make_cfg(port: int, **kw) -> wake.Config:
    server = dict(
        key="test",
        name="Test",
        mac="AA:BB:CC:DD:EE:FF",
        ip="127.0.0.1",
        broadcast="127.255.255.255",
        wake_port=free_port(),
        wake_packets=1,
        timeout=2,
        check_interval=0.1,
        wake_cooldown=60,
    )
    server.update({k: v for k, v in kw.items() if k in SERVER_FIELDS})
    rest = dict(
        servers={"test": wake.Server(**server)},
        services={"media": wake.Service("media", "Media", port, "test")},
        host_service_map={"media.example.com": "media"},
        ignore_wake_paths=("/users/me",),
    )
    rest.update({k: v for k, v in kw.items() if k not in SERVER_FIELDS})
    return wake.Config(**rest)


def waker(app) -> wake.Waker:
    return app.config["STATE"].wakers["test"]


class Listener:
    def __init__(self, port: int):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
                c.close()
            except OSError:
                return

    def close(self):
        self.sock.close()


def test_magic_packet():
    pkt = wake.build_magic_packet("aa-bb-cc-dd-ee-ff")
    assert len(pkt) == 102 and pkt[:6] == b"\xff" * 6


def test_invalid_mac():
    with pytest.raises(ValueError):
        wake.build_magic_packet("zz:zz")


def test_unknown_host_leaks_nothing():
    client = wake.create_app(make_cfg(free_port())).test_client()
    r = client.get("/forward-auth", headers={"X-Forwarded-Host": "evil.example.com"})
    assert r.status_code == 403
    assert "127.0.0.1" not in r.get_data(as_text=True)
    assert "media" not in r.get_data(as_text=True)


def test_reachable_passes_without_wake():
    port = free_port()
    lst = Listener(port)
    try:
        client = wake.create_app(make_cfg(port)).test_client()
        r = client.get("/forward-auth", headers={"X-Forwarded-Host": "Media.Example.com:443"})
        assert r.status_code == 200 and r.headers["X-Wake-Sent"] == "false"
    finally:
        lst.close()


def test_ignored_path_does_not_wake():
    client = wake.create_app(make_cfg(free_port())).test_client()
    r = client.get("/forward-auth", headers={"X-Forwarded-Host": "media.example.com", "X-Forwarded-Uri": "/Users/Me"})
    assert r.status_code == 200 and r.json["wake_ignored"] is True


def test_wake_then_service_comes_up():
    port = free_port()
    app = wake.create_app(make_cfg(port))
    client = app.test_client()
    holder = {}
    threading.Timer(0.5, lambda: holder.setdefault("l", Listener(port))).start()
    r = client.get("/forward-auth", headers={"X-Forwarded-Host": "media.example.com"})
    holder["l"].close()
    assert r.status_code == 200 and r.headers["X-Wake-Sent"] == "true"


def test_timeout_and_cooldown():
    port = free_port()
    client = wake.create_app(make_cfg(port, timeout=0.3)).test_client()
    r1 = client.get("/forward-auth", headers={"X-Forwarded-Host": "media.example.com"})
    r2 = client.get("/forward-auth", headers={"X-Forwarded-Host": "media.example.com"})
    assert r1.status_code == 503 and r1.headers["X-Wake-Sent"] == "true"
    assert r2.status_code == 503 and r2.headers["X-Wake-Sent"] == "false"  # cooldown


def test_concurrent_requests_send_one_wake():
    port = free_port()
    app = wake.create_app(make_cfg(port, timeout=0.5))
    sent = []
    waker(app).send_magic_packets = lambda: sent.append(1)
    results = []

    def hit():
        results.append(app.test_client().get("/forward-auth", headers={"X-Forwarded-Host": "media.example.com"}).status_code)

    threads = [threading.Thread(target=hit) for _ in range(8)]
    start = time.monotonic()
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(sent) == 1
    assert time.monotonic() - start < 1.5  # waits run in parallel, not serialized


def test_token_protects_check_and_status():
    client = wake.create_app(make_cfg(free_port(), api_token="s3cret", timeout=0.2)).test_client()
    assert client.get("/status").status_code == 401
    assert client.get("/check/media").status_code == 401
    assert client.get("/status", headers={"X-Wake-Token": "s3cret"}).status_code == 200
    assert client.get("/health").status_code == 200


def test_config_validation(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("server: {mac: 'aa:bb:cc:dd:ee:ff', ip: 1.2.3.4}\nservices: {a: {port: 1}}\nhost_service_map: {x.y: b}\n")
    with pytest.raises(SystemExit, match="unknown service"):
        wake.load_config(p)
