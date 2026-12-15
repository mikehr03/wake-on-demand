"""Web dashboard: status, wake history, live logs and a config editor.

Enabled when ``DASHBOARD_PASSWORD`` is set. With ``DASHBOARD_PORT`` it listens
on its own port, so the forward-auth port can be exposed to a DMZ proxy while the
dashboard stays internal.
"""

from __future__ import annotations

import copy
import csv
import difflib
import hashlib
import io
import hmac
import ipaddress
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import urllib.error
import urllib.request

import yaml
from flask import Blueprint, Flask, Response, jsonify, request, send_from_directory, session

import app as core
import history
import notify
import power

LOG = logging.getLogger("wake-on-demand")
STATIC_DIR = Path(__file__).resolve().parent / "static"
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "wake-dashboard"
LOGIN_WINDOW = 300
LOGIN_MAX_FAILURES = 5


# --------------------------------------------------------------------------- #
# Config file helpers
# --------------------------------------------------------------------------- #
MASK = "********"


def _as_list(value: Any) -> list[str]:
    if value in (None, "", False):
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [x.strip() for x in re.split(r"[;\n]", str(value)) if x.strip()]


def config_for_editing(raw: dict) -> dict:
    """Canonical layout with every hostname moved next to its service."""
    data = copy.deepcopy(core.to_canonical(raw))
    data.pop("api_token", None)
    servers = data.get("servers") or {}
    by_service: dict[str, dict] = {}
    for server in servers.values():
        server["quiet_hours"] = _as_list(server.get("quiet_hours"))
        server["wake_schedule"] = _as_list(server.get("wake_schedule"))
        deps = server.get("depends_on") or []
        server["depends_on"] = _as_list(deps) if not isinstance(deps, str) else [d for d in re.split(r"[,\s]+", deps) if d]
        server.setdefault("wake_method", "wol")
        server["ha_wake"] = dict(server.get("ha_wake") or {})
        server["sleep"] = dict(server.get("sleep") or {})
        server["auto_sleep"] = dict(server.get("auto_sleep") or {})
        server["backup_windows"] = _as_list(server.get("backup_windows"))
        cal = server.get("calendar") or {}
        if isinstance(cal, str):
            cal = {"entity_id": cal}
        server["calendar"] = {"entity_id": cal.get("entity_id", ""), "before_minutes": cal.get("before_minutes", 10),
                              "match": cal.get("match", "")}
        relay = server.get("wake_relay") or {}
        if isinstance(relay, str):
            relay = {"url": relay}
        server["wake_relay"] = {"url": relay.get("url", ""), "token": MASK if relay.get("token") else ""}
        checks = []
        for c in server.get("busy_checks") or []:
            if isinstance(c, dict):
                c = dict(c)
                if c.get("api_key"):
                    c["api_key"] = MASK
                checks.append(c)
        server["busy_checks"] = checks
        server.setdefault("power_sensor", "")
        server.setdefault("awake_above_watts", 0)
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
    fwd.setdefault("waiting_page", True)
    data["proxies"] = dict(data.get("proxies") or {})
    n = dict(data.get("notifications") or {})
    for ev in notify.EVENTS:
        n.setdefault(f"on_{ev}", ev in notify.DEFAULT_ON)
    n.setdefault("language", "en")
    n["targets"] = [dict(t) for t in n.get("targets") or []]
    data["notifications"] = n
    ha = dict(data.get("homeassistant") or {})
    if ha.get("token"):
        ha["token"] = MASK
    data["homeassistant"] = {"url": ha.get("url", ""), "token": ha.get("token", "")}
    mq = dict(data.get("mqtt") or {})
    if mq.get("password"):
        mq["password"] = MASK
    mq.setdefault("enabled", bool(mq.get("host")))
    data["mqtt"] = mq
    hist = dict(data.get("history") or {})
    hist.setdefault("retention_days", history.RETENTION_DAYS)
    hist.setdefault("max_size_mb", 0)
    data["history"] = hist
    energy = dict(data.get("energy") or {})
    data["energy"] = {"price_per_kwh": energy.get("price_per_kwh", 0), "currency": energy.get("currency", "€")}
    pres = dict(data.get("presence") or {})
    data["presence"] = {"entities": _as_list(pres.get("entities")) if not isinstance(pres.get("entities"), str)
                        else [e for e in re.split(r"[,\s]+", pres["entities"]) if e],
                        "away_idle_minutes": pres.get("away_idle_minutes", 0),
                        "wake_on_arrival": _as_list(pres.get("wake_on_arrival"))
                        if not isinstance(pres.get("wake_on_arrival"), str)
                        else [e for e in re.split(r"[,\s]+", pres["wake_on_arrival"]) if e]}
    rep = dict(data.get("reports") or {})
    data["reports"] = {"weekly": bool(rep.get("weekly")), "monthly": bool(rep.get("monthly")),
                       "time": str(rep.get("time") or "08:00"), "weekday": str(rep.get("weekday") or "mon")}
    data["boot_warning"] = {"factor": (data.get("boot_warning") or {}).get("factor", 0)}
    return data


