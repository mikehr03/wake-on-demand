#!/usr/bin/env python3
"""wake-on-demand – wake sleeping servers through reverse-proxy forward-auth.

The reverse proxy (e.g. Zoraxy, Traefik, Caddy, nginx) asks ``/forward-auth``
before every request. If the target service is reachable the request passes
immediately. If not, a Wake-on-LAN magic packet is sent to the server that hosts
the service and the request is held until the service answers (or a timeout is hit).

An optional web dashboard (see ``dashboard.py``) shows status, wake history and
live logs and lets you edit the configuration without touching a terminal.
"""

from __future__ import annotations

import hmac
import logging
import os
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml
from flask import Flask, Response, jsonify, request

from history import EventStore, LogBuffer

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
CLIENT_HEADERS = ("X-Forwarded-For", "X-Real-IP")
DEBUG_HEADERS = URI_HEADERS + METHOD_HEADERS + HOST_HEADERS + CLIENT_HEADERS

# Paths that belong to the forward-auth API (main port).
API_PREFIXES = ("/forward-auth", "/check/", "/status", "/health")

SERVER_DEFAULTS: dict[str, Any] = {
    "broadcast": "255.255.255.255",
    "wake_port": 9,
    "wake_packets": 3,
    "wake_packet_interval": 0.4,
    "timeout": 120,
    "check_interval": 1,
    "wake_cooldown": 300,
    "reachable_cache_seconds": 5,
}

_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
class ConfigError(ValueError):
    """Readable configuration problem."""


@dataclass(frozen=True)
class Server:
    key: str
    name: str
    mac: str
    ip: str
    broadcast: str = "255.255.255.255"
    wake_port: int = 9
    wake_packets: int = 3
    wake_packet_interval: float = 0.4
    timeout: float = 120.0
    check_interval: float = 1.0
    wake_cooldown: float = 300.0
    reachable_cache_seconds: float = 5.0


@dataclass(frozen=True)
class Service:
    key: str
    name: str
    port: int
    server: str


@dataclass(frozen=True)
class Config:
    servers: dict[str, Server]
    services: dict[str, Service]
    host_service_map: dict[str, str] = field(default_factory=dict)
    ignore_wake_paths: tuple[str, ...] = ()
    ignore_wake_user_agents: tuple[str, ...] = ()
    api_token: str | None = None


def _normalize_mac(mac: str) -> str:
    cleaned = "".join(ch for ch in mac if ch.isalnum()).lower()
    if len(cleaned) != 12 or any(ch not in "0123456789abcdef" for ch in cleaned):
        raise ConfigError(f"Invalid MAC address: {mac!r}")
    return cleaned


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9_.-]+", "-", value.strip().lower()).strip("-") or "server"


def _num(raw: dict, key: str, kind: type, where: str) -> Any:
    try:
        return kind(raw.get(key, SERVER_DEFAULTS[key]))
    except (TypeError, ValueError):
        raise ConfigError(f"{where}.{key} must be a number") from None


def to_canonical(raw: Any) -> dict:
    """Return the config in the multi-server layout.

    The legacy single-server layout (top-level ``server:`` + ``services:``) is
    converted into ``servers: {<slug>: {..., services: {...}}}``. The result is
    what the dashboard edits and what gets written back on save.
    """
    if not isinstance(raw, dict):
        raise ConfigError("Config must be a YAML mapping.")
    raw = dict(raw)
    if "servers" not in raw and "server" in raw:
        server = dict(raw.pop("server") or {})
        server["services"] = raw.pop("services", None) or {}
        raw["servers"] = {_slug(str(server.get("name", "server"))): server}
    elif "server" in raw:
        raise ConfigError("Use either 'server' (single server) or 'servers', not both.")
    elif raw.get("services"):
        raise ConfigError("With 'servers', define services inside each server.")
    raw.pop("services", None)
    return raw


