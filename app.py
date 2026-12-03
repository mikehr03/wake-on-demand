#!/usr/bin/env python3
"""wake-on-demand – wake a sleeping server through reverse-proxy forward-auth.

The reverse proxy (e.g. Zoraxy, Traefik, Caddy, nginx) asks ``/forward-auth``
before every request. If the target service is reachable the request passes
immediately. If not, a Wake-on-LAN magic packet is sent and the request is held
until the service answers (or a timeout is hit).
"""

from __future__ import annotations

import hmac
import logging
import os
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from flask import Flask, Response, jsonify, request

LOG = logging.getLogger("wake-on-demand")

URI_HEADERS = (
    "X-Forwarded-Uri",
    "X-Original-Uri",
    "X-Forwarded-Url",
    "X-Original-Url",
    "X-Rewrite-Url",
)
METHOD_HEADERS = ("X-Forwarded-Method", "X-Original-Method")
HOST_HEADERS = ("X-Forwarded-Host", "X-Original-Host", "Host")
DEBUG_HEADERS = URI_HEADERS + METHOD_HEADERS + HOST_HEADERS + ("X-Forwarded-For", "X-Real-IP")


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Service:
    key: str
    name: str
    port: int


@dataclass(frozen=True)
class Config:
    server_name: str
    mac: str
    ip: str
    broadcast: str
    wake_port: int = 9
    wake_packets: int = 3
    wake_packet_interval: float = 0.4
    timeout: float = 120.0
    check_interval: float = 1.0
    wake_cooldown: float = 300.0
    reachable_cache_seconds: float = 5.0
    api_token: str | None = None
    ignore_wake_paths: tuple[str, ...] = ()
    ignore_wake_user_agents: tuple[str, ...] = ()
    services: dict[str, Service] = field(default_factory=dict)
    host_service_map: dict[str, str] = field(default_factory=dict)


def _normalize_mac(mac: str) -> str:
    cleaned = "".join(ch for ch in mac if ch.isalnum()).lower()
    if len(cleaned) != 12 or any(ch not in "0123456789abcdef" for ch in cleaned):
        raise ValueError(f"Invalid MAC address: {mac!r}")
    return cleaned


def load_config(path: Path) -> Config:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"Config file not found: {path}") from None
    except yaml.YAMLError as err:
        raise SystemExit(f"Invalid YAML in {path}: {err}") from None

    if not isinstance(raw, dict):
        raise SystemExit("Config must be a YAML mapping.")

    server = raw.get("server") or {}
    for key in ("mac", "ip"):
        if key not in server:
            raise SystemExit(f"Missing required field server.{key}")

    services: dict[str, Service] = {}
    for key, svc in (raw.get("services") or {}).items():
        if not isinstance(svc, dict) or "port" not in svc:
            raise SystemExit(f"services.{key}.port is required")
        port = int(svc["port"])
        if not 0 < port < 65536:
            raise SystemExit(f"services.{key}.port out of range: {port}")
        services[str(key).lower()] = Service(str(key).lower(), str(svc.get("name", key)), port)

    if not services:
        raise SystemExit("At least one entry under 'services' is required.")

    host_map = {str(h).lower(): str(s).lower() for h, s in (raw.get("host_service_map") or {}).items()}
    for host, svc in host_map.items():
        if svc not in services:
            raise SystemExit(f"host_service_map[{host}] points to unknown service '{svc}'")

    fwd = raw.get("forward_auth") or {}
    token = os.environ.get("WAKE_API_TOKEN") or raw.get("api_token") or None

    _normalize_mac(str(server["mac"]))  # validate early

    return Config(
        server_name=str(server.get("name", "Server")),
        mac=str(server["mac"]),
        ip=str(server["ip"]),
        broadcast=str(server.get("broadcast", "255.255.255.255")),
        wake_port=int(server.get("wake_port", 9)),
        wake_packets=max(1, int(server.get("wake_packets", 3))),
        wake_packet_interval=float(server.get("wake_packet_interval", 0.4)),
        timeout=float(server.get("timeout", 120)),
        check_interval=float(server.get("check_interval", 1)),
        wake_cooldown=float(server.get("wake_cooldown", 300)),
        reachable_cache_seconds=float(server.get("reachable_cache_seconds", 5)),
        api_token=str(token) if token else None,
        ignore_wake_paths=tuple(str(p).lower() for p in fwd.get("ignore_wake_paths", []) if p),
        ignore_wake_user_agents=tuple(str(u).lower() for u in fwd.get("ignore_wake_user_agents", []) if u),
        services=services,
        host_service_map=host_map,
    )


