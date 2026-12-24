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
import queue
import re
import shutil
import socket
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
import passkey
import power
import smart as smart_mod
import tokens as tokens_mod
import updates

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


def _quiet_except_for_editing(value: Any) -> dict:
    if isinstance(value, (str, list, tuple)):
        value = {"proxies": value}
    value = value if isinstance(value, dict) else {}
    return {k: _as_list(value.get(k)) if not isinstance(value.get(k), str)
            else [x.strip() for x in re.split(r"[,\n]", value[k]) if x.strip()] for k in ("proxies", "clients")}


def _quiet_except_for_file(value: Any) -> dict | None:
    v = _quiet_except_for_editing(value)
    out = {k: v[k] for k in ("proxies", "clients") if v[k]}
    return out or None


def config_for_editing(raw: dict) -> dict:
    """Canonical layout with every hostname moved next to its service."""
    data = copy.deepcopy(core.to_canonical(raw))
    data.pop("api_token", None)
    data.pop("api_tokens", None)      # managed under Settings → API tokens, never sent to the form
    servers = data.get("servers") or {}
    by_service: dict[str, dict] = {}
    for server in servers.values():
        server["quiet_hours"] = _as_list(server.get("quiet_hours"))
        server["quiet_hours_except"] = _quiet_except_for_editing(server.get("quiet_hours_except"))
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
        pc = server.get("power_cycle") or {}
        if isinstance(pc, str):
            pc = {"entity_id": pc}
        server["power_cycle"] = {"entity_id": pc.get("entity_id", ""), "off_seconds": pc.get("off_seconds", 15),
                                 "max_per_day": pc.get("max_per_day", 1)}
        sm = server.get("smart")
        sm = {} if sm in (None, False) else ({} if sm is True else dict(sm))
        devs = sm.get("devices") or []
        server["smart"] = {"enabled": server.get("smart") not in (None, False, {}, ""),
                           "devices": [d for d in re.split(r"[,\s]+", devs) if d] if isinstance(devs, str) else _as_list(devs),
                           "sudo": bool(sm.get("sudo")), "min_hours": sm.get("min_hours", 12)}
        pr = server.get("predict")
        prd = {"prewake": True} if pr is True else (dict(pr) if isinstance(pr, dict) else {})
        server["predict"] = {"enabled": bool(prd) and bool(prd.get("enabled", True)),
                             "prewake": bool(prd.get("prewake", True)), "lead_minutes": prd.get("lead_minutes", 10),
                             "early_sleep_minutes": prd.get("early_sleep_minutes", 0),
                             "min_share": prd.get("min_share", 0.5), "weeks": prd.get("weeks", 6)}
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
    fwd.setdefault("wake_limit_per_day", 0)
    for k in ("waiting_page_title", "waiting_page_text", "waiting_page_logo"):
        fwd.setdefault(k, "")
    data["update_check"] = bool(data.get("update_check", False))
    prim = data.get("primary") or {}
    if isinstance(prim, str):
        prim = {"url": prim}
    data["primary"] = {"url": prim.get("url", ""), "token": MASK if prim.get("token") else "",
                       "name": prim.get("name", "")}
    dash = dict(data.get("dashboard") or {})
    groups = dash.get("group_servers") or {}
    dash["group_servers"] = {str(g): (_as_list(v) if not isinstance(v, str) else [k for k in re.split(r"[,\s]+", v) if k])
                             for g, v in (groups.items() if isinstance(groups, dict) else [])}
    data["dashboard"] = dash
    fwd["quiet_hours_except"] = _quiet_except_for_editing(fwd.get("quiet_hours_except"))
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
    data["energy"] = {"price_per_kwh": energy.get("price_per_kwh", 0), "currency": energy.get("currency", "€"),
                      "price_sensor": energy.get("price_sensor", "")}
    ups = dict(data.get("ups") or {})
    ups_servers = ups.get("servers") or []
    data["ups"] = {"entity_id": ups.get("entity_id", ""), "state": ups.get("state", "on"),
                   "delay_minutes": ups.get("delay_minutes", 2),
                   "servers": [k for k in re.split(r"[,\s]+", ups_servers) if k] if isinstance(ups_servers, str)
                   else _as_list(ups_servers)}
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
    fwd.setdefault("false_wake_requests", 3)
    q = fwd.get("quarantine") if isinstance(fwd.get("quarantine"), dict) else {}
    fwd["quarantine"] = {"after": q.get("after", 3) if q else 0, "days": q.get("days", 7), "hours": q.get("hours", 24)}
    fwd["client_names"] = {str(k): str(v) for k, v in (fwd.get("client_names") or {}).items()} \
        if isinstance(fwd.get("client_names"), dict) else {}
    act = n.get("actions") if isinstance(n.get("actions"), dict) else {}
    n["actions"] = {"url": act.get("url", ""), "token": MASK if act.get("token") else ""}
    fam = data.get("family_page")
    fam = {"enabled": True} if fam is True else (dict(fam) if isinstance(fam, dict) else {})

    def _words(v: Any) -> list[str]:
        return [x for x in re.split(r"[,\s]+", v) if x] if isinstance(v, str) else _as_list(v)
    data["family_page"] = {"enabled": bool(fam) and bool(fam.get("enabled", True)), "servers": _words(fam.get("servers")),
                           "allow_wake": bool(fam.get("allow_wake", True)), "networks": _words(fam.get("networks")),
                           "trusted_proxies": _words(fam.get("trusted_proxies")), "title": fam.get("title", "")}
    bk = data.get("config_backup") if isinstance(data.get("config_backup"), dict) else {}
    data["config_backup"] = {"repo": bk.get("repo", ""), "token": MASK if bk.get("token") else "",
                             "branch": bk.get("branch", "main"), "path": bk.get("path", "config.yaml"),
                             "secrets": bool(bk.get("secrets"))}
    dn = data.get("dns_prewake") if isinstance(data.get("dns_prewake"), dict) else {}
    data["dns_prewake"] = {"type": dn.get("type", "adguard"), "url": dn.get("url", ""), "username": dn.get("username", ""),
                           "password": MASK if dn.get("password") else "",
                           "clients": _words(dn.get("clients")), "ignore_clients": _words(dn.get("ignore_clients")),
                           "interval_seconds": dn.get("interval_seconds", 5)}
    jobs_raw = data.pop("jobs", None)
    data["jobs_yaml"] = mask_token(yaml.safe_dump(jobs_raw, sort_keys=False, allow_unicode=True,
                                                  default_flow_style=False)) if jobs_raw else ""
    return data