def _restore_secrets(data: dict, previous: dict) -> dict:
    """Masked secrets from the form are replaced with the values on disk."""
    data = copy.deepcopy(data)
    for section, key in (("homeassistant", "token"), ("mqtt", "password")):
        sec = data.get(section)
        if isinstance(sec, dict) and sec.get(key) == MASK:
            sec[key] = (previous.get(section) or {}).get(key, "")
    old_servers = core.to_canonical(previous).get("servers") or {} if previous else {}
    for skey, server in (data.get("servers") or {}).items():
        if not isinstance(server, dict):
            continue
        old = old_servers.get(skey) or {}
        relay = server.get("wake_relay")
        if isinstance(relay, dict) and relay.get("token") == MASK:
            old_relay = old.get("wake_relay") if isinstance(old.get("wake_relay"), dict) else {}
            relay["token"] = old_relay.get("token", "")
        old_checks = [c for c in old.get("busy_checks") or [] if isinstance(c, dict)]
        for i, c in enumerate(server.get("busy_checks") or []):
            if isinstance(c, dict) and c.get("api_key") == MASK:
                # Same position and type first, else the first stored key of that type.
                same = old_checks[i] if i < len(old_checks) and old_checks[i].get("type") == c.get("type") else None
                same = same or next((o for o in old_checks if o.get("type") == c.get("type") and o.get("api_key")), {})
                c["api_key"] = same.get("api_key", "")
    return data


def _clean_server(s: dict) -> dict:
    server: dict[str, Any] = {}
    for k, v in s.items():
        if k == "services" or v in (None, "", [], {}):
            continue
        server[k] = v
    for k, default in core.SERVER_DEFAULTS.items():
        if k in server and str(server[k]) == str(default):
            server.pop(k)
    quiet = _as_list(server.pop("quiet_hours", None))
    if quiet:
        server["quiet_hours"] = quiet[0] if len(quiet) == 1 else quiet
    schedule = _as_list(server.pop("wake_schedule", None))
    if schedule:
        server["wake_schedule"] = schedule
    deps = server.pop("depends_on", None)
    deps = [d for d in re.split(r"[,\s]+", deps) if d] if isinstance(deps, str) else _as_list(deps)
    if deps:
        server["depends_on"] = deps
    if server.get("wake_method") in (None, "", "wol"):
        server.pop("wake_method", None)
    ha_wake = {k: v for k, v in (server.pop("ha_wake", None) or {}).items() if v not in (None, "")}
    if ha_wake.get("service"):
        server["ha_wake"] = ha_wake
    sleep = {k: v for k, v in (server.pop("sleep", None) or {}).items() if v not in (None, "")}
    if sleep.get("method"):
        server["sleep"] = sleep
    auto = server.pop("auto_sleep", None) or {}
    if isinstance(auto, dict) and float(auto.get("idle_minutes") or 0) > 0:
        server["auto_sleep"] = {"idle_minutes": auto["idle_minutes"]}
    if not float(server.get("awake_warning_hours") or 0):
        server.pop("awake_warning_hours", None)
    if not float(server.get("awake_above_watts") or 0):
        server.pop("awake_above_watts", None)
    backups = _as_list(server.pop("backup_windows", None))
    if backups:
        server["backup_windows"] = backups
    cal = server.pop("calendar", None) or {}
    if isinstance(cal, dict) and str(cal.get("entity_id") or "").strip():
        clean = {"entity_id": str(cal["entity_id"]).strip()}
        if cal.get("before_minutes") not in (None, "") and float(cal["before_minutes"]) != 10:
            clean["before_minutes"] = cal["before_minutes"]
        if str(cal.get("match") or "").strip():
            clean["match"] = str(cal["match"]).strip()
        server["calendar"] = clean
    relay = server.pop("wake_relay", None) or {}
    if isinstance(relay, dict) and str(relay.get("url") or "").strip():
        server["wake_relay"] = {k: v for k, v in relay.items() if v not in (None, "")}
    checks = []
    for c in server.pop("busy_checks", None) or []:
        if isinstance(c, dict) and c.get("type"):
            keep = {"jellyfin": ("url", "api_key", "include_paused"), "command": ("command",),
                    "homeassistant": ("entity_id", "state")}.get(c["type"], ())
            item = {"type": c["type"], **{k: c[k] for k in keep if c.get(k) not in (None, "")}}
            if item.get("include_paused") is True:
                item.pop("include_paused")
            checks.append(item)
    if checks:
        server["busy_checks"] = checks
    return server