def parse_config(raw: Any, *, env_token: str | None = None) -> Config:
    """Validate a config mapping (legacy or multi-server layout)."""
    raw = to_canonical(raw)
    servers_raw = raw.get("servers") or {}
    if not isinstance(servers_raw, dict) or not servers_raw:
        raise ConfigError("At least one server is required.")

    servers: dict[str, Server] = {}
    services: dict[str, Service] = {}
    host_map: dict[str, str] = {}

    def add_host(host: Any, svc_key: str) -> None:
        h = str(host).strip().lower()
        if not h:
            return
        if h in host_map and host_map[h] != svc_key:
            raise ConfigError(f"Hostname {h} is mapped to two services ({host_map[h]}, {svc_key})")
        host_map[h] = svc_key

    for skey, s in servers_raw.items():
        skey = str(skey).strip().lower()
        where = f"servers.{skey}"
        if not _KEY_RE.match(skey):
            raise ConfigError(f"{where}: key may only contain a-z, 0-9, '-', '_' and '.'")
        if not isinstance(s, dict):
            raise ConfigError(f"{where} must be a mapping")
        for req in ("mac", "ip"):
            if not s.get(req):
                raise ConfigError(f"Missing required field {where}.{req}")
        _normalize_mac(str(s["mac"]))
        server = Server(
            key=skey,
            name=str(s.get("name") or skey),
            mac=str(s["mac"]),
            ip=str(s["ip"]).strip(),
            broadcast=str(s.get("broadcast") or SERVER_DEFAULTS["broadcast"]),
            wake_port=_num(s, "wake_port", int, where),
            wake_packets=max(1, _num(s, "wake_packets", int, where)),
            wake_packet_interval=_num(s, "wake_packet_interval", float, where),
            timeout=_num(s, "timeout", float, where),
            check_interval=max(0.05, _num(s, "check_interval", float, where)),
            wake_cooldown=_num(s, "wake_cooldown", float, where),
            reachable_cache_seconds=_num(s, "reachable_cache_seconds", float, where),
        )
        if not 0 < server.wake_port < 65536:
            raise ConfigError(f"{where}.wake_port out of range: {server.wake_port}")
        if server.timeout <= 0:
            raise ConfigError(f"{where}.timeout must be > 0")
        servers[skey] = server

        for vkey, v in (s.get("services") or {}).items():
            vkey = str(vkey).strip().lower()
            vwhere = f"{where}.services.{vkey}"
            if not _KEY_RE.match(vkey):
                raise ConfigError(f"{vwhere}: key may only contain a-z, 0-9, '-', '_' and '.'")
            if vkey in services:
                raise ConfigError(f"Service key '{vkey}' is used twice – service keys must be unique")
            if not isinstance(v, dict) or "port" not in v:
                raise ConfigError(f"{vwhere}.port is required")
            try:
                port = int(v["port"])
            except (TypeError, ValueError):
                raise ConfigError(f"{vwhere}.port must be a number") from None
            if not 0 < port < 65536:
                raise ConfigError(f"{vwhere}.port out of range: {port}")
            services[vkey] = Service(vkey, str(v.get("name") or vkey), port, skey)
            for host in v.get("hosts") or []:
                add_host(host, vkey)

    if not services:
        raise ConfigError("At least one service is required.")

    for host, svc in (raw.get("host_service_map") or {}).items():
        svc = str(svc).strip().lower()
        if svc not in services:
            raise ConfigError(f"host_service_map[{host}] points to unknown service '{svc}'")
        add_host(host, svc)

    fwd = raw.get("forward_auth") or {}
    token = env_token or raw.get("api_token") or None
    return Config(
        servers=servers,
        services=services,
        host_service_map=host_map,
        ignore_wake_paths=tuple(str(p).strip().lower() for p in fwd.get("ignore_wake_paths") or [] if str(p).strip()),
        ignore_wake_user_agents=tuple(
            str(u).strip().lower() for u in fwd.get("ignore_wake_user_agents") or [] if str(u).strip()
        ),
        api_token=str(token) if token else None,
    )


def read_raw_config(path: Path) -> dict:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"Config file not found: {path}") from None
    except yaml.YAMLError as err:
        raise ConfigError(f"Invalid YAML in {path}: {err}") from None
    return raw if raw is not None else {}


def load_config(path: Path) -> Config:
    try:
        return parse_config(read_raw_config(path), env_token=os.environ.get("WAKE_API_TOKEN"))
    except ConfigError as err:
        raise SystemExit(str(err)) from None


# --------------------------------------------------------------------------- #
# Wake logic
# --------------------------------------------------------------------------- #
def build_magic_packet(mac: str) -> bytes:
    return b"\xff" * 6 + bytes.fromhex(_normalize_mac(mac)) * 16


