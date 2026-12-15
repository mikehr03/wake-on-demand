"""Web dashboard: status, wake history, live logs and a config editor.

Enabled when ``DASHBOARD_PASSWORD`` is set. With ``DASHBOARD_PORT`` it listens
on its own port, so the forward-auth port can be exposed to a DMZ proxy while the
dashboard stays internal.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml
from flask import Blueprint, Flask, jsonify, request, send_from_directory, session

import app as core

LOG = logging.getLogger("wake-on-demand")
STATIC_DIR = Path(__file__).resolve().parent / "static"
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "wake-dashboard"
LOGIN_WINDOW = 300
LOGIN_MAX_FAILURES = 5


# --------------------------------------------------------------------------- #
# Config file helpers
# --------------------------------------------------------------------------- #
def config_for_editing(raw: dict) -> dict:
    """Canonical layout with every hostname moved next to its service."""
    data = copy.deepcopy(core.to_canonical(raw))
    data.pop("api_token", None)
    servers = data.get("servers") or {}
    by_service: dict[str, dict] = {}
    for server in servers.values():
        for key, svc in (server.get("services") or {}).items():
            svc.setdefault("hosts", [])
            by_service[str(key).lower()] = svc
    for host, key in (data.pop("host_service_map", None) or {}).items():
        svc = by_service.get(str(key).lower())
        if svc is not None and host not in svc["hosts"]:
            svc["hosts"].append(host)
    fwd = data.setdefault("forward_auth", {})
    fwd.setdefault("ignore_wake_paths", [])
    fwd.setdefault("ignore_wake_user_agents", [])
    return data


def _clean_for_file(data: dict) -> dict:
    """Drop empty/default values so the written YAML stays readable."""
    out: dict[str, Any] = {"servers": {}}
    for skey, s in (data.get("servers") or {}).items():
        server = {k: v for k, v in s.items() if k != "services" and v not in (None, "")}
        for k, default in core.SERVER_DEFAULTS.items():
            if k in server and str(server[k]) == str(default):
                server.pop(k)
        services = {}
        for vkey, v in (s.get("services") or {}).items():
            svc = {"name": v.get("name") or vkey, "port": int(v["port"])}
            hosts = [str(h).strip().lower() for h in v.get("hosts") or [] if str(h).strip()]
            if hosts:
                svc["hosts"] = hosts
            services[vkey] = svc
        server["services"] = services
        out["servers"][skey] = server
    fwd = data.get("forward_auth") or {}
    out["forward_auth"] = {
        "ignore_wake_paths": [p for p in fwd.get("ignore_wake_paths") or [] if str(p).strip()],
        "ignore_wake_user_agents": [u for u in fwd.get("ignore_wake_user_agents") or [] if str(u).strip()],
    }
    return out


def write_config(path: Path, data: dict, previous_raw: dict) -> None:
    data = _clean_for_file(data)
    if previous_raw.get("api_token"):
        data["api_token"] = previous_raw["api_token"]
    text = ("# wake-on-demand config – written by the dashboard.\n"
            "# See config.example.yaml for all options.\n\n"
            + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False))
    try:
        Path(str(path) + ".bak").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    except OSError:
        pass  # a backup is nice to have, not required (e.g. single-file mounts)
    # Written in place (no rename) so single-file Docker bind mounts keep working.
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


# --------------------------------------------------------------------------- #
# Blueprint
# --------------------------------------------------------------------------- #
def register_dashboard(app: Flask, *, password: str | None) -> None:
    bp = Blueprint("dashboard", __name__)
    state: core.State = app.config["STATE"]
    events = app.config["EVENTS"]
    logs = app.config["LOGS"]
    failures: dict[str, list[float]] = {}
    fail_lock = threading.Lock()
    pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="probe")

    if password:
        app.secret_key = hashlib.sha256(b"wake-on-demand-session:" + password.encode()).digest()
        app.config.update(
            SESSION_COOKIE_NAME="wod_session",
            SESSION_COOKIE_HTTPONLY=True,
            SESSION_COOKIE_SAMESITE="Strict",
            SESSION_COOKIE_SECURE=os.environ.get("DASHBOARD_COOKIE_SECURE", "").lower() in ("1", "true", "yes"),
            PERMANENT_SESSION_LIFETIME=7 * 86400,
        )

    def err(code: int, message: str):
        return jsonify(ok=False, error=message), code

    @bp.before_request
    def guard():
        if request.endpoint in ("dashboard.index", "dashboard.asset"):
            return None
        if not password:
            return err(503, "Dashboard disabled – set DASHBOARD_PASSWORD to enable it.")
        if request.method not in ("GET", "HEAD") and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return err(403, "Missing request header")
        if request.endpoint in ("dashboard.login", "dashboard.session_info"):
            return None
        if not session.get("auth"):
            return err(401, "Login required")
        return None

    # -- pages -------------------------------------------------------------- #
    @bp.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html", max_age=0)

    @bp.get("/assets/<path:name>")
    def asset(name: str):
        return send_from_directory(STATIC_DIR, name, max_age=300)

    # -- auth --------------------------------------------------------------- #
    @bp.get("/api/session")
    def session_info():
        return jsonify(ok=True, authenticated=bool(session.get("auth")), enabled=bool(password))

    @bp.post("/api/login")
    def login():
        ip = request.remote_addr or "?"
        now = time.time()
        with fail_lock:
            recent = [t for t in failures.get(ip, []) if now - t < LOGIN_WINDOW]
            failures[ip] = recent
            if len(recent) >= LOGIN_MAX_FAILURES:
                return err(429, "Too many attempts – try again in a few minutes.")
        supplied = str((request.get_json(silent=True) or {}).get("password", ""))
        if hmac.compare_digest(supplied.encode(), password.encode()):
            session.clear()
            session["auth"] = True
            session.permanent = True
            LOG.info("Dashboard login from %s", ip)
            return jsonify(ok=True)
        with fail_lock:
            failures.setdefault(ip, []).append(now)
        LOG.warning("Failed dashboard login from %s", ip)
        time.sleep(0.5)
        return err(401, "Wrong password")

    @bp.post("/api/logout")
    def logout():
        session.clear()
        return jsonify(ok=True)

    # -- status ------------------------------------------------------------- #
    @bp.get("/api/overview")
    def overview():
        cfg, wakers = state.snapshot()
        probes = {
            key: pool.submit(wakers[svc.server].port_open, svc.port, 0.5)
            for key, svc in cfg.services.items()
        }
        hosts: dict[str, list[str]] = {}
        for host, key in cfg.host_service_map.items():
            hosts.setdefault(key, []).append(host)
        servers = []
        for skey, server in cfg.servers.items():
            w = wakers[skey]
            services = [
                {"key": k, "name": s.name, "port": s.port, "hosts": sorted(hosts.get(k, [])),
                 "reachable": probes[k].result()}
                for k, s in cfg.services.items() if s.server == skey
            ]
            servers.append({
                "key": skey, "name": server.name, "ip": server.ip, "mac": server.mac,
                "awake": any(s["reachable"] for s in services),
                "waiting": w.waiting,
                "cooldown_left": round(w.cooldown_left),
                "timeout": server.timeout,
                "last_wake": events.last_wake(skey),
                "services": services,
            })
        return jsonify(ok=True, servers=servers, stats=events.stats(),
                       history_persistent=events.persistent,
                       config_writable=_config_writable())

    @bp.get("/api/events")
    def list_events():
        args = request.args
        return jsonify(ok=True, events=events.recent(
            kind=args.get("kind") or None, service=args.get("service") or None,
            limit=args.get("limit", 100, type=int), before_id=args.get("before", type=int)))

    @bp.get("/api/logs")
    def list_logs():
        return jsonify(ok=True, lines=logs.since(request.args.get("after", 0, type=int)))

    @bp.post("/api/wake/<service_key>")
    def wake(service_key: str):
        cfg = state.cfg
        svc = cfg.services.get(service_key.lower())
        if not svc:
            return err(404, "Unknown service")
        waker = state.waker_for(svc)
        LOG.info("Dashboard wake for %s", svc.name)

        def run():
            ok, elapsed, _, event_id = waker.wake_and_wait(
                svc, on_wake=lambda: events.start_wake(svc, source="dashboard",
                                                       client=request_ip))
            events.finish_wake(event_id, ok, elapsed)

        request_ip = request.remote_addr or ""
        threading.Thread(target=run, daemon=True, name=f"wake-{svc.key}").start()
        return jsonify(ok=True), 202

    # -- config ------------------------------------------------------------- #
    def _config_writable() -> bool:
        path = state.config_path
        return bool(path and path.exists() and os.access(path, os.W_OK))

    def _read_raw() -> dict:
        if not state.config_path:
            raise core.ConfigError("No config file (started with an in-memory config).")
        return core.read_raw_config(state.config_path)

    def _save(data: dict, detail: str):
        if not _config_writable():
            return err(409, "The config file is read-only. Mount it writable (without :ro) "
                            "to edit it here.")
        previous = _read_raw()
        try:
            cfg = core.parse_config(_clean_for_file(data) | (
                {"api_token": previous["api_token"]} if previous.get("api_token") else {}),
                env_token=os.environ.get("WAKE_API_TOKEN"))
        except (core.ConfigError, KeyError, TypeError, ValueError, AttributeError) as e:
            return err(400, str(e) if isinstance(e, core.ConfigError) else f"Invalid config: {e}")
        write_config(state.config_path, data, previous)
        state.apply(cfg)
        events.record_config(detail)
        LOG.info("Config updated from dashboard (%s): %d server(s), %d service(s)",
                 detail, len(cfg.servers), len(cfg.services))
        return jsonify(ok=True, config=config_for_editing(_read_raw()))

    @bp.get("/api/config")
    def get_config():
        try:
            raw = _read_raw()
            data = config_for_editing(raw)
        except core.ConfigError as e:
            return err(500, str(e))
        return jsonify(ok=True, config=data, writable=_config_writable(),
                       path=str(state.config_path), defaults=core.SERVER_DEFAULTS,
                       api_token_set=bool(state.cfg.api_token))

    @bp.put("/api/config")
    def put_config():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return err(400, "Expected a JSON object")
        return _save(data, "settings")

    @bp.post("/api/ignore")
    def add_ignore():
        body = request.get_json(silent=True) or {}
        kind, value = body.get("type"), str(body.get("value", "")).strip().lower()
        if kind not in ("path", "user_agent") or not value:
            return err(400, "type must be 'path' or 'user_agent' and value non-empty")
        if kind == "path":
            value = value.split("?", 1)[0]
            if not value.startswith("/"):
                return err(400, "Path rules must start with /")
        try:
            data = config_for_editing(_read_raw())
        except core.ConfigError as e:
            return err(500, str(e))
        lst = data["forward_auth"]["ignore_wake_paths" if kind == "path" else "ignore_wake_user_agents"]
        if value not in lst:
            lst.append(value)
        return _save(data, f"ignore {kind} {value}")

    @bp.errorhandler(404)
    def not_found(_e):
        return err(404, "Not found")

    app.register_blueprint(bp)