def _clean_for_file(data: dict) -> dict:
    """Drop empty/default values so the written YAML stays readable."""
    out: dict[str, Any] = {"servers": {}}
    for skey, s in (data.get("servers") or {}).items():
        server = _clean_server(s)
        services = {}
        for vkey, v in (s.get("services") or {}).items():
            svc = {"name": v.get("name") or vkey, "port": int(v["port"])}
            hosts = [str(h).strip().lower() for h in v.get("hosts") or [] if str(h).strip()]
            if hosts:
                svc["hosts"] = hosts
            if str(v.get("health_path") or "").strip():
                svc["health_path"] = str(v["health_path"]).strip()
                if v.get("health_https"):
                    svc["health_https"] = True
            services[vkey] = svc
        server["services"] = services
        out["servers"][skey] = server
    fwd = data.get("forward_auth") or {}
    out["forward_auth"] = {
        "ignore_wake_paths": [p for p in fwd.get("ignore_wake_paths") or [] if str(p).strip()],
        "ignore_wake_user_agents": [u for u in fwd.get("ignore_wake_user_agents") or [] if str(u).strip()],
    }
    if fwd.get("waiting_page", True) is False:
        out["forward_auth"]["waiting_page"] = False
    proxies = {str(k).strip(): str(v).strip() for k, v in (data.get("proxies") or {}).items() if str(k).strip()}
    if proxies:
        out["proxies"] = proxies
    n = data.get("notifications") or {}
    targets = [{k: v for k, v in t.items() if v not in (None, "")} for t in n.get("targets") or []
               if str(t.get("url", "")).strip()]
    if targets:
        out["notifications"] = {
            **{f"on_{ev}": bool(n.get(f"on_{ev}", ev in notify.DEFAULT_ON)) for ev in notify.EVENTS},
            "language": n.get("language") or "en",
            "targets": targets,
        }
    ha = data.get("homeassistant") or {}
    if str(ha.get("url") or "").strip():
        out["homeassistant"] = {"url": str(ha["url"]).strip(), "token": str(ha.get("token") or "")}
    mq = data.get("mqtt") or {}
    if str(mq.get("host") or "").strip():
        clean = {"enabled": bool(mq.get("enabled", True)), "host": str(mq["host"]).strip()}
        for k, default in (("port", None), ("username", ""), ("password", ""), ("tls", False),
                           ("discovery_prefix", "homeassistant"), ("base_topic", "wake-on-demand")):
            v = mq.get(k)
            if v not in (None, "", default):
                clean[k] = v
        out["mqtt"] = clean
    hist = data.get("history") or {}
    hist_out = {}
    if hist.get("retention_days") not in (None, "") and float(hist["retention_days"]) != history.RETENTION_DAYS:
        hist_out["retention_days"] = hist["retention_days"]
    if float(hist.get("max_size_mb") or 0):
        hist_out["max_size_mb"] = hist["max_size_mb"]
    if hist_out:
        out["history"] = hist_out
    energy = data.get("energy") or {}
    if float(energy.get("price_per_kwh") or 0):
        out["energy"] = {"price_per_kwh": float(energy["price_per_kwh"]),
                         "currency": str(energy.get("currency") or "€")}
    pres = data.get("presence") or {}
    ents = _as_list(pres.get("entities"))
    if ents:
        out["presence"] = {"entities": ents}
        if float(pres.get("away_idle_minutes") or 0):
            out["presence"]["away_idle_minutes"] = float(pres["away_idle_minutes"])
        arrive = _as_list(pres.get("wake_on_arrival"))
        if arrive:
            out["presence"]["wake_on_arrival"] = arrive
    rep = data.get("reports") or {}
    if rep.get("weekly") or rep.get("monthly"):
        out["reports"] = {"weekly": bool(rep.get("weekly")), "monthly": bool(rep.get("monthly")),
                          "time": str(rep.get("time") or "08:00"), "weekday": str(rep.get("weekday") or "mon")}
    factor = float((data.get("boot_warning") or {}).get("factor") or 0)
    if factor:
        out["boot_warning"] = {"factor": factor}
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


_SECRET_RE = re.compile(r"(?m)^(\s*(?:-\s+)?(api_token|token|password|api_key):[ \t]*)(\S.*)$")