def _restore_secrets(data: dict, previous: dict) -> dict:
    """Masked secrets from the form are replaced with the values on disk."""
    data = copy.deepcopy(data)
    for section, key in (("homeassistant", "token"), ("mqtt", "password"), ("primary", "token"),
                         ("config_backup", "token"), ("dns_prewake", "password")):
        sec = data.get(section)
        if isinstance(sec, dict) and sec.get(key) == MASK:
            old = (previous or {}).get(section)
            sec[key] = old.get(key, "") if isinstance(old, dict) else ""
    act = (data.get("notifications") or {}).get("actions") if isinstance(data.get("notifications"), dict) else None
    if isinstance(act, dict) and act.get("token") == MASK:
        old = ((previous or {}).get("notifications") or {}).get("actions") or {}
        act["token"] = old.get("token", "") if isinstance(old, dict) else ""
    if "jobs_yaml" in data:
        text = str(data.pop("jobs_yaml") or "")
        old_text = yaml.safe_dump(previous.get("jobs"), sort_keys=False, allow_unicode=True) \
            if previous and previous.get("jobs") else ""
        try:
            if MASK in text:
                text = unmask_secrets(text, old_text)
            jobs_raw = yaml.safe_load(text) if text.strip() else None
        except (ValueError, yaml.YAMLError) as e:
            raise core.ConfigError(f"Jobs: {e}") from None
        if jobs_raw is not None and not isinstance(jobs_raw, dict):
            raise core.ConfigError("Jobs: expected a mapping like 'import: {server: big, steps: [...]}'")
        data["jobs"] = jobs_raw or {}
    elif "jobs" not in data and previous and previous.get("jobs"):
        data["jobs"] = previous["jobs"]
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
    qe = _quiet_except_for_file(server.pop("quiet_hours_except", None))
    if qe:
        server["quiet_hours_except"] = qe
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
                    "homeassistant": ("entity_id", "state"), "sonarr": ("url", "api_key"),
                    "radarr": ("url", "api_key"), "sabnzbd": ("url", "api_key", "queued")}.get(c["type"], ())
            item = {"type": c["type"], **{k: c[k] for k in keep if c.get(k) not in (None, "")}}
            if item.get("include_paused") is True:
                item.pop("include_paused")
            if item.get("queued") is True:
                item.pop("queued")
            checks.append(item)
    if checks:
        server["busy_checks"] = checks
    pc = server.pop("power_cycle", None) or {}
    if isinstance(pc, dict) and str(pc.get("entity_id") or "").strip():
        clean = {"entity_id": str(pc["entity_id"]).strip()}
        if pc.get("off_seconds") not in (None, "") and float(pc["off_seconds"]) != 15:
            clean["off_seconds"] = float(pc["off_seconds"])
        if pc.get("max_per_day") not in (None, "") and int(float(pc["max_per_day"])) != 1:
            clean["max_per_day"] = int(float(pc["max_per_day"]))
        server["power_cycle"] = clean
    sm = server.pop("smart", None)
    if sm is True:
        server["smart"] = True
    elif isinstance(sm, dict) and sm.get("enabled", True) and (sm.get("enabled") or sm.get("devices")):
        devs = sm.get("devices") or []
        devs = [d for d in re.split(r"[,\s]+", devs) if d] if isinstance(devs, str) else _as_list(devs)
        clean = {}
        if devs:
            clean["devices"] = devs
        if sm.get("sudo"):
            clean["sudo"] = True
        if sm.get("min_hours") not in (None, "") and float(sm["min_hours"]) != 12:
            clean["min_hours"] = float(sm["min_hours"])
        server["smart"] = clean or True
    pr = server.pop("predict", None)
    if pr is True:
        server["predict"] = True
    elif isinstance(pr, dict) and pr.get("enabled", True) and pr.get("enabled") is not False:
        if pr.get("enabled") or set(pr) - {"enabled"}:
            defaults = {"lead_minutes": 10, "early_sleep_minutes": 0, "min_share": 0.5, "weeks": 6}
            clean = {}
            if not pr.get("prewake", True):
                clean["prewake"] = False
            for k, d in defaults.items():
                if pr.get(k) not in (None, "") and float(pr[k]) != d:
                    clean[k] = int(float(pr[k])) if k == "weeks" else float(pr[k])
            server["predict"] = clean or True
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
    qe = _quiet_except_for_file(fwd.get("quiet_hours_except"))
    if qe:
        out["forward_auth"]["quiet_hours_except"] = qe
    if fwd.get("false_wake_requests") not in (None, "") and int(float(fwd["false_wake_requests"])) != 3:
        out["forward_auth"]["false_wake_requests"] = int(float(fwd["false_wake_requests"]))
    if int(float(fwd.get("wake_limit_per_day") or 0)) > 0:
        out["forward_auth"]["wake_limit_per_day"] = int(float(fwd["wake_limit_per_day"]))
    q = fwd.get("quarantine") if isinstance(fwd.get("quarantine"), dict) else {}
    if q and int(float(q.get("after") or 0)) > 0:
        clean_q = {"after": int(float(q["after"]))}
        for k, default in (("days", 7), ("hours", 24)):
            if q.get(k) not in (None, "") and float(q[k]) != default:
                clean_q[k] = float(q[k])
        out["forward_auth"]["quarantine"] = clean_q
    names = {str(k).strip(): str(v).strip() for k, v in (fwd.get("client_names") or {}).items()
             if str(k).strip() and str(v).strip()} if isinstance(fwd.get("client_names"), dict) else {}
    if names:
        out["forward_auth"]["client_names"] = names
    for k in ("waiting_page_title", "waiting_page_text", "waiting_page_logo"):
        if str(fwd.get(k) or "").strip():
            out["forward_auth"][k] = str(fwd[k]).strip()
    if data.get("update_check"):
        out["update_check"] = True
    prim = data.get("primary") or {}
    if isinstance(prim, dict) and str(prim.get("url") or "").strip():
        out["primary"] = {k: str(prim[k]).strip() for k in ("url", "token", "name") if str(prim.get(k) or "").strip()}
    groups = {str(g).strip(): _as_list(v) if not isinstance(v, str) else [k for k in re.split(r"[,\s]+", v) if k]
              for g, v in ((data.get("dashboard") or {}).get("group_servers") or {}).items() if str(g).strip()}
    groups = {g: v for g, v in groups.items() if v}
    if groups:
        out["dashboard"] = {"group_servers": groups}
    if data.get("api_tokens"):
        out["api_tokens"] = data["api_tokens"]
    if data.get("jobs"):
        out["jobs"] = data["jobs"]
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
        act = n.get("actions") if isinstance(n.get("actions"), dict) else {}
        if str(act.get("url") or "").strip():
            out["notifications"]["actions"] = {"url": str(act["url"]).strip(), "token": str(act.get("token") or "")}
    fam = data.get("family_page") if isinstance(data.get("family_page"), dict) else {}
    if fam.get("enabled"):
        clean_f: dict[str, Any] = {"enabled": True}
        for k in ("servers", "networks", "trusted_proxies"):
            v = fam.get(k)
            v = [x for x in re.split(r"[,\s]+", v) if x] if isinstance(v, str) else _as_list(v)
            if v:
                clean_f[k] = v
        if fam.get("allow_wake") is False:
            clean_f["allow_wake"] = False
        if str(fam.get("title") or "").strip():
            clean_f["title"] = str(fam["title"]).strip()
        out["family_page"] = clean_f
    bk = data.get("config_backup") if isinstance(data.get("config_backup"), dict) else {}
    if str(bk.get("repo") or "").strip():
        clean_b = {"repo": str(bk["repo"]).strip(), "token": str(bk.get("token") or "")}
        if str(bk.get("branch") or "main").strip() != "main":
            clean_b["branch"] = str(bk["branch"]).strip()
        if str(bk.get("path") or "config.yaml").strip() != "config.yaml":
            clean_b["path"] = str(bk["path"]).strip()
        if bk.get("secrets"):
            clean_b["secrets"] = True
        out["config_backup"] = clean_b
    dn = data.get("dns_prewake") if isinstance(data.get("dns_prewake"), dict) else {}
    if str(dn.get("url") or "").strip():
        clean_d: dict[str, Any] = {"url": str(dn["url"]).strip()}
        if str(dn.get("type") or "adguard") == "pihole":
            clean_d = {"type": "pihole", **clean_d}
            if str(dn.get("password") or ""):
                clean_d["password"] = str(dn["password"])
        if str(dn.get("username") or "").strip():
            clean_d["username"] = str(dn["username"]).strip()
            clean_d["password"] = str(dn.get("password") or "")
        for k in ("clients", "ignore_clients"):
            v = dn.get(k)
            v = [x for x in re.split(r"[,\s]+", v) if x] if isinstance(v, str) else _as_list(v)
            if v:
                clean_d[k] = v
        if dn.get("interval_seconds") not in (None, "") and float(dn["interval_seconds"]) != 5:
            clean_d["interval_seconds"] = float(dn["interval_seconds"])
        out["dns_prewake"] = clean_d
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
    sensor = str(energy.get("price_sensor") or "").strip()
    if float(energy.get("price_per_kwh") or 0) or sensor:
        out["energy"] = {"price_per_kwh": float(energy.get("price_per_kwh") or 0),
                         "currency": str(energy.get("currency") or "€")}
        if sensor:
            out["energy"]["price_sensor"] = sensor
    ups = data.get("ups") or {}
    if str(ups.get("entity_id") or "").strip():
        clean = {"entity_id": str(ups["entity_id"]).strip()}
        if str(ups.get("state") or "on").strip() != "on":
            clean["state"] = str(ups["state"]).strip()
        if ups.get("delay_minutes") not in (None, "") and float(ups["delay_minutes"]) != 2:
            clean["delay_minutes"] = float(ups["delay_minutes"])
        keys = _as_list(ups.get("servers")) if not isinstance(ups.get("servers"), str) \
            else [k for k in re.split(r"[,\s]+", ups["servers"]) if k]
        if keys:
            clean["servers"] = keys
        out["ups"] = clean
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
    keep_tokens = "api_tokens" not in data
    data = _clean_for_file(data)
    if previous_raw.get("api_token"):
        data["api_token"] = previous_raw["api_token"]
    if keep_tokens and previous_raw.get("api_tokens"):
        data["api_tokens"] = previous_raw["api_tokens"]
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
                  "export_events", "export_daily", "report_now", "set_switch", "diagnose", "test_sleep",
                  "backup", "restore", "list_tokens", "create_token", "delete_token", "list_passkeys",
                  "passkey_register_options", "passkey_register", "delete_passkey", "add_note", "delete_note",
                  "apply_suggestion", "dismiss_suggestion", "check_update", "get_ledger", "dismiss_false_wake",
                  "backup_config_now", "list_quarantine", "release_quarantine", "check_disks",
                  "job_templates", "dns_test"}
    streams = {"n": 0}
    streams_lock = threading.Lock()
    MAX_STREAMS = 8
    STREAM_SECONDS = 300

    def role() -> str:
        if session.get("auth"):
            return "admin"
        return sso.role(request) if sso.user(request) else "admin"

    def current_user() -> str:
        """Name for the audit log: the SSO user, or "admin" for the password login."""
        if session.get("auth"):
            return "admin"
        return sso.user(request) or "admin"

    def audit(action: str, server: str = "", detail: str = "") -> None:
        state.audit(current_user(), action, server, detail)

    def allowed_servers() -> set[str] | None:
        """Servers this user may see and use; None = all. Only SSO users with a mapped group are limited."""
        if role() == "admin":
            return None
        mapping = state.cfg.group_servers
        if not mapping:
            return None
        groups = sso._groups(request)
        hits = [set(mapping[g]) for g in groups if g in mapping]
        return set().union(*hits) if hits else None

    def may_use(server_key: str) -> bool:
        allowed = allowed_servers()
        return allowed is None or server_key in allowed

    @bp.before_request
    def guard():
        if request.endpoint in ("dashboard.index", "dashboard.asset", "dashboard.manifest",
                                "dashboard.service_worker"):
            return None
        if not password and not sso.enabled:
            return err(503, "Dashboard disabled – set DASHBOARD_PASSWORD to enable it.")
        if request.method not in ("GET", "HEAD") and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return err(403, "Missing request header")
        if request.endpoint in ("dashboard.login", "dashboard.session_info", "dashboard.passkey_login_options",
                                "dashboard.passkey_login"):
            return None
        if not session.get("auth") and not sso.user(request):
            return err(401, "Login required")
        if (request.endpoint or "").split(".")[-1] in admin_only and role() != "admin":
            return err(403, "Only admins can do this")
        key = (request.view_args or {}).get("key")
        if key and not may_use(str(key).lower()):
            return err(403, "You may not use this server")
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
                       passkeys=bool(password and events.passkeys()),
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
        allowed = allowed_servers()
        for skey, server in cfg.servers.items():
            if allowed is not None and skey not in allowed:
                continue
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
                "quiet_hours_except": list((server.quiet_hours_except or cfg.quiet_hours_except).text)
                if (server.quiet_hours_except or cfg.quiet_hours_except) else [],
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
                "power_cycle": server.power_cycle.entity_id if server.power_cycle else "",
                "disks": smart_mod.summary(state.smart_result(skey)) if server.smart else None,
                "prediction": state.prediction(skey) if server.predict else None,
                **info,
            })
        mq = auto.mqtt
        limited = events.limited_clients(cfg.wake_limit_per_day, time.time() - 86400)
        if role() != "admin":
            limited = [{**c, "client": "", "user_agent": ""} for c in limited]
        return jsonify(ok=True, servers=servers, stats=events.stats(), role=role(),
                       presence=None if not cfg.presence else {"home": auto.home, "who": auto.home_names},
                       energy={"price_per_kwh": cfg.price_per_kwh, "currency": cfg.currency,
                               "price_now": auto.price if cfg.price_sensor else None},
                       ups=None if not cfg.ups else {"on_battery": state.on_battery,
                                                     "since": auto._battery_since},
                       wake_limit={"per_day": cfg.wake_limit_per_day, "clients": limited},
                       history_persistent=events.persistent,
                       config_writable=_config_writable(),
                       update=updates.info(events, cfg.update_check) if role() == "admin" else None,
                       primary=state.peer.info(cfg.primary),
                       suggestions=suggestions() if role() == "admin" else [],
                       false_wakes=false_wakes() if role() == "admin" else [],
                       quarantine=state.quarantined() if role() == "admin" else [],
                       client_names=cfg.client_names if role() == "admin" else {},
                       family_page=bool(cfg.family_page),
                       dns=dns_status() if role() == "admin" else None,
                       peers=core.peer_list(events) if role() == "admin" else [],
                       jobs=jobs_for_user(),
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
        audit("sleep", server.key)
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
        audit("keep_awake", server.key, "off" if not until else ("permanent" if hours < 0 else f"{hours:g} h"))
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
        audit("switch", server.key, f"{flag} {'on' if body.get('enabled') else 'off'}")
        LOG.info("Dashboard: %s for %s %s", flag, server.name, "on" if body.get("enabled") else "off")
        if automation().mqtt:
            automation().mqtt.publish_server(server.key)
        return jsonify(ok=True)

    def _limit(data: dict, keys: tuple) -> None:
        allowed = allowed_servers()
        if allowed is None:
            return
        for k in keys:
            if isinstance(data.get(k), dict):
                data[k] = {s: v for s, v in data[k].items() if s in allowed}
        if "clients" in data:
            data["clients"] = []

    @bp.get("/api/charts")
    def charts():
        data = events.charts(request.args.get("days", 30, type=int))
        _limit(data, ("servers", "energy"))
        data["notes"] = [n for n in events.notes(data["days"][0] if data.get("days") else "", "9999")
                         if not n["server"] or may_use(n["server"])]
        names = {k: s.name for k, s in state.cfg.servers.items()}
        data["names"] = {k: names.get(k, k) for k in set(data["servers"]) | set(data["energy"])}
        data["price_per_kwh"], data["currency"] = state.cfg.price_per_kwh, state.cfg.currency
        data["price_sensor"] = bool(state.cfg.price_sensor)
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
        if kind not in (None, "wake", "suppressed", "rejected", "config", "sleep", "power", "warning", "audit"):
            return err(400, "Unknown event type")
        n = events.clear(kind)
        audit("history_clear", "", kind or "all")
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
        if not may_use(svc.server):
            return err(403, "You may not use this server")
        LOG.info("Dashboard wake for %s", svc.name)
        audit("wake", svc.server, svc.name)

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
        try:
            data = _restore_secrets(data, previous)
        except core.ConfigError as e:
            return err(400, str(e))
        if "api_tokens" not in data and previous.get("api_tokens"):
            data["api_tokens"] = previous["api_tokens"]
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
        _backup(detail)
        events.record_config(detail)
        audit("config", "", detail)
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
                       api_token_set=bool(state.cfg.api_token), backup=state.backup_status())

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
        _backup("yaml")
        events.record_config("yaml")
        audit("config", "", "yaml")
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

    def _backup(detail: str) -> None:
        """Commit the saved config to the Git repository of config_backup (in the background)."""
        state.backup_config(_current_text(), detail, mask_token)

    @bp.post("/api/config/backup")
    def backup_config_now():
        if not state.cfg.config_backup:
            return err(400, "Set up the config backup first (repository and token)")
        entry = state.backup_config(_current_text(), "backup from the dashboard", mask_token, wait=True)
        if not entry or not entry.get("ok"):
            return err(502, (entry or {}).get("error") or "Backup failed")
        audit("config_backup", "", entry.get("result", ""))
        return jsonify(**entry)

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
        _backup(f"restored version {vid}")
        events.record_config(f"restored version {vid}")
        audit("config", "", f"restored version {vid}")
        LOG.info("Config restored to version %d from the dashboard", vid)
        return jsonify(ok=True)

    # -- tests -------------------------------------------------------------- #
    @bp.post("/api/test/server")
    def test_server():
        body = request.get_json(silent=True) or {}
        server = dict(body.get("server") or {})
        server.setdefault("services", {})
        if not server["services"]:
            server["services"] = {"probe-": {"port": 9}}  # parse_config needs one service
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
                   for k, s in cfg.services.items() if k != "probe-"}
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

    # -- sleep test, diagnose ---------------------------------------------------- #
    @bp.post("/api/test/sleep")
    def test_sleep():
        """Checks the sleep method of a (possibly unsaved) server without putting it to sleep."""
        body = _restore_secrets(request.get_json(silent=True) or {}, _read_raw_or_empty())
        server = dict(body.get("server") or {})
        server["services"] = {"probe-": {"port": 9}}
        raw = _read_raw_or_empty()
        try:
            cfg = core.parse_config({"servers": {"test": server}, "homeassistant": raw.get("homeassistant")},
                                    env_token=os.environ.get("WAKE_API_TOKEN"))
        except core.ConfigError as e:
            return err(400, str(e))
        srv = cfg.servers["test"]
        if not srv.sleep:
            return err(400, "No sleep method set")
        try:
            message = power.test_sleep(srv.sleep, srv.ip, cfg.homeassistant)
        except power.PowerError as e:
            return err(502, str(e))
        audit("test_sleep", str(body.get("key") or ""), srv.sleep.method)
        return jsonify(ok=True, message=message)

    def _route_source(ip: str) -> str:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((ip, 9))
                return sock.getsockname()[0]
        except OSError:
            return ""

    @bp.get("/api/diagnose")
    def diagnose():
        """Self-check of the setup. status: ok | warn | error."""
        cfg, wakers = state.snapshot()
        checks: list[dict] = []

        def add(area: str, name: str, status: str, detail: str = "") -> None:
            checks.append({"area": area, "name": name, "status": status, "detail": detail})

        add("app", "Version", "ok", os.environ.get("WAKE_VERSION") or "dev")
        add("app", "Config file", "ok" if _config_writable() else "warn",
            str(state.config_path or "in memory") + ("" if _config_writable() else " – read-only, the dashboard "
                                                     "cannot save settings"))
        add("app", "History", "ok" if events.persistent else "warn",
            events.path if events.persistent else "in memory – lost on restart, mount /data writable")
        tz = os.environ.get("TZ", "")
        add("app", "Time zone", "ok" if tz else "warn",
            f"{tz} ({time.strftime('%H:%M %Z')})" if tz else f"TZ not set, using {time.strftime('%Z')} – "
            "quiet hours and schedules follow this clock")

        probes = {k: pool.submit(wakers[s.server].service_up, s, 1.0) for k, s in cfg.services.items()}
        if any(s.sleep and s.sleep.method == "ssh" for s in cfg.servers.values()):
            ssh = shutil.which("ssh")
            add("app", "ssh client", "ok" if ssh else "error", ssh or "not installed")
        for key, srv in cfg.servers.items():
            area = srv.name
            if srv.uses_wol:
                src = _route_source(srv.ip)
                if srv.wake_relay:
                    add(area, "Magic packet", "ok", f"sent through the relay {srv.wake_relay.url}")
                elif not src:
                    add(area, "Magic packet", "error", f"no route to {srv.ip}")
                else:
                    try:
                        same = ipaddress.ip_address(src) in ipaddress.ip_network(f"{srv.ip}/24", strict=False)
                    except ValueError:
                        same = False
                    add(area, "Magic packet", "ok" if same else "warn",
                        f"sent from {src} to {srv.broadcast}" + ("" if same else
                        " – the container is not in the server's network; broadcasts usually need "
                        "network_mode: host, a directed broadcast or a wake relay"))
            if srv.sleep and srv.sleep.method == "ssh" and srv.sleep.key:
                path = srv.sleep.key
                if not os.path.exists(path):
                    add(area, "SSH key", "error", f"{path} not found")
                elif not os.access(path, os.R_OK):
                    add(area, "SSH key", "error", f"{path} not readable for this user")
                else:
                    add(area, "SSH key", "ok", path)
            for k, svc in cfg.services.items():
                if svc.server == key:
                    up = probes[k].result()
                    add(area, f"Service {svc.name}", "ok" if up else "warn",
                        f"{srv.ip}:{svc.port} " + ("answers" if up else "does not answer (asleep?)"))

        entities: dict[str, str] = {}
        for srv in cfg.servers.values():
            for ent, what in ((srv.power_sensor, "power sensor"),
                              (srv.calendar.entity_id if srv.calendar else "", "calendar"),
                              (srv.power_cycle.entity_id if srv.power_cycle else "", "smart plug"),
                              (srv.ha_wake.entity_id if srv.ha_wake else "", "wake"),
                              (srv.sleep.call.entity_id if srv.sleep and srv.sleep.call else "", "sleep")):
                if ent:
                    entities[ent] = f"{srv.name}: {what}"
            for c in srv.busy_checks:
                if getattr(c, "entity_id", ""):
                    entities[c.entity_id] = f"{srv.name}: busy check"
        if cfg.ups:
            entities[cfg.ups.entity_id] = "UPS"
        if cfg.price_sensor:
            entities[cfg.price_sensor] = "electricity price"
        for ent in cfg.presence.entities if cfg.presence else ():
            entities[ent] = "presence"
        if cfg.homeassistant.enabled:
            try:
                # Only /api/ and one state per entity: the full /api/states list can be many MB.
                power.ha_get(cfg.homeassistant, "/api/")
                add("Home Assistant", "Connection", "ok", cfg.homeassistant.url)

                def one(ent: str) -> tuple[str, str | None, str]:
                    try:
                        st = power.ha_state(cfg.homeassistant, ent)
                        return ent, str(st.get("state")) if st else None, ""
                    except urllib.error.HTTPError as e:
                        return ent, None, "" if e.code == 404 else f"HTTP {e.code}"
                    except (OSError, ValueError) as e:
                        return ent, None, f"not readable: {getattr(e, 'reason', e)}"
                for ent, value, problem in pool.map(one, sorted(entities)):
                    what = entities[ent]
                    if value is not None:
                        add("Home Assistant", ent, "ok", f"{what} · {value}")
                    else:
                        add("Home Assistant", ent, "error", f"{what} · {problem or 'entity not found'}")
            except urllib.error.HTTPError as e:
                add("Home Assistant", "Connection", "error",
                    "token rejected (401)" if e.code == 401 else f"HTTP {e.code}")
            except (OSError, ValueError) as e:
                add("Home Assistant", "Connection", "error", f"not reachable: {getattr(e, 'reason', e)}")
        if cfg.mqtt and cfg.mqtt.enabled:
            mq = automation().mqtt
            add("MQTT", "Broker", "ok" if mq and mq.connected else "error",
                f"{cfg.mqtt.host}" + ("" if mq and mq.connected else " – not connected"))
        if cfg.notifications.targets:
            add("app", "Notifications", "ok", f"{len(cfg.notifications.targets)} target(s)")
        act = cfg.notifications.actions
        if act:
            ok_tok, _ = tokens_mod.check(act.token, "control", cfg.api_token, cfg.api_tokens)
            try:
                with urllib.request.urlopen(f"{act.url}/health", timeout=5) as resp:  # noqa: S310
                    body = json.loads(resp.read(10000) or b"{}")
                looks = isinstance(body, dict) and "status" in body
                add("Notifications", "ntfy buttons", "ok" if looks and ok_tok else "warn",
                    act.url + ("" if looks else " answers, but not like wake-on-demand") +
                    ("" if ok_tok else " – the token has no permission control"))
            except (urllib.error.URLError, OSError, ValueError) as e:
                add("Notifications", "ntfy buttons", "warn",
                    f"{act.url} not reachable from here ({getattr(e, 'reason', e)}) – the phone must reach it")
        if cfg.dns_prewake:
            import dnswake
            try:
                seen = dnswake.lookups(dnswake.fetch(cfg.dns_prewake, limit=100))
                mine = sum(1 for _, h, _ in seen if h in cfg.host_service_map)
                add("DNS pre-wake", dnswake.source_name(cfg.dns_prewake), "ok",
                    f"{cfg.dns_prewake.url} – {len(seen)} lookups in the log, {mine} for your services")
            except dnswake.DnsError as e:
                add("DNS pre-wake", dnswake.source_name(cfg.dns_prewake), "error", str(e))
        if cfg.config_backup:
            import gitbackup
            add("app", "Config backup", *gitbackup.check(cfg.config_backup))
        for key, srv in cfg.servers.items():
            if not srv.smart:
                continue
            if any(probes[k].result() for k, s in cfg.services.items() if s.server == key):
                add(srv.name, "smartctl", *smart_mod.probe(srv))
            else:
                add(srv.name, "smartctl", "warn", "server asleep – checked after the next wake")
        if cfg.primary:
            try:
                st = state.peer.status(cfg.primary)
                known = st.get("servers") or {}
                missing = [k for k in cfg.servers if k not in known]
                add("Instances", "Primary", "ok" if not missing else "warn",
                    f"{cfg.primary.url} (version {st.get('version', '?')})" + (
                        f" – unknown there: {', '.join(missing)} (these are woken from here)" if missing else ""))
            except Exception as e:  # noqa: BLE001
                add("Instances", "Primary", "error", f"{cfg.primary.url}: {e} – this instance wakes on its own")
        for p in core.peer_list(events):
            age = time.time() - float(p["last"] or 0)
            what = "Zoraxy plugin" if p["kind"] == "zoraxy" else "Follower"
            add("Instances", f"{what} {p['name']}", "ok" if age < 86400 else "warn",
                f"{p['ip']}, last contact {round(age / 60)} min ago")
        if cfg.api_tokens:
            add("app", "API tokens", "ok", ", ".join(f"{t.name} ({', '.join(sorted(t.scopes))})"
                                                     for t in cfg.api_tokens))
        worst = "error" if any(c["status"] == "error" for c in checks) else \
            "warn" if any(c["status"] == "warn" for c in checks) else "ok"
        return jsonify(ok=True, status=worst, checks=checks)

    # -- timeline, trends ----------------------------------------------------------- #
    @bp.get("/api/timeline")
    def timeline():
        day = request.args.get("day") or time.strftime("%Y-%m-%d")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            return err(400, "day must be YYYY-MM-DD")
        try:
            data = events.timeline(day)
        except ValueError:
            return err(400, "day must be YYYY-MM-DD")
        names = {k: s.name for k, s in state.cfg.servers.items()}
        data["names"] = names
        _limit(data, ("intervals",))
        allowed = allowed_servers()
        if allowed is not None:
            data["events"] = [ev for ev in data["events"] if ev["server"] in allowed]
        data["notes"] = [n for n in events.notes(day, day) if not n["server"] or may_use(n["server"])]
        if role() != "admin":
            for ev in data["events"]:
                ev["client"] = ""
        return jsonify(ok=True, **data)

    @bp.get("/api/trends")
    def trends():
        months = max(2, min(request.args.get("months", 12, type=int), 36))
        data = events.trends(months)
        _limit(data, ("servers",))
        data["names"] = {k: s.name for k, s in state.cfg.servers.items()}
        return jsonify(ok=True, **data)

    # -- live updates (Server-Sent Events) ----------------------------------------------- #
    @bp.get("/api/stream")
    def stream():
        with streams_lock:
            if streams["n"] >= MAX_STREAMS:
                return err(503, "Too many live connections – the dashboard falls back to polling")
            streams["n"] += 1
        q: queue.Queue = queue.Queue(maxsize=200)

        def listener(event: str, server: str, data: dict) -> None:
            try:
                q.put_nowait({"event": event, "server": server,
                              **{k: v for k, v in data.items() if isinstance(v, (str, int, float, bool, type(None)))}})
            except queue.Full:
                pass

        state.listeners.append(listener)

        def gen():
            try:
                yield "retry: 3000\nevent: hello\ndata: {}\n\n"
                end = time.monotonic() + STREAM_SECONDS
                while time.monotonic() < end:
                    try:
                        item = q.get(timeout=15)
                    except queue.Empty:
                        yield ": ping\n\n"
                        continue
                    yield f"event: change\ndata: {json.dumps(item, default=str)}\n\n"
            finally:
                try:
                    state.listeners.remove(listener)
                except ValueError:
                    pass
                with streams_lock:
                    streams["n"] -= 1

        return Response(gen(), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # -- backup and restore ------------------------------------------------------------ #
    @bp.get("/api/backup")
    def backup():
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("config.yaml", _current_text())
            z.writestr("history.sqlite", events.backup_bytes())
            z.writestr("backup.json", json.dumps({"app": "wake-on-demand", "version": updates.current(),
                                                  "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")}))
        audit("backup")
        LOG.info("Dashboard: backup downloaded")
        return Response(buf.getvalue(), mimetype="application/zip", headers={
            "Content-Disposition": f'attachment; filename="wake-on-demand-backup-{time.strftime("%Y%m%d-%H%M")}.zip"'})

    @bp.post("/api/restore")
    def restore():
        import zipfile
        upload = request.files.get("file")
        if not upload:
            return err(400, "Choose a backup file (.zip)")
        what = request.form.get("what", "all")
        try:
            with zipfile.ZipFile(io.BytesIO(upload.read(200 * 1024 * 1024))) as z:
                names = set(z.namelist())
                if "backup.json" not in names:
                    return err(400, "This is not a wake-on-demand backup")
                text = z.read("config.yaml").decode("utf-8") if "config.yaml" in names else ""
                db = z.read("history.sqlite") if "history.sqlite" in names else b""
        except (zipfile.BadZipFile, KeyError, UnicodeDecodeError):
            return err(400, "The file is not a valid backup (.zip)")
        restored = []
        if text and what in ("all", "config"):
            if not _config_writable():
                return err(409, "The config file is read-only. Mount it writable (without :ro) to restore it.")
            try:
                cfg = core.parse_config(yaml.safe_load(text), env_token=os.environ.get("WAKE_API_TOKEN"))
            except (core.ConfigError, yaml.YAMLError) as e:
                return err(400, f"The config in this backup is not valid: {e}")
        if db and what in ("all", "history"):
            try:
                events.restore_bytes(db)
            except (ValueError, Exception) as e:  # noqa: BLE001 - sqlite errors
                return err(400, f"The history in this backup cannot be restored: {e}")
            restored.append("history")
        if text and what in ("all", "config"):
            _version_before()
            with open(state.config_path, "w", encoding="utf-8") as fh:
                fh.write(text)
            _version_after("restored backup")
            state.apply(cfg)
            _backup("restored backup")
            events.record_config("restored backup")
            restored.append("config")
        audit("restore", "", ", ".join(restored))
        LOG.info("Dashboard: backup restored (%s)", ", ".join(restored) or "nothing")
        return jsonify(ok=True, restored=restored)

    # -- API tokens ------------------------------------------------------------------------ #
    def _raw_tokens() -> dict:
        raw = _read_raw_or_empty().get("api_tokens") or {}
        return dict(raw) if isinstance(raw, dict) else {}

    def _save_tokens(new: dict, detail: str):
        if not _config_writable():
            return err(409, "The config file is read-only. Mount it writable (without :ro) to manage tokens.")
        data = config_for_editing(_read_raw())
        data["api_tokens"] = new
        return _save(data, detail)

    @bp.get("/api/tokens")
    def list_tokens():
        out = []
        for t in state.cfg.api_tokens:
            used = events.kv_get(f"token_used:{t.name}", "")
            out.append({"name": t.name, "scopes": sorted(t.scopes), "hint": t.token[:4] + "…",
                        "last_used": float(used) if used else None})
        return jsonify(ok=True, tokens=out, scopes=list(tokens_mod.SCOPES), legacy=bool(state.cfg.api_token))

    @bp.post("/api/tokens")
    def create_token():
        body = request.get_json(silent=True) or {}
        name = str(body.get("name") or "").strip()
        scopes = [s for s in body.get("scopes") or [] if s in tokens_mod.SCOPES]
        current = _raw_tokens()
        if not name or name in current:
            return err(400, "Choose a new, unique name")
        if not scopes:
            return err(400, "Choose at least one permission")
        value = tokens_mod.new_token()
        current[name] = {"token": value, "scopes": scopes}
        res = _save_tokens(current, f"token {name} added")
        if isinstance(res, tuple) and res[1] >= 400:
            return res
        audit("token_add", "", f"{name} ({', '.join(scopes)})")
        return jsonify(ok=True, name=name, token=value)

    @bp.delete("/api/tokens/<name>")
    def delete_token(name: str):
        current = _raw_tokens()
        if name not in current:
            return err(404, "Unknown token")
        current.pop(name)
        res = _save_tokens(current, f"token {name} revoked")
        if isinstance(res, tuple) and res[1] >= 400:
            return res
        audit("token_revoke", "", name)
        return jsonify(ok=True)

    # -- notes on days ---------------------------------------------------------------------- #
    @bp.post("/api/notes")
    def add_note():
        body = request.get_json(silent=True) or {}
        text, day = str(body.get("text") or "").strip(), str(body.get("day") or time.strftime("%Y-%m-%d"))
        server = str(body.get("server") or "").lower()
        if not text:
            return err(400, "Write a short note")
        if server and server not in state.cfg.servers:
            return err(400, "Unknown server")
        try:
            note_id = events.add_note(day, text, server, current_user())
        except ValueError:
            return err(400, "day must be YYYY-MM-DD")
        audit("note", server, f"{day}: {text[:80]}")
        return jsonify(ok=True, id=note_id)

    @bp.get("/api/notes")
    def list_notes():
        notes = [n for n in events.notes() if not n["server"] or may_use(n["server"])]
        return jsonify(ok=True, notes=notes)

    @bp.delete("/api/notes/<int:note_id>")
    def delete_note(note_id: int):
        if not events.delete_note(note_id):
            return err(404, "Unknown note")
        audit("note_delete", "", str(note_id))
        return jsonify(ok=True)

    # -- suggested scheduled wakes ------------------------------------------------------------ #
    def suggestions() -> list[dict]:
        import timeplan
        cfg = state.cfg
        if cfg.primary:
            return []
        try:
            dismissed = set(json.loads(events.kv_get("suggest:dismissed", "[]") or "[]"))
        except ValueError:
            dismissed = set()
        slots: dict[tuple, dict[int, int]] = {}
        for server, wday, week, minute in events.wake_pattern(4):
            if server in cfg.servers:
                slots.setdefault((server, wday, minute // 60), {}).setdefault(week, minute)
        per_server: dict[str, list[tuple[int, int, int]]] = {}
        for (server, wday, _hour), weeks in slots.items():
            if len(weeks) < 3:
                continue
            mins = sorted(weeks.values())
            median = mins[len(mins) // 2]
            srv = cfg.servers[server]
            if any(wday in p.days and 0 <= mins[0] - p.minute <= 60 for p in srv.wake_schedule):
                continue   # already scheduled shortly before
            per_server.setdefault(server, []).append((median, wday, len(weeks)))
        out = []
        for server, items in sorted(per_server.items()):
            # Similar times on different days become one suggestion ("mon-fri 18:55").
            clusters: list[list[tuple[int, int, int]]] = []
            for item in sorted(items):
                if clusters and item[0] - clusters[-1][0][0] <= 20:
                    clusters[-1].append(item)
                else:
                    clusters.append([item])
            for cl in clusters:
                usual = sorted(m for m, _, _ in cl)[len(cl) // 2]
                at = max(0, (cl[0][0] - 10) // 5 * 5)
                point = str(timeplan.Point(frozenset(d for _, d, _ in cl), at))
                if f"{server}|{point}" in dismissed:
                    continue
                out.append({"server": server, "name": cfg.servers[server].name, "point": point,
                            "usual": f"{usual // 60:02d}:{usual % 60:02d}", "weeks": min(w for _, _, w in cl)})
        return out

    @bp.get("/api/suggestions")
    def list_suggestions():
        return jsonify(ok=True, suggestions=suggestions() if role() == "admin" else [])

    @bp.post("/api/suggestions/apply")
    def apply_suggestion():
        body = request.get_json(silent=True) or {}
        server, point = str(body.get("server") or "").lower(), str(body.get("point") or "").strip()
        try:
            data = config_for_editing(_read_raw())
        except core.ConfigError as e:
            return err(500, str(e))
        srv = (data.get("servers") or {}).get(server)
        if srv is None or not point:
            return err(400, "Unknown server")
        if point not in srv["wake_schedule"]:
            srv["wake_schedule"].append(point)
        return _save(data, f"scheduled wake {point} for {server} (suggested)")

    @bp.post("/api/suggestions/dismiss")
    def dismiss_suggestion():
        body = request.get_json(silent=True) or {}
        try:
            dismissed = json.loads(events.kv_get("suggest:dismissed", "[]") or "[]")
        except ValueError:
            dismissed = []
        dismissed.append(f"{str(body.get('server') or '').lower()}|{str(body.get('point') or '').strip()}")
        events.kv_set("suggest:dismissed", json.dumps(dismissed[-200:]))
        return jsonify(ok=True)

    # -- wake ledger: cost per wake and false wakes ------------------------------------------- #
    def false_wakes(days: int = 30) -> list[dict]:
        """Ignore rules that would have avoided most false wakes of the last 30 days."""
        cfg = state.cfg
        if cfg.primary or not cfg.false_wake_requests:
            return []
        try:
            dismissed = set(json.loads(events.kv_get("falsewake:dismissed", "[]") or "[]"))
        except ValueError:
            dismissed = set()
        rows = [r for r in events.ledger(days, limit=5000) if r["source"] == "request" and r["verdict"]]
        groups: dict[tuple[str, str], dict] = {}
        for r in rows:
            path = (r["path"] or "").split("?", 1)[0].lower()
            ua = (r["user_agent"] or "").strip()
            token = ua.split(" ", 1)[0].split("/", 1)[0].lower() if ua else ""
            if path not in ("", "/"):
                key = ("path", path)
            elif len(token) >= 4 and token not in ("mozilla", "dalvik"):
                key = ("user_agent", token)
            else:
                continue
            g = groups.setdefault(key, {"type": key[0], "value": key[1], "false": 0, "total": 0, "wh": 0.0,
                                        "cost": 0.0, "measured": False, "apps": {}, "servers": set(), "last": 0})
            g["total"] += 1
            if r["verdict"] == "false":
                g["false"] += 1
                g["servers"].add(r["server"])
                g["last"] = max(g["last"], r["ts"])
                if r["wh"] is not None:
                    g["measured"] = True
                    g["wh"] += r["wh"]
                    g["cost"] += r["cost"] or 0
                if r["app"]:
                    g["apps"][r["app"]] = g["apps"].get(r["app"], 0) + 1
        out = []
        for g in groups.values():
            if g["false"] < 2 or g["false"] / g["total"] < 0.6:
                continue
            if f"{g['type']}|{g['value']}" in dismissed:
                continue
            probe_path, probe_ua = (g["value"], "") if g["type"] == "path" else ("/", g["value"])
            if core.ignore_reason(cfg, probe_path, probe_ua):
                continue   # already ignored (older rows)
            out.append({"type": g["type"], "value": g["value"], "false": g["false"], "total": g["total"],
                        "kwh": round(g["wh"] / 1000, 2) if g["measured"] else None,
                        "cost": round(g["cost"], 2) if g["measured"] else None,
                        "app": max(g["apps"], key=g["apps"].get) if g["apps"] else "",
                        "servers": sorted(cfg.servers[k].name if k in cfg.servers else k for k in g["servers"]),
                        "last": g["last"]})
        return sorted(out, key=lambda x: -x["false"])[:5]

    @bp.get("/api/ledger")
    def get_ledger():
        days = max(1, min(request.args.get("days", 28, type=int), 366))
        rows = events.ledger(days, limit=300)
        for r in rows:
            live = state.ledger.live(r["server"])
            r["open"] = bool(live and live["event_id"] == r["id"])
        names = {k: s.name for k, s in state.cfg.servers.items()}
        weeks = [{**w, "name": names.get(w["server"], w["server"])} for w in events.ledger_weeks(max(1, days // 7))]
        return jsonify(ok=True, wakes=rows, weeks=weeks, false_wakes=false_wakes(),
                       threshold=state.cfg.false_wake_requests, currency=state.cfg.currency,
                       clients=events.ledger_clients(days), client_names=state.cfg.client_names,
                       quarantine=state.quarantined())

    @bp.get("/api/quarantine")
    def list_quarantine():
        q = state.cfg.quarantine
        return jsonify(ok=True, clients=state.quarantined(),
                       config={"after": q.after, "days": q.days, "hours": q.hours} if q else None)

    @bp.post("/api/quarantine/release")
    def release_quarantine():
        body = request.get_json(silent=True) or {}
        client, ua = str(body.get("client") or ""), str(body.get("user_agent") or "")
        if not client:
            return err(400, "Which client?")
        state.release_quarantine(client, ua)
        audit("quarantine_release", "", f"{client} {history.ua_family(ua)}".strip())
        return jsonify(ok=True)

    @bp.post("/api/server/<key>/disks")
    def check_disks(key: str):
        server, error = _server_or_404(key)
        if error:
            return error
        if not server.smart:
            return err(400, "No disk check configured for this server (smart)")
        result = state.maybe_check_disks(server.key, force=True, wait=True)
        if result is None:
            return err(409, "A disk check is already running")
        audit("disk_check", server.key, "ok" if result.get("ok") else "; ".join(result.get("warnings") or [])[:200])
        return jsonify(ok=True, result=result)

    @bp.post("/api/false-wakes/dismiss")
    def dismiss_false_wake():
        body = request.get_json(silent=True) or {}
        try:
            dismissed = json.loads(events.kv_get("falsewake:dismissed", "[]") or "[]")
        except ValueError:
            dismissed = []
        dismissed.append(f"{str(body.get('type') or '')}|{str(body.get('value') or '').strip().lower()}")
        events.kv_set("falsewake:dismissed", json.dumps(dismissed[-200:]))
        return jsonify(ok=True)

    # -- jobs ------------------------------------------------------------------------------------ #
    def jobs_for_user() -> list[dict]:
        return [{"key": k, **v} for k, v in state.jobs.info().items() if may_use(v["server"])]

    @bp.get("/api/job-templates")
    def job_templates():
        import jobs as jobs_mod
        server = str(request.args.get("server") or "").lower()
        if server and server not in state.cfg.servers:
            return err(400, "Unknown server")
        return jsonify(ok=True, templates=jobs_mod.templates(server or next(iter(state.cfg.servers), "SERVER")))

    # -- DNS pre-wake ---------------------------------------------------------------------------- #
    def dns_status() -> dict | None:
        if not state.cfg.dns_prewake:
            return None
        watcher = app.config.get("DNS")
        return dict(watcher.status) if watcher else None

    @bp.post("/api/dns/test")
    def dns_test():
        import dnswake
        body = request.get_json(silent=True) or {}
        old = state.cfg.dns_prewake
        raw = {k: body.get(k) for k in ("type", "url", "username", "password", "interval_seconds")}
        if raw.get("password") == MASK:
            raw["password"] = old.password if old else ""
        try:
            cfg = dnswake.parse_dns(raw)
            if not cfg:
                return err(400, "No URL")
            entries = dnswake.fetch(cfg, limit=50)
        except dnswake.DnsError as e:
            return err(400, str(e))
        hosts = state.cfg.host_service_map
        seen = dnswake.lookups(entries)
        mine = [h for _, h, _ in seen if h in hosts]
        return jsonify(ok=True, entries=len(seen), matching=len(mine), hosts=sorted(set(mine))[:10])

    @bp.get("/api/jobs")
    def list_jobs():
        return jsonify(ok=True, jobs=jobs_for_user(), follower=bool(state.cfg.primary))

    def _job_or_error(key: str):
        job = state.cfg.jobs.get(key.lower())
        if not job or not may_use(job.server):
            return None, err(404, "Unknown job")
        if state.cfg.primary:
            return None, err(409, "Jobs run on the leading instance")
        return job, None

    @bp.post("/api/jobs/<key>/run")
    def run_job(key: str):
        job, e = _job_or_error(key)
        if e:
            return e
        ok, msg = state.jobs.start(job.key, "dashboard")
        if not ok:
            return err(409, msg)
        audit("job", job.server, job.key)
        return jsonify(ok=True)

    @bp.post("/api/jobs/<key>/cancel")
    def cancel_job(key: str):
        job, e = _job_or_error(key)
        if e:
            return e
        if not state.jobs.cancel(job.key):
            return err(409, "Job is not running")
        audit("job_cancel", job.server, job.key)
        return jsonify(ok=True)

    @bp.post("/api/update/check")
    def check_update():
        events.kv_set("update:checked", "0")
        updates.maybe_check(events, wait=True)
        return jsonify(ok=True, update=updates.info(events, True))

    # -- passkeys ---------------------------------------------------------------------------- #
    def _passkey_login_allowed() -> bool:
        return bool(password)

    @bp.get("/api/passkeys")
    def list_passkeys():
        return jsonify(ok=True, passkeys=[{"id": p["id"], "name": p["name"], "created": p["created"],
                                           "last_used": p["last_used"]} for p in events.passkeys()],
                       available=bool(password), origin=passkey.origin_of(request)[0])

    @bp.post("/api/passkeys/register/options")
    def passkey_register_options():
        if not session.get("auth"):
            return err(403, "Sign in with the password first")
        try:
            options, challenge = passkey.registration_options(request, events.passkeys())
        except passkey.PasskeyError as e:
            return err(501, str(e))
        session["passkey_challenge"] = challenge.hex()
        return Response(options, mimetype="application/json")

    @bp.post("/api/passkeys/register")
    def passkey_register():
        if not session.get("auth"):
            return err(403, "Sign in with the password first")
        body = request.get_json(silent=True) or {}
        challenge = bytes.fromhex(session.pop("passkey_challenge", "") or "")
        if not challenge:
            return err(400, "Start again (the request has expired)")
        try:
            cred_id, public_key, count = passkey.verify_registration(request, body.get("credential") or {}, challenge)
        except passkey.PasskeyError as e:
            return err(400, str(e))
        name = str(body.get("name") or "").strip() or "Passkey"
        events.add_passkey(cred_id, public_key, count, name)
        audit("passkey_add", "", name)
        LOG.info("Dashboard: passkey '%s' added", name)
        return jsonify(ok=True)

    @bp.delete("/api/passkeys/<cred_id>")
    def delete_passkey(cred_id: str):
        if not events.delete_passkey(cred_id):
            return err(404, "Unknown passkey")
        audit("passkey_delete", "", cred_id[:12])
        return jsonify(ok=True)

    @bp.post("/api/passkey/options")
    def passkey_login_options():
        keys = events.passkeys()
        if not _passkey_login_allowed() or not keys:
            return err(404, "No passkey set up")
        try:
            options, challenge = passkey.authentication_options(request, keys)
        except passkey.PasskeyError as e:
            return err(501, str(e))
        session["passkey_login"] = challenge.hex()
        return Response(options, mimetype="application/json")

    @bp.post("/api/passkey/login")
    def passkey_login():
        ip = request.remote_addr or "?"
        now = time.time()
        with fail_lock:
            recent = [t for t in failures.get(ip, []) if now - t < LOGIN_WINDOW]
            failures[ip] = recent
            if len(recent) >= LOGIN_MAX_FAILURES:
                return err(429, "Too many attempts – try again in a few minutes.")
        if not _passkey_login_allowed():
            return err(404, "No passkey set up")
        credential = (request.get_json(silent=True) or {}).get("credential") or {}
        challenge = bytes.fromhex(session.pop("passkey_login", "") or "")
        stored = next((p for p in events.passkeys() if p["id"] == credential.get("id")), None)
        if not challenge or not stored:
            with fail_lock:
                failures.setdefault(ip, []).append(now)
            return err(401, "Unknown passkey")
        try:
            count = passkey.verify_authentication(request, credential, challenge, stored)
        except passkey.PasskeyError as e:
            with fail_lock:
                failures.setdefault(ip, []).append(now)
            LOG.warning("Failed passkey login from %s", ip)
            return err(401, str(e))
        events.use_passkey(stored["id"], count)
        session.clear()
        session["auth"] = True
        session.permanent = True
        LOG.info("Dashboard login with passkey '%s' from %s", stored["name"], ip)
        return jsonify(ok=True)

    @bp.errorhandler(404)
    def not_found(_e):
        return err(404, "Not found")

    app.register_blueprint(bp)