class Waker:
    """Thread-safe wake/wait handling for one server, shared by all request threads."""

    def __init__(self, server: Server) -> None:
        self.server = server
        self._lock = threading.Lock()
        self._last_wake = 0.0          # monotonic
        self.last_wake_at: float | None = None   # wall clock, for the dashboard
        self.last_boot_seconds: float | None = None
        self.waiting = 0
        self._reachable_until: dict[int, float] = {}

    def update(self, server: Server) -> None:
        """Apply a new config for this server and keep the wake state."""
        with self._lock:
            if (server.ip, server.mac) != (self.server.ip, self.server.mac):
                self._reachable_until.clear()
            self.server = server

    @property
    def cooldown_left(self) -> float:
        if not self._last_wake:
            return 0.0
        return max(0.0, self.server.wake_cooldown - (time.monotonic() - self._last_wake))

    # -- reachability ------------------------------------------------------- #
    def port_open(self, port: int, timeout: float = 1.0) -> bool:
        try:
            with socket.create_connection((self.server.ip, port), timeout=timeout):
                return True
        except OSError:
            return False

    def is_reachable(self, port: int, *, use_cache: bool = True) -> bool:
        now = time.monotonic()
        if use_cache and self._reachable_until.get(port, 0.0) > now:
            return True
        ok = self.port_open(port)
        if ok:
            self._reachable_until[port] = now + self.server.reachable_cache_seconds
        else:
            self._reachable_until.pop(port, None)
        return ok

    # -- wake ---------------------------------------------------------------- #
    def send_magic_packets(self) -> None:
        s = self.server
        packet = build_magic_packet(s.mac)
        LOG.info("Sending %d magic packet(s) to %s via %s:%d", s.wake_packets, s.name, s.broadcast, s.wake_port)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for i in range(s.wake_packets):
                sock.sendto(packet, (s.broadcast, s.wake_port))
                if i < s.wake_packets - 1:
                    time.sleep(s.wake_packet_interval)

    def _maybe_wake(self) -> bool:
        """Send packets unless a wake happened within the cooldown. Returns True if sent."""
        with self._lock:
            since = time.monotonic() - self._last_wake
            if self._last_wake and since < self.server.wake_cooldown:
                LOG.info("%s: wake cooldown active (%.0fs left) – waiting only",
                         self.server.name, self.server.wake_cooldown - since)
                return False
            self._last_wake = time.monotonic()
            self.last_wake_at = time.time()
        # Sending happens outside the lock so other threads are never blocked.
        try:
            self.send_magic_packets()
        except OSError:
            LOG.exception("Failed to send magic packet to %s", self.server.name)
        return True

    def wait_for(self, svc: Service) -> tuple[bool, float]:
        start = time.monotonic()
        deadline = start + self.server.timeout
        while time.monotonic() < deadline:
            if self.is_reachable(svc.port, use_cache=False):
                elapsed = time.monotonic() - start
                LOG.info("%s reachable after %.1fs", svc.name, elapsed)
                return True, elapsed
            time.sleep(self.server.check_interval)
        elapsed = time.monotonic() - start
        LOG.error("%s not reachable within %.0fs", svc.name, elapsed)
        return False, elapsed

    def wake_and_wait(
        self, svc: Service, on_wake: Callable[[], Any] | None = None
    ) -> tuple[bool, float, bool, Any]:
        """Wake if needed and wait. ``on_wake`` runs once when packets were sent;
        its return value is passed back (used to link the history entry)."""
        if self.is_reachable(svc.port):
            return True, 0.0, False, None
        LOG.info("%s is down – starting wake of %s", svc.name, self.server.name)
        sent = self._maybe_wake()
        token = on_wake() if (sent and on_wake) else None
        with self._lock:
            self.waiting += 1
        try:
            ok, elapsed = self.wait_for(svc)
        finally:
            with self._lock:
                self.waiting -= 1
        if ok and sent:
            self.last_boot_seconds = elapsed
        return ok, elapsed, sent, token


class State:
    """Current config plus one Waker per server; swapped atomically on reload."""

    def __init__(self, cfg: Config, config_path: Path | None = None) -> None:
        self._lock = threading.Lock()
        self.cfg = cfg
        self.config_path = config_path
        self.wakers: dict[str, Waker] = {k: Waker(s) for k, s in cfg.servers.items()}

    def apply(self, cfg: Config) -> None:
        with self._lock:
            wakers = {}
            for key, server in cfg.servers.items():
                w = self.wakers.get(key)
                if w is None:
                    w = Waker(server)
                else:
                    w.update(server)
                wakers[key] = w
            self.wakers = wakers
            self.cfg = cfg

    def snapshot(self) -> tuple[Config, dict[str, Waker]]:
        with self._lock:
            return self.cfg, self.wakers

    def waker_for(self, svc: Service) -> Waker:
        return self.snapshot()[1][svc.server]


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


def client_ip() -> str:
    return _first_header(CLIENT_HEADERS).split(",", 1)[0].strip()


def ignore_reason(cfg: Config, uri: str, user_agent: str) -> str | None:
    uri_l, ua_l = uri.lower(), user_agent.lower()
    for path in cfg.ignore_wake_paths:
        if uri_l.startswith(path):
            return f"path {path}"
    for rule in cfg.ignore_wake_user_agents:
        if rule in ua_l:
            return f"user-agent {rule}"
    return None