def mask_token(text: str) -> str:
    """Hide api_token, tokens and passwords in the YAML view."""
    def repl(m: re.Match) -> str:
        if m.group(3).strip() in ('""', "''"):
            return m.group(0)
        return m.group(1) + f'"{MASK}"'
    return _SECRET_RE.sub(repl, text)


def unmask_secrets(text: str, previous_text: str) -> str:
    """Put the real values back for every masked line, matched by key and order."""
    stored: dict[str, list[str]] = {}
    for m in _SECRET_RE.finditer(previous_text):
        stored.setdefault(m.group(2), []).append(m.group(3))
    used: dict[str, int] = {}

    def repl(m: re.Match) -> str:
        if m.group(3).strip().strip("\"'") != MASK:
            return m.group(0)
        key = m.group(2)
        i = used.get(key, 0)
        values = stored.get(key, [])
        if i >= len(values):
            raise ValueError(f"{key} is masked but no stored value was found – set a value")
        used[key] = i + 1
        return m.group(1) + values[i]
    return _SECRET_RE.sub(repl, text)


# --------------------------------------------------------------------------- #
# Blueprint
# --------------------------------------------------------------------------- #
class SSO:
    """Login through Authelia / Authentik (trusted header from the reverse proxy).

    DASHBOARD_AUTH_HEADER      header with the user name, e.g. Remote-User (Authelia)
                               or X-authentik-username (Authentik)
    DASHBOARD_TRUSTED_PROXIES  IPs/networks of the proxy that sets it (required)
    DASHBOARD_ALLOWED_USERS    optional, comma separated
    DASHBOARD_ALLOWED_GROUPS   optional, comma separated; groups come from
                               DASHBOARD_GROUPS_HEADER (Remote-Groups / X-authentik-groups)
    DASHBOARD_LOGOUT_URL       optional, where "Sign out" leads
    DASHBOARD_ADMIN_GROUPS     optional, comma separated: only these groups may change
                               settings. Everyone else who may log in gets the "user"
                               role (view, wake, keep awake, sleep). Password login = admin.
    """

    def __init__(self, env: Any = None) -> None:
        env = os.environ if env is None else env
        split = lambda v: [x.strip() for x in re.split(r"[,\s]+", v or "") if x.strip()]  # noqa: E731
        self.header = (env.get("DASHBOARD_AUTH_HEADER") or "").strip()
        self.groups_header = (env.get("DASHBOARD_GROUPS_HEADER") or "").strip()
        self.users = {u.lower() for u in split(env.get("DASHBOARD_ALLOWED_USERS"))}
        self.groups = {g.lower() for g in split(env.get("DASHBOARD_ALLOWED_GROUPS"))}
        self.logout_url = (env.get("DASHBOARD_LOGOUT_URL") or "").strip()
        self.admin_groups = {g.lower() for g in split(env.get("DASHBOARD_ADMIN_GROUPS"))}
        self.proxies = []
        for p in split(env.get("DASHBOARD_TRUSTED_PROXIES")):
            try:
                self.proxies.append(ipaddress.ip_network(p, strict=False))
            except ValueError:
                LOG.warning("DASHBOARD_TRUSTED_PROXIES: ignoring invalid entry %r", p)
        if (self.groups or self.admin_groups) and not self.groups_header:
            self.groups_header = "Remote-Groups"
        if self.header and not self.proxies:
            LOG.warning("DASHBOARD_AUTH_HEADER is set but DASHBOARD_TRUSTED_PROXIES is empty – "
                        "SSO login stays off (anyone could send that header)")

    @property
    def enabled(self) -> bool:
        return bool(self.header and self.proxies)

    def user(self, req: Any) -> str | None:
        if not self.enabled:
            return None
        try:
            addr = ipaddress.ip_address((req.remote_addr or "").split("%")[0])
        except ValueError:
            return None
        if not any(addr in net for net in self.proxies):
            return None
        user = (req.headers.get(self.header) or "").strip()
        if not user:
            return None
        if self.users and user.lower() not in self.users:
            return None
        if self.groups and not self._groups(req) & (self.groups | self.admin_groups):
            return None
        return user

    def _groups(self, req: Any) -> set[str]:
        return {g.strip().lower() for g in re.split(r"[,|]", req.headers.get(self.groups_header) or "") if g.strip()}

    def role(self, req: Any) -> str:
        """admin or user, for a request that sso.user() accepted."""
        if not self.admin_groups:
            return "admin"
        return "admin" if self._groups(req) & self.admin_groups else "user"