# --------------------------------------------------------------------------- #
# Wake logic
# --------------------------------------------------------------------------- #
def build_magic_packet(mac: str) -> bytes:
    return b"\xff" * 6 + bytes.fromhex(_normalize_mac(mac)) * 16


class Waker:
    """Thread-safe wake/wait handling shared by all request threads."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._lock = threading.Lock()
        self._last_wake = 0.0
        self._reachable_until: dict[int, float] = {}

    # -- reachability ------------------------------------------------------- #
    def port_open(self, port: int, timeout: float = 1.0) -> bool:
        try:
            with socket.create_connection((self.cfg.ip, port), timeout=timeout):
                return True
        except OSError:
            return False

    def is_reachable(self, port: int, *, use_cache: bool = True) -> bool:
        now = time.monotonic()
        if use_cache and self._reachable_until.get(port, 0.0) > now:
            return True
        ok = self.port_open(port)
        if ok:
            self._reachable_until[port] = now + self.cfg.reachable_cache_seconds
        else:
            self._reachable_until.pop(port, None)
        return ok

    # -- wake ---------------------------------------------------------------- #
    def send_magic_packets(self) -> None:
        packet = build_magic_packet(self.cfg.mac)
        LOG.info(
            "Sending %d magic packet(s) to %s via %s:%d",
            self.cfg.wake_packets, self.cfg.server_name, self.cfg.broadcast, self.cfg.wake_port,
        )
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for i in range(self.cfg.wake_packets):
                sock.sendto(packet, (self.cfg.broadcast, self.cfg.wake_port))
                if i < self.cfg.wake_packets - 1:
                    time.sleep(self.cfg.wake_packet_interval)

    def _maybe_wake(self) -> bool:
        """Send packets unless a wake happened within the cooldown. Returns True if sent."""
        with self._lock:
            since = time.monotonic() - self._last_wake
            if self._last_wake and since < self.cfg.wake_cooldown:
                LOG.info("Wake cooldown active (%.0fs left) – waiting only", self.cfg.wake_cooldown - since)
                return False
            self._last_wake = time.monotonic()
        # Sending happens outside the lock so other threads are never blocked.
        try:
            self.send_magic_packets()
        except OSError:
            LOG.exception("Failed to send magic packet")
        return True

    def wait_for(self, svc: Service) -> tuple[bool, float]:
        start = time.monotonic()
        deadline = start + self.cfg.timeout
        while time.monotonic() < deadline:
            if self.is_reachable(svc.port, use_cache=False):
                elapsed = time.monotonic() - start
                LOG.info("%s reachable after %.1fs", svc.name, elapsed)
                return True, elapsed
            time.sleep(self.cfg.check_interval)
        elapsed = time.monotonic() - start
        LOG.error("%s not reachable within %.0fs", svc.name, elapsed)
        return False, elapsed

    def wake_and_wait(self, svc: Service) -> tuple[bool, float, bool]:
        if self.is_reachable(svc.port):
            return True, 0.0, False
        LOG.info("%s is down – starting wake", svc.name)
        sent = self._maybe_wake()
        ok, elapsed = self.wait_for(svc)
        return ok, elapsed, sent


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def _first_header(names: tuple[str, ...]) -> str:
    for name in names:
        value = request.headers.get(name)
        if value:
            return value.strip()
    return ""


def forwarded_hostname() -> str:
    host = _first_header(HOST_HEADERS).split(",", 1)[0].strip()
    if host.startswith("["):  # IPv6 literal
        end = host.find("]")
        host = host[1:end] if end != -1 else host
    else:
        host = host.split(":", 1)[0]
    return host.lower()


def ignore_reason(cfg: Config, uri: str, user_agent: str) -> str | None:
    uri_l, ua_l = uri.lower(), user_agent.lower()
    for path in cfg.ignore_wake_paths:
        if uri_l.startswith(path):
            return f"path {path}"
    for rule in cfg.ignore_wake_user_agents:
        if rule in ua_l:
            return f"user-agent {rule}"
    return None


def _reply(status_code: int, svc: Service | None = None, *, wake_sent: bool = False, **body: Any) -> tuple[Response, int]:
    resp = jsonify(**body)
    if svc:
        resp.headers["X-Wake-Service"] = svc.key
        resp.headers["X-Wake-Sent"] = str(wake_sent).lower()
    return resp, status_code


# --------------------------------------------------------------------------- #
# App factory
# --------------------------------------------------------------------------- #
def create_app(cfg: Config | None = None) -> Flask:
    if cfg is None:
        cfg = load_config(Path(os.environ.get("WAKE_CONFIG", "config.yaml")))

    app = Flask(__name__)
    waker = Waker(cfg)
    app.config["WAKER"] = waker

    def token_ok() -> bool:
        if not cfg.api_token:
            return True
        supplied = request.headers.get("X-Wake-Token") or request.args.get("token") or ""
        return hmac.compare_digest(supplied, cfg.api_token)

    @app.route("/forward-auth", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    def forward_auth():
        host = forwarded_hostname()
        uri = _first_header(URI_HEADERS)
        user_agent = request.headers.get("User-Agent", "")

        if LOG.isEnabledFor(logging.DEBUG):
            LOG.debug(
                "forward-auth host=%s method=%s uri=%s headers=%s",
                host, _first_header(METHOD_HEADERS) or request.method, uri,
                {h: request.headers[h] for h in DEBUG_HEADERS if h in request.headers},
            )

        svc_key = cfg.host_service_map.get(host)
        if not svc_key:
            LOG.warning("Rejected unknown host: %s", host or "<none>")
            # Deliberately no details: this body may reach the internet.
            return _reply(403, status="forbidden")
        svc = cfg.services[svc_key]

        if waker.is_reachable(svc.port):
            return _reply(200, svc, status="authorized")

        reason = ignore_reason(cfg, uri, user_agent)
        if reason:
            LOG.info("Wake suppressed for %s (%s, uri=%s)", svc.name, reason, uri or "-")
            return _reply(200, svc, status="authorized", wake_ignored=True)

        ok, elapsed, sent = waker.wake_and_wait(svc)
        if ok:
            return _reply(200, svc, wake_sent=sent, status="authorized", wait_seconds=round(elapsed, 1))
        return _reply(503, svc, wake_sent=sent, status="unavailable", error="Service did not come up in time.")

    @app.get("/check/<service_key>")
    def check(service_key: str):
        if not token_ok():
            return _reply(401, status="unauthorized")
        svc = cfg.services.get(service_key.lower())
        if not svc:
            return _reply(404, status="error", error="Unknown service")
        LOG.info("Manual wake check for %s from %s", svc.name, request.remote_addr)
        ok, elapsed, sent = waker.wake_and_wait(svc)
        return _reply(
            200 if ok else 503, svc, wake_sent=sent,
            status="ready" if ok else "unavailable", service=svc.key, wait_seconds=round(elapsed, 1),
        )

    @app.get("/health")
    def health():
        # Liveness of this service only – never wakes or probes the target.
        return _reply(200, status="ok")

    @app.get("/status")
    def status():
        if not token_ok():
            return _reply(401, status="unauthorized")
        return _reply(
            200,
            server=cfg.server_name,
            services={
                k: {"name": s.name, "reachable": waker.port_open(s.port, timeout=0.5)}
                for k, s in cfg.services.items()
            },
        )

    return app


def _setup_logging() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(message)s",
    )


_setup_logging()

if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