def local_port() -> int | None:
    """Port of the listener this request came in on."""
    sock = request.environ.get("gunicorn.socket")
    if sock is not None:
        try:
            return int(sock.getsockname()[1])
        except (OSError, IndexError, TypeError, ValueError):
            pass
    try:
        return int(request.environ.get("SERVER_PORT", ""))
    except ValueError:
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
def create_app(
    cfg: Config | None = None,
    *,
    config_path: Path | None = None,
    data_dir: Path | None = None,
    dashboard_password: str | None = None,
    dashboard_port: int | None = None,
) -> Flask:
    env = os.environ
    if cfg is None:
        config_path = config_path or Path(env.get("WAKE_CONFIG", "config.yaml"))
        cfg = load_config(config_path)
    if data_dir is None and env.get("WAKE_DATA_DIR"):
        data_dir = Path(env["WAKE_DATA_DIR"])
    if data_dir is None and config_path is not None:
        data_dir = config_path.parent
    if dashboard_password is None:
        dashboard_password = env.get("DASHBOARD_PASSWORD") or None
    if dashboard_port is None and env.get("DASHBOARD_PORT"):
        dashboard_port = int(env["DASHBOARD_PORT"])
    if dashboard_port and dashboard_port == int(env.get("PORT", "8080")):
        dashboard_port = None  # same port: no split

    app = Flask(__name__, static_folder=None)
    state = State(cfg, config_path)
    events = EventStore.open(data_dir)
    app.config.update(STATE=state, EVENTS=events, LOGS=LOG_BUFFER)

    def token_ok() -> bool:
        token = state.cfg.api_token
        if not token:
            return True
        supplied = request.headers.get("X-Wake-Token") or request.args.get("token") or ""
        return hmac.compare_digest(supplied, token)

    @app.before_request
    def split_ports():
        # With DASHBOARD_PORT set, the forward-auth API and the dashboard listen on
        # different ports, so a firewall can expose only the API to a DMZ proxy.
        if not dashboard_port:
            return None
        is_api = request.path.startswith(API_PREFIXES)
        on_dashboard_port = local_port() == dashboard_port
        if is_api and on_dashboard_port and request.path != "/health":
            return _reply(404, status="not found")
        if not is_api and not on_dashboard_port:
            return _reply(404, status="not found")
        return None

    @app.route("/forward-auth", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    def forward_auth():
        cfg = state.cfg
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
            events.record_rejected(host, request.remote_addr or "")
            # Deliberately no details: this body may reach the internet.
            return _reply(403, status="forbidden")
        svc = cfg.services[svc_key]
        waker = state.waker_for(svc)

        if waker.is_reachable(svc.port):
            return _reply(200, svc, status="authorized")

        reason = ignore_reason(cfg, uri, user_agent)
        if reason:
            LOG.info("Wake suppressed for %s (%s, uri=%s)", svc.name, reason, uri or "-")
            events.record_suppressed(svc, host, uri, user_agent, reason)
            return _reply(200, svc, status="authorized", wake_ignored=True)

        trigger = dict(host=host, path=uri, user_agent=user_agent, client=client_ip(),
                       proxy=request.remote_addr or "", source="request")
        ok, elapsed, sent, event_id = waker.wake_and_wait(
            svc, on_wake=lambda: events.start_wake(svc, **trigger))
        events.finish_wake(event_id, ok, elapsed)
        if ok:
            return _reply(200, svc, wake_sent=sent, status="authorized", wait_seconds=round(elapsed, 1))
        return _reply(503, svc, wake_sent=sent, status="unavailable", error="Service did not come up in time.")

    @app.get("/check/<service_key>")
    def check(service_key: str):
        if not token_ok():
            return _reply(401, status="unauthorized")
        svc = state.cfg.services.get(service_key.lower())
        if not svc:
            return _reply(404, status="error", error="Unknown service")
        LOG.info("Manual wake check for %s from %s", svc.name, request.remote_addr)
        ok, elapsed, sent, event_id = state.waker_for(svc).wake_and_wait(
            svc, on_wake=lambda: events.start_wake(svc, source="check", client=request.remote_addr or ""))
        events.finish_wake(event_id, ok, elapsed)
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
        cfg, wakers = state.snapshot()
        return _reply(
            200,
            servers={k: s.name for k, s in cfg.servers.items()},
            services={
                k: {"name": s.name, "server": s.server,
                    "reachable": wakers[s.server].port_open(s.port, timeout=0.5)}
                for k, s in cfg.services.items()
            },
        )

    from dashboard import register_dashboard
    register_dashboard(app, password=dashboard_password)
    return app


LOG_BUFFER = LogBuffer(capacity=2000)


def _setup_logging() -> None:
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=level, format="%(asctime)s [%(levelname)s] %(message)s")
    LOG.setLevel(level)
    if LOG_BUFFER not in LOG.handlers:
        LOG.addHandler(LOG_BUFFER)


_setup_logging()

if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), threaded=True)