def register_dashboard(app: Flask, *, password: str | None) -> None:
    bp = Blueprint("dashboard", __name__)
    state: core.State = app.config["STATE"]
    events = app.config["EVENTS"]
    logs = app.config["LOGS"]
    failures: dict[str, list[float]] = {}
    fail_lock = threading.Lock()
    pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="probe")
    sso = SSO()
    app.config["SSO"] = sso

    if password or sso.enabled:
        secret = password.encode() if password else os.urandom(32)
        app.secret_key = hashlib.sha256(b"wake-on-demand-session:" + secret).digest()
        app.config.update(
            SESSION_COOKIE_NAME="wod_session",
            SESSION_COOKIE_HTTPONLY=True,
            SESSION_COOKIE_SAMESITE="Strict",
            SESSION_COOKIE_SECURE=os.environ.get("DASHBOARD_COOKIE_SECURE", "").lower() in ("1", "true", "yes"),
            PERMANENT_SESSION_LIFETIME=7 * 86400,
        )

    def err(code: int, message: str):
        return jsonify(ok=False, error=message), code

    def automation():
        return app.config["AUTOMATION"]

    # Endpoints only the admin role may use (settings, tests, history and raw data with client IPs).
    admin_only = {"get_config", "put_config", "get_raw", "put_raw", "test_server", "test_notify",
                  "test_homeassistant", "test_mqtt", "add_ignore", "history_clear", "history_info",
                  "list_events", "list_logs", "config_versions", "config_version", "config_restore",
                  "export_events", "export_daily", "report_now", "set_switch"}

    def role() -> str:
        if session.get("auth"):
            return "admin"
        return sso.role(request) if sso.user(request) else "admin"

    @bp.before_request
    def guard():
        if request.endpoint in ("dashboard.index", "dashboard.asset", "dashboard.manifest",
                                "dashboard.service_worker"):
            return None
        if not password and not sso.enabled:
            return err(503, "Dashboard disabled – set DASHBOARD_PASSWORD to enable it.")
        if request.method not in ("GET", "HEAD") and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return err(403, "Missing request header")
        if request.endpoint in ("dashboard.login", "dashboard.session_info"):
            return None
        if not session.get("auth") and not sso.user(request):
            return err(401, "Login required")
        if (request.endpoint or "").split(".")[-1] in admin_only and role() != "admin":
            return err(403, "Only admins can do this")
        return None

    # -- pages -------------------------------------------------------------- #
    @bp.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html", max_age=0)

    @bp.get("/assets/<path:name>")
    def asset(name: str):
        return send_from_directory(STATIC_DIR, name, max_age=300)

    # Installable app (PWA). The service worker must live at the root to control it.
    @bp.get("/manifest.webmanifest")
    def manifest():
        resp = send_from_directory(STATIC_DIR, "manifest.webmanifest", max_age=3600)
        resp.mimetype = "application/manifest+json"
        return resp

    @bp.get("/sw.js")
    def service_worker():
        resp = send_from_directory(STATIC_DIR, "sw.js", max_age=0)
        resp.mimetype = "text/javascript"
        resp.headers["Service-Worker-Allowed"] = "/"
        return resp

    # -- auth --------------------------------------------------------------- #
    @bp.get("/api/session")
    def session_info():
        user = sso.user(request)
        return jsonify(ok=True, authenticated=bool(session.get("auth") or user),
                       enabled=bool(password or sso.enabled), password=bool(password),
                       sso=bool(user), user=user or "", logout_url=sso.logout_url if user else "",
                       role=role() if (session.get("auth") or user) else "")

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
        if not password:
            return err(401, "Password login is off – sign in through your SSO portal.")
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
        auto = automation()
        probes = {
            key: pool.submit(wakers[svc.server].service_up, svc, 0.5)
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
                 "health_path": s.health_path, "reachable": probes[k].result()}
                for k, s in cfg.services.items() if s.server == skey
            ]
            info = auto.server_info(skey)
            servers.append({
                "key": skey, "name": server.name, "ip": server.ip, "mac": server.mac,
                "awake": any(s["reachable"] for s in services),
                "waiting": w.waiting or len(w._background),
                "cooldown_left": round(w.cooldown_left),
                "timeout": server.timeout,
                "quiet_hours": core.format_quiet_hours(server.quiet_hours),
                "in_quiet_hours": state.quiet_now(server),
                "last_wake": events.last_wake(skey),
                "services": services,
                "wake_method": server.wake_method,
                "can_sleep": bool(server.sleep),
                "sleep_method": server.sleep.method if server.sleep else "",
                "auto_sleep_minutes": server.auto_sleep_minutes,
                "wake_schedule": [str(p) for p in server.wake_schedule],
                "awake_warning_hours": server.awake_warning_hours,
                "depends_on": [cfg.servers[d].name for d in server.depends_on],
                "needed_by": [cfg.servers[d].name for d in cfg.dependents_of(skey)],
                **info,
            })
        mq = auto.mqtt
        return jsonify(ok=True, servers=servers, stats=events.stats(), role=role(),
                       presence=None if not cfg.presence else {"home": auto.home, "who": auto.home_names},
                       energy={"price_per_kwh": cfg.price_per_kwh, "currency": cfg.currency},
                       history_persistent=events.persistent,
                       config_writable=_config_writable(),
                       mqtt={"enabled": bool(cfg.mqtt and cfg.mqtt.enabled),
                             "connected": bool(mq and mq.connected)})

    def _server_or_404(key: str):
        server = state.cfg.servers.get(key.lower())
        if not server:
            return None, err(404, "Unknown server")
        return server, None

    @bp.post("/api/server/<key>/sleep")
    def sleep_now(key: str):
        server, e = _server_or_404(key)
        if e:
            return e
        if not server.sleep:
            return err(400, "No sleep method configured for this server")
        ok, message = state.sleep_server(server.key, source="dashboard")
        if not ok:
            return err(502, message)
        return jsonify(ok=True)

    @bp.post("/api/server/<key>/keep-awake")
    def keep_awake(key: str):
        server, e = _server_or_404(key)
        if e:
            return e
        try:
            hours = float((request.get_json(silent=True) or {}).get("hours", 1))
        except (TypeError, ValueError):
            return err(400, "hours must be a number")
        until = 0.0 if hours == 0 else time.time() + (hours if hours > 0 else 24 * 365 * 10) * 3600
        state.runtime.set_keep_awake(server.key, until)
        LOG.info("Dashboard: keep %s awake %s", server.name,
                 "off" if not until else ("until switched off" if hours < 0 else f"for {hours:g} h"))
        if hours and not automation().up.get(server.key):
            state.note_activity(server.key)
            state.wake_server(server.key, source="dashboard", client=request.remote_addr or "")
        return jsonify(ok=True, keep_awake_until=until or None)

    @bp.post("/api/server/<key>/switch")
    def set_switch(key: str):
        server, e = _server_or_404(key)
        if e:
            return e
        body = request.get_json(silent=True) or {}
        flag = str(body.get("flag", ""))
        if flag not in core.Runtime.FLAGS:
            return err(400, "flag must be one of " + ", ".join(core.Runtime.FLAGS))
        state.runtime.set_enabled(server.key, flag, bool(body.get("enabled")))
        LOG.info("Dashboard: %s for %s %s", flag, server.name, "on" if body.get("enabled") else "off")
        if automation().mqtt:
            automation().mqtt.publish_server(server.key)
        return jsonify(ok=True)

    @bp.get("/api/charts")
    def charts():
        data = events.charts(request.args.get("days", 30, type=int))
        names = {k: s.name for k, s in state.cfg.servers.items()}
        data["names"] = {k: names.get(k, k) for k in set(data["servers"]) | set(data["energy"])}
        data["price_per_kwh"], data["currency"] = state.cfg.price_per_kwh, state.cfg.currency
        if role() != "admin":   # client IPs are for admins
            data["clients"] = [{**c, "client": "", "user_agent": ""} for c in data["clients"]]
        return jsonify(ok=True, **data)

    # -- export ------------------------------------------------------------- #
    def _csv(name: str, header: list[str], rows: list) -> Response:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(header)
        for r in rows:
            w.writerow(["" if v is None else v for v in r])
        return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @bp.get("/api/export/events.csv")
    def export_events():
        days = max(1, min(request.args.get("days", 90, type=int), 3660))
        rows = [[time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r[1])), *r] for r in events.export_events(days)]
        return _csv(f"wake-events-{time.strftime('%Y%m%d')}.csv", ["time", *history.COLUMNS], rows)

    @bp.get("/api/export/daily.csv")
    def export_daily():
        rows = events.export_daily()
        price = state.cfg.price_per_kwh
        out = [[*r, round((r[8] or 0) * price, 2) if price else None] for r in rows]
        return _csv(f"wake-daily-{time.strftime('%Y%m%d')}.csv",
                    ["day", "server", "wakes_ok", "wakes_timeout", "boot_avg_s", "awake_h", "sleeps", "suppressed",
                     "kwh", "cost"], out)

    @bp.post("/api/report")
    def report_now():
        period = (request.get_json(silent=True) or {}).get("period", "week")
        days = 7 if period == "week" else 30
        from automation import build_report
        lang = (request.get_json(silent=True) or {}).get("lang")
        rep = build_report(state, period, days, lang=lang) if not (request.get_json(silent=True) or {}).get("send") \
            else automation().send_report(period, days)
        return jsonify(ok=True, **rep)

    @bp.get("/api/history/info")
    def history_info():
        return jsonify(ok=True, **events.info())

    @bp.post("/api/history/clear")
    def history_clear():
        kind = (request.get_json(silent=True) or {}).get("kind") or None
        if kind not in (None, "wake", "suppressed", "rejected", "config", "sleep", "power", "warning"):
            return err(400, "Unknown event type")
        n = events.clear(kind)
        LOG.info("Dashboard: history cleared (%s, %d rows)", kind or "all", n)
        return jsonify(ok=True, removed=n, **events.info())

    @bp.get("/api/events")
    def list_events():
        args = request.args
        cfg = state.cfg
        rows = events.recent(
            kind=args.get("kind") or None, service=args.get("service") or None,
            limit=args.get("limit", 100, type=int), before_id=args.get("before", type=int))
        for row in rows:
            row["proxy_name"] = cfg.proxy_name(row.get("proxy") or "")
        return jsonify(ok=True, events=rows)

    @bp.get("/api/logs")
    def list_logs():
        return jsonify(ok=True, lines=logs.since(request.args.get("after", 0, type=int)))

    @bp.post("/api/wake/<service_key>")
    def wake(service_key: str):
        cfg = state.cfg
        svc = cfg.services.get(service_key.lower())
        if not svc:
            return err(404, "Unknown service")
        LOG.info("Dashboard wake for %s", svc.name)

        state.note_activity(svc.server)
        state.wake_service(svc, source="dashboard", client=request.remote_addr or "", wait=False)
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
        data = _restore_secrets(data, previous)
        try:
            cfg = core.parse_config(_clean_for_file(data) | (
                {"api_token": previous["api_token"]} if previous.get("api_token") else {}),
                env_token=os.environ.get("WAKE_API_TOKEN"))
        except (core.ConfigError, KeyError, TypeError, ValueError, AttributeError) as e:
            return err(400, str(e) if isinstance(e, core.ConfigError) else f"Invalid config: {e}")
        _version_before()
        write_config(state.config_path, data, previous)
        _version_after(detail)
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

    @bp.get("/api/config/raw")
    def get_raw():
        if not state.config_path:
            return err(409, "No config file (started with an in-memory config).")
        text = state.config_path.read_text(encoding="utf-8")
        return jsonify(ok=True, yaml=mask_token(text), writable=_config_writable())

    @bp.put("/api/config/raw")
    def put_raw():
        if not _config_writable():
            return err(409, "The config file is read-only. Mount it writable (without :ro) to edit it here.")
        text = str((request.get_json(silent=True) or {}).get("yaml", ""))
        try:
            raw = yaml.safe_load(text)
        except yaml.YAMLError as e:
            return err(400, f"Invalid YAML: {e}")
        previous_text = state.config_path.read_text(encoding="utf-8")
        if MASK in text:
            try:
                text = unmask_secrets(text, previous_text)
                raw = yaml.safe_load(text)
            except (ValueError, yaml.YAMLError) as e:
                return err(400, str(e))
        try:
            cfg = core.parse_config(raw, env_token=os.environ.get("WAKE_API_TOKEN"))
        except core.ConfigError as e:
            return err(400, str(e))
        try:
            Path(str(state.config_path) + ".bak").write_text(previous_text, encoding="utf-8")
        except OSError:
            pass
        _version_before()
        with open(state.config_path, "w", encoding="utf-8") as fh:
            fh.write(text if text.endswith("\n") else text + "\n")
        _version_after("yaml")
        state.apply(cfg)
        events.record_config("yaml")
        LOG.info("Config updated from dashboard (YAML editor)")
        return jsonify(ok=True)

    # -- config history ---------------------------------------------------------- #
    def _current_text() -> str:
        try:
            return state.config_path.read_text(encoding="utf-8") if state.config_path else ""
        except OSError:
            return ""

    def _version_before() -> None:
        text = _current_text()
        if text:
            events.save_config_version(text, "before change")

    def _version_after(detail: str) -> None:
        text = _current_text()
        if text:
            events.save_config_version(text, detail)

    @bp.get("/api/config/versions")
    def config_versions():
        current = _current_text()
        versions = events.config_versions()
        if versions and current:
            latest = events.config_version(versions[0]["id"])
            versions[0]["current"] = latest == current
        return jsonify(ok=True, versions=versions)

    @bp.get("/api/config/versions/<int:vid>")
    def config_version(vid: int):
        text = events.config_version(vid)
        if text is None:
            return err(404, "Unknown version")
        current = mask_token(_current_text())
        old = mask_token(text)
        diff = "".join(difflib.unified_diff(old.splitlines(True), current.splitlines(True),
                                            fromfile=f"version {vid}", tofile="current", n=2))
        return jsonify(ok=True, yaml=old, diff=diff)

    @bp.post("/api/config/versions/<int:vid>/restore")
    def config_restore(vid: int):
        if not _config_writable():
            return err(409, "The config file is read-only. Mount it writable (without :ro) to edit it here.")
        text = events.config_version(vid)
        if text is None:
            return err(404, "Unknown version")
        try:
            cfg = core.parse_config(yaml.safe_load(text), env_token=os.environ.get("WAKE_API_TOKEN"))
        except (core.ConfigError, yaml.YAMLError) as e:
            return err(400, f"This version is not valid any more: {e}")
        _version_before()
        with open(state.config_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        _version_after(f"restored version {vid}")
        state.apply(cfg)
        events.record_config(f"restored version {vid}")
        LOG.info("Config restored to version %d from the dashboard", vid)
        return jsonify(ok=True)

    # -- tests -------------------------------------------------------------- #
    @bp.post("/api/test/server")
    def test_server():
        body = request.get_json(silent=True) or {}
        server = dict(body.get("server") or {})
        server.setdefault("services", {})
        if not server["services"]:
            server["services"] = {"_probe": {"port": 9}}  # parse_config needs one service
        try:
            cfg = core.parse_config({"servers": {"test": server}})
        except core.ConfigError as e:
            return err(400, str(e))
        waker = core.Waker(cfg.servers["test"])
        result: dict[str, Any] = {"ok": True}
        if body.get("send_packet", True):
            try:
                waker.send_magic_packets()
                result["packet"] = "sent"
                LOG.info("Test magic packet sent to %s (%s)", cfg.servers["test"].mac, cfg.servers["test"].broadcast)
            except OSError as e:
                result["packet"] = f"error: {e}"
        futures = {k: pool.submit(waker.service_up, s, 1.0)
                   for k, s in cfg.services.items() if k != "_probe"}
        result["services"] = [{"key": k, "port": cfg.services[k].port, "reachable": f.result()}
                              for k, f in futures.items()]
        return jsonify(result)

    @bp.post("/api/test/notify")
    def test_notify():
        body = request.get_json(silent=True) or {}
        try:
            ncfg = notify.parse_notifications(body.get("notifications"))
        except notify.NotifyError as e:
            return err(400, str(e))
        if not ncfg.targets:
            return err(400, "No notification target configured")
        results = notify.Notifier.test(ncfg)
        return jsonify(ok=all(r["ok"] for r in results), results=results)

    @bp.post("/api/test/homeassistant")
    def test_homeassistant():
        body = _restore_secrets(request.get_json(silent=True) or {}, _read_raw_or_empty())
        try:
            ha = power.parse_ha(body.get("homeassistant"), os.environ.get("HASS_TOKEN"))
        except power.PowerError as e:
            return err(400, str(e))
        if not ha.enabled:
            return err(400, "Enter the Home Assistant URL and a long-lived access token")
        try:
            req = urllib.request.Request(f"{ha.url}/api/", headers={"Authorization": f"Bearer {ha.token}"})
            with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310 - user-configured URL
                data = json.loads(resp.read(2048) or b"{}")
        except urllib.error.HTTPError as e:
            return err(502, "Token rejected (401)" if e.code == 401 else f"HTTP {e.code}")
        except (OSError, ValueError) as e:
            return err(502, f"Not reachable: {getattr(e, 'reason', e)}")
        return jsonify(ok=True, message=data.get("message", "ok"))

    @bp.post("/api/test/mqtt")
    def test_mqtt():
        body = _restore_secrets(request.get_json(silent=True) or {}, _read_raw_or_empty())
        import mqtt_ha
        try:
            mcfg = mqtt_ha.parse_mqtt({**(body.get("mqtt") or {}), "enabled": True},
                                      os.environ.get("MQTT_PASSWORD"))
        except mqtt_ha.MQTTError as e:
            return err(400, str(e))
        ok, message = mqtt_ha.test_connection(mcfg)
        return jsonify(ok=True, message=message) if ok else err(502, message)

    def _read_raw_or_empty() -> dict:
        try:
            return _read_raw()
        except core.ConfigError:
            return {}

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
