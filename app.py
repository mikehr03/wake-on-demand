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
import http.client
import json
import ipaddress
import logging
import os
import re
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml
from flask import Flask, Response, jsonify, request

import dnswake
import family as family_mod
import gitbackup
import jobs as jobs_mod
import ledger as ledger_mod
import peer
import power
import predict as predict_mod
import smart as smart_mod
import timeplan
import tokens
from history import EventStore, HistoryConfig, LogBuffer, parse_history
from notify import Notifier, NotifyConfig, NotifyError, parse_notifications
from waiting_page import is_browser_navigation, render_waiting_page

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
API_PREFIXES = ("/forward-auth", "/check/", "/status", "/health", "/metrics", "/relay/", "/peer/", "/v1/",
                "/hook/")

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
class CalendarConfig:
    entity_id: str
    before_minutes: float = 10.0
    match: str = ""          # only events whose title contains this (case-insensitive)


@dataclass(frozen=True)
class PresenceConfig:
    entities: tuple[str, ...] = ()        # person.* / device_tracker.* – "home" = someone is home
    away_idle_minutes: float = 0.0        # shorter auto-sleep idle time while nobody is home
    wake_on_arrival: tuple[str, ...] = () # server keys to wake when the first person comes home


@dataclass(frozen=True)
class QuarantineConfig:
    """Clients (IP + app) with many false wakes may not wake for a while."""
    after: int = 3          # false wakes …
    days: float = 7.0       # … within this many days
    hours: float = 24.0     # blocked this long after the last one


@dataclass(frozen=True)
class PowerCycleConfig:
    """Last resort when a wake times out: switch the smart plug off and on again."""
    entity_id: str                        # switch.* in Home Assistant
    off_seconds: float = 15.0
    max_per_day: int = 1


@dataclass(frozen=True)
class QuietExcept:
    """Requests that still wake a server during its quiet hours (e.g. from the internal proxy)."""
    proxies: tuple = ()                   # ip_network of the asking proxy
    proxy_names: tuple[str, ...] = ()     # names from `proxies:` (lower case)
    clients: tuple = ()                   # ip_network of the client (X-Forwarded-For / X-Real-IP)
    text: tuple[str, ...] = ()            # as configured, for the dashboard

    def match(self, proxy_ip: str, proxy_name: str, client: str) -> str | None:
        """What made the request an exception, or None."""
        def addr(value: str):
            try:
                return ipaddress.ip_address((value or "").split("%")[0].strip())
            except ValueError:
                return None
        p, c = addr(proxy_ip), addr(client)
        if p and any(p in net for net in self.proxies):
            return f"proxy {proxy_name or proxy_ip}"
        if proxy_name and proxy_name.lower() in self.proxy_names:
            return f"proxy {proxy_name}"
        if c and any(c in net for net in self.clients):
            return f"client {client}"
        return None


def parse_quiet_except(raw: Any, where: str) -> QuietExcept | None:
    """{proxies: [192.168.7.67, "Zoraxy intern"], clients: [192.168.0.0/16]} – a plain list means proxies."""
    if not raw:
        return None
    if isinstance(raw, (str, list, tuple)):
        raw = {"proxies": raw}
    if not isinstance(raw, dict) or set(raw) - {"proxies", "clients"}:
        raise ConfigError(f"{where}.quiet_hours_except takes proxies and clients (lists of IPs, networks or "
                          "proxy names)")

    def items(value: Any) -> list[str]:
        if isinstance(value, str):
            value = re.split(r"[,\n]", value)
        return [str(v).strip() for v in value or [] if str(v).strip()]

    nets, names, clients, text = [], [], [], []
    for item in items(raw.get("proxies")):
        try:
            nets.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            names.append(item.lower())
        text.append(item)
    for item in items(raw.get("clients")):
        try:
            clients.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            raise ConfigError(f"{where}.quiet_hours_except.clients: '{item}' is not an IP address or network") \
                from None
        text.append(item)
    if not text:
        return None
    return QuietExcept(tuple(nets), tuple(names), tuple(clients), tuple(text))


@dataclass(frozen=True)
class UPSConfig:
    entity_id: str                        # e.g. binary_sensor.ups_on_battery or sensor.ups_status
    state: str = "on"                     # value that means "on battery" (NUT: OB, "OB DISCHRG" …)
    delay_minutes: float = 2.0
    servers: tuple[str, ...] = ()         # put these to sleep; empty = all with a sleep method


@dataclass(frozen=True)
class ReportConfig:
    weekly: bool = False
    monthly: bool = False
    time: int = 8 * 60                    # minutes since midnight
    weekday: int = 0                      # 0 = Monday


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
    quiet_hours: tuple[timeplan.Window, ...] = ()
    # PR3 options – all off unless configured
    wake_method: str = "wol"                         # wol | homeassistant | both
    ha_wake: power.HACall | None = None
    sleep: power.SleepConfig | None = None
    auto_sleep_minutes: float = 0.0                  # 0 = never put to sleep automatically
    wake_schedule: tuple[timeplan.Point, ...] = ()
    awake_warning_hours: float = 0.0                 # 0 = no warning
    depends_on: tuple[str, ...] = ()
    # PR4 options – all off unless configured
    busy_checks: tuple = ()                          # busy.BusyCheck
    power_sensor: str = ""                           # HA sensor in W, for energy/costs
    awake_above_watts: float = 0.0                   # >0: awake when the sensor reads more
    calendar: CalendarConfig | None = None
    backup_windows: tuple[timeplan.Window, ...] = ()
    wake_relay: power.RelayConfig | None = None
    power_cycle: PowerCycleConfig | None = None      # PR5
    quiet_hours_except: QuietExcept | None = None    # requests that still wake during quiet hours
    smart: Any = None                                # smart.SmartConfig: disk health after a wake
    predict: Any = None                              # predict.PredictConfig: learn when it is needed

    def in_quiet_hours(self, now: time.struct_time | None = None) -> bool:
        return timeplan.in_any(self.quiet_hours, now)

    @property
    def uses_wol(self) -> bool:
        return self.wake_method in ("wol", "both")

    @property
    def uses_ha_wake(self) -> bool:
        return self.wake_method in ("homeassistant", "both") and self.ha_wake is not None


@dataclass(frozen=True)
class Service:
    key: str
    name: str
    port: int
    server: str
    health_path: str = ""        # e.g. /health – service counts as up only when this answers < 400
    health_https: bool = False


@dataclass(frozen=True)
class Config:
    servers: dict[str, Server]
    services: dict[str, Service]
    host_service_map: dict[str, str] = field(default_factory=dict)
    ignore_wake_paths: tuple[str, ...] = ()
    ignore_wake_user_agents: tuple[str, ...] = ()
    api_token: str | None = None
    waiting_page: bool = True
    proxies: dict[str, str] = field(default_factory=dict)
    notifications: NotifyConfig = field(default_factory=NotifyConfig)
    homeassistant: power.HAConfig = field(default_factory=power.HAConfig)
    mqtt: Any = None             # mqtt_ha.MQTTConfig | None
    history: HistoryConfig = field(default_factory=HistoryConfig)
    price_per_kwh: float = 0.0
    currency: str = "€"
    presence: PresenceConfig | None = None
    reports: ReportConfig = field(default_factory=ReportConfig)
    boot_warning_factor: float = 0.0      # >0: warn when a boot takes this many times the median
    price_sensor: str = ""                # HA sensor with the current price per kWh (Tibber, aWATTar …)
    wake_limit_per_day: int = 0           # >0: a client (IP + User-Agent) may wake at most this often in 24 h
    ups: UPSConfig | None = None
    quiet_hours_except: QuietExcept | None = None   # default for servers without their own
    # 1.5
    api_tokens: tuple = ()                # tokens.ApiToken
    primary: Any = None                   # peer.PrimaryConfig: this instance follows another one
    update_check: bool = False            # look for new releases on GitHub (twice a day)
    waiting_title: str = ""               # own title / text / logo for the waiting page
    waiting_text: str = ""
    waiting_logo: str = ""
    group_servers: dict[str, tuple[str, ...]] = field(default_factory=dict)   # SSO group -> servers it may use
    # wake ledger and jobs
    false_wake_requests: int = 3          # a wake with at most this many real requests afterwards is a false wake
    jobs: dict = field(default_factory=dict)   # jobs.Job by key
    # after 1.5
    quarantine: QuarantineConfig | None = None
    client_names: dict[str, str] = field(default_factory=dict)   # IP -> name, for the dashboard
    family_page: Any = None               # family.FamilyConfig
    config_backup: Any = None             # gitbackup.BackupConfig
    dns_prewake: Any = None               # dnswake.DnsConfig: wake on a DNS lookup (AdGuard query log)

    def proxy_name(self, ip: str) -> str:
        return self.proxies.get(ip or "", "")

    def services_of(self, server_key: str) -> list[Service]:
        return [s for s in self.services.values() if s.server == server_key]

    def dependents_of(self, server_key: str) -> list[str]:
        return [k for k, s in self.servers.items() if server_key in s.depends_on]


def _normalize_mac(mac: str) -> str:
    cleaned = "".join(ch for ch in mac if ch.isalnum()).lower()
    if len(cleaned) != 12 or any(ch not in "0123456789abcdef" for ch in cleaned):
        raise ConfigError(f"Invalid MAC address: {mac!r}")
    return cleaned


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9_.-]+", "-", value.strip().lower()).strip("-") or "server"


def parse_quiet_hours(value: Any, where: str) -> tuple[timeplan.Window, ...]:
    try:
        return timeplan.parse_windows(value, f"{where}.quiet_hours")
    except timeplan.RuleError as err:
        raise ConfigError(str(err)) from None


def format_quiet_hours(hours: tuple[timeplan.Window, ...]) -> str:
    return "; ".join(str(w) for w in hours)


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
            quiet_hours=parse_quiet_hours(s.get("quiet_hours"), where),
            quiet_hours_except=parse_quiet_except(s.get("quiet_hours_except"), where),
            **_parse_server_options(s, where),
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
            health = str(v.get("health_path") or "").strip()
            if health and not health.startswith("/"):
                raise ConfigError(f"{vwhere}.health_path must start with / (e.g. /health)")
            services[vkey] = Service(vkey, str(v.get("name") or vkey), port, skey,
                                     health_path=health, health_https=bool(v.get("health_https", False)))
            for host in v.get("hosts") or []:
                add_host(host, vkey)

    if not services:
        raise ConfigError("At least one service is required.")
    _check_dependencies(servers)

    for host, svc in (raw.get("host_service_map") or {}).items():
        svc = str(svc).strip().lower()
        if svc not in services:
            raise ConfigError(f"host_service_map[{host}] points to unknown service '{svc}'")
        add_host(host, svc)

    fwd = raw.get("forward_auth") or {}
    token = env_token or raw.get("api_token") or None
    proxies = raw.get("proxies") or {}
    if not isinstance(proxies, dict):
        raise ConfigError("proxies must map IP addresses to names")
    try:
        notifications = parse_notifications(raw.get("notifications"))
    except NotifyError as err:
        raise ConfigError(str(err)) from None
    try:
        ha = power.parse_ha(raw.get("homeassistant"), os.environ.get("HASS_TOKEN"))
    except power.PowerError as err:
        raise ConfigError(str(err)) from None
    try:
        energy = raw.get("energy") or {}
        price = float(energy.get("price_per_kwh") or 0)
        currency = str(energy.get("currency") or "€")
        price_sensor = str(energy.get("price_sensor") or "").strip()
        wake_limit = int((raw.get("forward_auth") or {}).get("wake_limit_per_day") or 0)
        boot_factor = float((raw.get("boot_warning") or {}).get("factor") or 0)
    except (TypeError, ValueError, AttributeError):
        raise ConfigError("energy.price_per_kwh, boot_warning.factor and forward_auth.wake_limit_per_day "
                          "must be numbers") from None
    if wake_limit < 0:
        raise ConfigError("forward_auth.wake_limit_per_day must be 0 (off) or more")
    ups = _parse_ups(raw.get("ups"), servers)
    try:
        api_tokens = tokens.parse_tokens(raw.get("api_tokens"))
        primary = peer.parse_primary(raw.get("primary"))
    except (tokens.TokenError, peer.PeerError) as err:
        raise ConfigError(str(err)) from None
    try:
        false_wake_requests = int(fwd.get("false_wake_requests", 3))
        if false_wake_requests < 0:
            raise ValueError
    except (TypeError, ValueError):
        raise ConfigError("forward_auth.false_wake_requests must be a whole number (0 = off)") from None
    try:
        job_map = jobs_mod.parse_jobs(raw.get("jobs"), servers)
    except jobs_mod.JobError as err:
        raise ConfigError(str(err)) from None
    if any(st.type == "homeassistant" for j in job_map.values() for st in j.steps) and not ha.enabled:
        raise ConfigError("A job step uses Home Assistant – set homeassistant.url and token")
    quarantine = _parse_quarantine(fwd.get("quarantine"))
    names = fwd.get("client_names") or {}
    if not isinstance(names, dict):
        raise ConfigError("forward_auth.client_names must map IP addresses to names")
    try:
        family = family_mod.parse_family(raw.get("family_page"), servers)
        backup = gitbackup.parse_backup(raw.get("config_backup"))
        dns = dnswake.parse_dns(raw.get("dns_prewake"))
    except (family_mod.FamilyError, gitbackup.BackupError, dnswake.DnsError) as err:
        raise ConfigError(str(err)) from None
    group_servers = _parse_group_servers((raw.get("dashboard") or {}).get("group_servers"), servers)
    logo = str(fwd.get("waiting_page_logo") or "").strip()
    if logo and not logo.startswith(("https://", "http://", "/", "data:image/")):
        raise ConfigError("forward_auth.waiting_page_logo must be a URL (https://…) or a data:image URL")
    if (ups or price_sensor) and not ha.enabled:
        raise ConfigError("ups and energy.price_sensor use Home Assistant – set homeassistant.url and token")
    if boot_factor and boot_factor < 1.2:
        raise ConfigError("boot_warning.factor must be at least 1.2 (e.g. 2 = twice the usual boot time)")
    presence = _parse_presence(raw.get("presence"), servers)
    reports = _parse_reports(raw.get("reports"))
    if presence and not ha.enabled:
        raise ConfigError("presence uses Home Assistant – set homeassistant.url and token")
    for server in servers.values():
        needs_ha = (server.uses_ha_wake or (server.sleep and server.sleep.method == "homeassistant")
                    or server.power_sensor or server.calendar or server.power_cycle
                    or any(c.type == "homeassistant" for c in server.busy_checks))
        if needs_ha and not ha.enabled:
            raise ConfigError(f"servers.{server.key} uses Home Assistant – set homeassistant.url and token "
                              "(or the HASS_TOKEN environment variable)")
    try:
        history_cfg = parse_history(raw.get("history"))
    except ValueError as err:
        raise ConfigError(str(err)) from None
    from mqtt_ha import MQTTError, parse_mqtt
    try:
        mqtt_cfg = parse_mqtt(raw.get("mqtt"), os.environ.get("MQTT_PASSWORD"))
    except MQTTError as err:
        raise ConfigError(str(err)) from None
    return Config(
        servers=servers,
        services=services,
        host_service_map=host_map,
        ignore_wake_paths=tuple(str(p).strip().lower() for p in fwd.get("ignore_wake_paths") or [] if str(p).strip()),
        ignore_wake_user_agents=tuple(
            str(u).strip().lower() for u in fwd.get("ignore_wake_user_agents") or [] if str(u).strip()
        ),
        api_token=str(token) if token else None,
        waiting_page=bool(fwd.get("waiting_page", True)),
        proxies={str(k).strip(): str(v).strip() for k, v in proxies.items() if str(k).strip()},
        notifications=notifications,
        homeassistant=ha,
        mqtt=mqtt_cfg,
        history=history_cfg,
        price_per_kwh=price,
        currency=currency,
        presence=presence,
        reports=reports,
        boot_warning_factor=boot_factor,
        price_sensor=price_sensor,
        wake_limit_per_day=wake_limit,
        ups=ups,
        quiet_hours_except=parse_quiet_except(fwd.get("quiet_hours_except"), "forward_auth"),
        api_tokens=api_tokens,
        primary=primary,
        update_check=bool(raw.get("update_check", False)),
        waiting_title=str(fwd.get("waiting_page_title") or "").strip()[:120],
        waiting_text=str(fwd.get("waiting_page_text") or "").strip()[:500],
        waiting_logo=logo,
        group_servers=group_servers,
        false_wake_requests=false_wake_requests,
        jobs=job_map,
        quarantine=quarantine,
        client_names={str(k).strip(): str(v).strip()[:60] for k, v in names.items() if str(k).strip()},
        family_page=family,
        config_backup=backup,
        dns_prewake=dns,
    )


def _parse_quarantine(raw: Any) -> QuarantineConfig | None:
    """forward_auth.quarantine: {after: 3, days: 7, hours: 24} – off when missing or after is 0."""
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise ConfigError("forward_auth.quarantine must be a mapping (after, days, hours)")
    try:
        q = QuarantineConfig(int(raw.get("after", 3)), float(raw.get("days", 7)), float(raw.get("hours", 24)))
    except (TypeError, ValueError):
        raise ConfigError("forward_auth.quarantine: after, days and hours must be numbers") from None
    if q.after <= 0:
        return None
    if q.days <= 0 or q.hours <= 0:
        raise ConfigError("forward_auth.quarantine: days and hours must be more than 0")
    return q


def _parse_group_servers(raw: Any, servers: dict) -> dict[str, tuple[str, ...]]:
    """dashboard.group_servers: {family: [big]} – SSO groups that may only use these servers."""
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError("dashboard.group_servers must map a group to a list of servers")
    out = {}
    for group, keys in raw.items():
        if isinstance(keys, str):
            keys = [k for k in re.split(r"[,\s]+", keys) if k]
        keys = tuple(str(k).strip().lower() for k in keys or [] if str(k).strip())
        for k in keys:
            if k not in servers:
                raise ConfigError(f"dashboard.group_servers.{group}: unknown server '{k}'")
        if str(group).strip():
            out[str(group).strip().lower()] = keys
    return out


def _parse_ups(raw: Any, servers: dict) -> UPSConfig | None:
    if not raw:
        return None
    if not isinstance(raw, dict) or not str(raw.get("entity_id") or "").strip():
        raise ConfigError("ups needs entity_id (the Home Assistant entity that says the UPS is on battery)")
    keys = raw.get("servers") or []
    if isinstance(keys, str):
        keys = [k for k in re.split(r"[,\s]+", keys) if k]
    keys = tuple(str(k).strip().lower() for k in keys)
    for k in keys:
        if k not in servers:
            raise ConfigError(f"ups.servers: unknown server '{k}'")
    delay = _float_opt(raw, "delay_minutes", "ups") if raw.get("delay_minutes") is not None else 2.0
    return UPSConfig(str(raw["entity_id"]).strip(), str(raw.get("state", "on")).strip(), delay, keys)


def _parse_presence(raw: Any, servers: dict) -> PresenceConfig | None:
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise ConfigError("presence must be a mapping (entities, away_idle_minutes, wake_on_arrival)")
    ents = raw.get("entities") or []
    if isinstance(ents, str):
        ents = [e for e in re.split(r"[,\s]+", ents) if e]
    ents = tuple(str(e).strip() for e in ents if str(e).strip())
    if not ents:
        return None
    arrive = raw.get("wake_on_arrival") or []
    if isinstance(arrive, str):
        arrive = [a for a in re.split(r"[,\s]+", arrive) if a]
    arrive = tuple(str(a).strip().lower() for a in arrive)
    for a in arrive:
        if a not in servers:
            raise ConfigError(f"presence.wake_on_arrival: unknown server '{a}'")
    return PresenceConfig(ents, _float_opt(raw, "away_idle_minutes", "presence"), arrive)


def _parse_reports(raw: Any) -> ReportConfig:
    if not raw:
        return ReportConfig()
    if not isinstance(raw, dict):
        raise ConfigError("reports must be a mapping (weekly, monthly, time, weekday)")
    try:
        point = timeplan.parse_points(str(raw.get("time") or "08:00"), "reports.time")[0]
        day = timeplan.parse_days(str(raw.get("weekday") or "mon"))
    except (timeplan.RuleError, IndexError) as err:
        raise ConfigError(f"reports: {err}") from None
    if len(day) != 1:
        raise ConfigError("reports.weekday must be one day, e.g. mon")
    return ReportConfig(bool(raw.get("weekly")), bool(raw.get("monthly")), point.minute, next(iter(day)))


def _float_opt(raw: dict, key: str, where: str) -> float:
    try:
        value = float(raw.get(key) or 0)
    except (TypeError, ValueError):
        raise ConfigError(f"{where}.{key} must be a number") from None
    if value < 0:
        raise ConfigError(f"{where}.{key} must not be negative")
    return value


def _parse_server_options(s: dict, where: str) -> dict:
    """The optional PR3 settings of one server."""
    method = str(s.get("wake_method") or "wol").strip().lower()
    if method not in power.WAKE_METHODS:
        raise ConfigError(f"{where}.wake_method must be one of {', '.join(power.WAKE_METHODS)}")
    try:
        ha_wake = power.parse_ha_call(s.get("ha_wake"), f"{where}.ha_wake")
        sleep = power.parse_sleep(s.get("sleep"), f"{where}.sleep")
        schedule = timeplan.parse_points(s.get("wake_schedule"), f"{where}.wake_schedule")
    except (power.PowerError, timeplan.RuleError) as err:
        raise ConfigError(str(err)) from None
    if method != "wol" and not ha_wake:
        raise ConfigError(f"{where}.ha_wake.service is required for wake_method {method}")
    auto = s.get("auto_sleep") or {}
    if not isinstance(auto, dict):
        raise ConfigError(f"{where}.auto_sleep must be a mapping (idle_minutes: 60)")
    idle = _float_opt(auto, "idle_minutes", f"{where}.auto_sleep")
    if idle and not sleep:
        raise ConfigError(f"{where}.auto_sleep needs a sleep method ({where}.sleep)")
    deps = s.get("depends_on") or []
    if isinstance(deps, str):
        deps = [d for d in re.split(r"[,\s]+", deps) if d]
    try:
        from busy import parse_busy
        checks = parse_busy(s.get("busy_checks"), f"{where}.busy_checks")
        backups = timeplan.parse_windows(s.get("backup_windows"), f"{where}.backup_windows")
        relay = power.parse_relay(s.get("wake_relay"), f"{where}.wake_relay")
    except (power.PowerError, timeplan.RuleError) as err:
        raise ConfigError(str(err)) from None
    pc = s.get("power_cycle")
    power_cycle = None
    if isinstance(pc, str):
        pc = {"entity_id": pc}
    if pc:
        if not isinstance(pc, dict) or not str(pc.get("entity_id") or "").startswith(("switch.", "input_boolean.")):
            raise ConfigError(f"{where}.power_cycle.entity_id must be a switch, e.g. switch.big_plug")
        try:
            off = float(pc.get("off_seconds") or 15)
            per_day = int(pc.get("max_per_day") if pc.get("max_per_day") is not None else 1)
        except (TypeError, ValueError):
            raise ConfigError(f"{where}.power_cycle: off_seconds and max_per_day must be numbers") from None
        if not 3 <= off <= 300 or per_day < 1:
            raise ConfigError(f"{where}.power_cycle: off_seconds 3–300, max_per_day at least 1")
        power_cycle = PowerCycleConfig(str(pc["entity_id"]).strip(), off, per_day)
    cal = s.get("calendar")
    calendar = None
    if isinstance(cal, str):
        cal = {"entity_id": cal}
    if cal:
        if not isinstance(cal, dict) or not str(cal.get("entity_id") or "").startswith("calendar."):
            raise ConfigError(f"{where}.calendar.entity_id must be a calendar entity, e.g. calendar.movie_night")
        calendar = CalendarConfig(str(cal["entity_id"]).strip(), _float_opt(cal, "before_minutes", where) or
                                  (10.0 if "before_minutes" not in cal else 0.0), str(cal.get("match") or "").strip())
    try:
        smart = smart_mod.parse_smart(s.get("smart"), f"{where}.smart", sleep)
    except smart_mod.SmartError as err:
        raise ConfigError(str(err)) from None
    try:
        pred = predict_mod.parse_predict(s.get("predict"), f"{where}.predict")
    except predict_mod.PredictError as err:
        raise ConfigError(str(err)) from None
    if pred and pred.early_sleep_minutes and not sleep:
        raise ConfigError(f"{where}.predict.early_sleep_minutes needs a sleep method ({where}.sleep)")
    return dict(
        smart=smart, predict=pred,
        busy_checks=checks, power_sensor=str(s.get("power_sensor") or "").strip(),
        awake_above_watts=_float_opt(s, "awake_above_watts", where), calendar=calendar,
        backup_windows=backups, wake_relay=relay, power_cycle=power_cycle,
        wake_method=method, ha_wake=ha_wake, sleep=sleep, auto_sleep_minutes=idle,
        wake_schedule=schedule, awake_warning_hours=_float_opt(s, "awake_warning_hours", where),
        depends_on=tuple(str(d).strip().lower() for d in deps if str(d).strip()),
    )


def peer_list(events: Any) -> list[dict]:
    """Instances and Zoraxy plugins that talked to this one (newest first)."""
    out = []
    for key in events.kv_keys("peer_seen:"):
        try:
            rec = json.loads(events.kv_get(key, "") or "{}")
        except ValueError:
            continue
        out.append({"name": key.split(":", 1)[1], "ip": rec.get("ip", ""), "last": rec.get("ts"),
                    "kind": rec.get("kind") or "instance", "version": rec.get("version") or "",
                    "last_ask": rec.get("asked"), "asks": rec.get("asks") or 0})
    return sorted(out, key=lambda p: -(p["last"] or 0))


def _check_dependencies(servers: dict[str, Server]) -> None:
    for key, server in servers.items():
        for dep in server.depends_on:
            if dep not in servers:
                raise ConfigError(f"servers.{key}.depends_on: unknown server '{dep}'")
            if dep == key:
                raise ConfigError(f"servers.{key}.depends_on: a server cannot depend on itself")

    def visit(key: str, path: tuple[str, ...]) -> None:
        if key in path:
            raise ConfigError("Circular depends_on: " + " → ".join((*path, key)))
        for dep in servers[key].depends_on:
            visit(dep, (*path, key))

    for key in servers:
        visit(key, ())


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
def http_healthy(ip: str, svc: Service, timeout: float = 2.0) -> bool:
    conn_cls = http.client.HTTPSConnection if svc.health_https else http.client.HTTPConnection
    kwargs: dict[str, Any] = {"timeout": timeout}
    if svc.health_https:  # internal services often use self-signed certificates
        kwargs["context"] = ssl._create_unverified_context()  # noqa: S323
    conn = conn_cls(ip, svc.port, **kwargs)
    try:
        conn.request("GET", svc.health_path, headers={"User-Agent": "wake-on-demand-healthcheck"})
        status = conn.getresponse().status
        return 200 <= status < 400
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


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
        self._reachable_until: dict[str, float] = {}
        self._background: set[str] = set()
        self.ha = power.HAConfig()
        self.before_wake: Callable[[], None] | None = None

    def update(self, server: Server) -> None:
        """Apply a new config for this server and keep the wake state."""
        with self._lock:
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

    def service_up(self, svc: Service, timeout: float = 1.0) -> bool:
        """Port answers – and, with a health_path, the HTTP check says the app is ready.

        The HTTP check avoids the short 502 phase where e.g. Jellyfin already
        listens on its port but still answers 503 while it starts."""
        if not self.port_open(svc.port, timeout):
            return False
        if not svc.health_path:
            return True
        return http_healthy(self.server.ip, svc, timeout=max(timeout, 2.0))

    def is_reachable(self, svc: Service, *, use_cache: bool = True) -> bool:
        now = time.monotonic()
        if use_cache and self._reachable_until.get(svc.key, 0.0) > now:
            return True
        ok = self.service_up(svc)
        if ok:
            self._reachable_until[svc.key] = now + self.server.reachable_cache_seconds
        else:
            self._reachable_until.pop(svc.key, None)
        return ok

    def forget_reachable(self) -> None:
        self._reachable_until.clear()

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

    def send_wake(self) -> None:
        """Magic packet and/or Home Assistant call, as configured. Errors are logged."""
        s = self.server
        if s.uses_wol and s.wake_relay:
            try:
                power.relay_wake(s.wake_relay, s.mac, s.broadcast, s.wake_port, s.wake_packets)
                LOG.info("Wake of %s relayed through %s", s.name, s.wake_relay.url)
            except Exception as err:  # noqa: BLE001
                LOG.warning("Relay %s for %s failed: %s", s.wake_relay.url, s.name, err)
        elif s.uses_wol:
            try:
                self.send_magic_packets()
            except OSError:
                LOG.exception("Failed to send magic packet to %s", s.name)
        if s.uses_ha_wake:
            try:
                power.call_ha(self.ha, s.ha_wake)
                LOG.info("Home Assistant %s called to wake %s", s.ha_wake, s.name)
            except Exception as err:  # noqa: BLE001 - network errors must not break waking
                LOG.warning("Home Assistant wake for %s failed: %s", s.name, err)

    def wait_only(self, svc: Service) -> tuple[bool, float]:
        """Wait without sending anything (another instance sends the packets)."""
        with self._lock:
            self.waiting += 1
        try:
            return self.wait_for(svc)
        finally:
            with self._lock:
                self.waiting -= 1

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
        self.send_wake()
        return True

    def wait_for(self, svc: Service) -> tuple[bool, float]:
        start = time.monotonic()
        deadline = start + self.server.timeout
        while time.monotonic() < deadline:
            if self.is_reachable(svc, use_cache=False):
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
        if self.is_reachable(svc):
            return True, 0.0, False, None
        LOG.info("%s is down – starting wake of %s", svc.name, self.server.name)
        if self.before_wake and self.server.depends_on and not self.cooldown_left:
            self.before_wake()   # wakes the servers this one depends on, and waits for them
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


    def start_background_wake(self, svc: Service, on_wake: Callable[[], Any] | None = None,
                              on_done: Callable[[bool, float, Any], None] | None = None) -> None:
        """Wake without holding the caller (used for the browser waiting page)."""
        with self._lock:
            if svc.key in self._background:
                return
            self._background.add(svc.key)

        def run() -> None:
            try:
                ok, elapsed, _sent, token = self.wake_and_wait(svc, on_wake)
                if on_done:
                    on_done(ok, elapsed, token)
            finally:
                with self._lock:
                    self._background.discard(svc.key)

        threading.Thread(target=run, daemon=True, name=f"wake-{svc.key}").start()

    @property
    def wake_started_at(self) -> float | None:
        return self.last_wake_at


class State:
    """Current config plus one Waker per server; swapped atomically on reload.

    Also the place where wakes and sleeps are started from (requests, dashboard,
    schedule, Home Assistant), so history, notifications and MQTT stay in step."""

    def __init__(self, cfg: Config, config_path: Path | None = None, *,
                 events: EventStore | None = None, notifier: Notifier | None = None) -> None:
        self._lock = threading.Lock()
        self.cfg = cfg
        self.config_path = config_path
        self.events = events or EventStore(":memory:")
        self.notifier = notifier or Notifier(lambda: self.cfg.notifications)
        self.runtime = Runtime(self.events)
        self.started = time.time()
        self.activity: dict[str, float] = {}      # server -> last real request (wall clock)
        self.sleeping_since: dict[str, float] = {}  # server -> when we sent it to sleep
        self.listeners: list[Callable[[str, str, dict], None]] = []   # (event, server, data)
        self.on_battery = False                   # UPS reports "on battery" (set by the background loop)
        self.wakers: dict[str, Waker] = {}
        self.peer = peer.PeerClient()             # used when this instance follows a primary
        self.peer_typical: dict[str, float] = {}  # boot time the primary reported
        self.ledger = ledger_mod.Ledger(self.events)   # what each wake cost, false wakes
        self.ledger.on_close = self._ledger_closed
        self.jobs = jobs_mod.JobRunner(self)
        self._smart_running: set[str] = set()
        self._models: dict[str, tuple[float, Any]] = {}   # server -> (built at, predict.Model)
        self._dns_woken: dict[str, float] = {}            # server -> last wake from a DNS lookup
        self.apply(cfg)

    def apply(self, cfg: Config) -> None:
        with self._lock:
            wakers = {}
            for key, server in cfg.servers.items():
                w = self.wakers.get(key)
                if w is None:
                    w = Waker(server)
                else:
                    w.update(server)
                w.ha = cfg.homeassistant
                w.before_wake = lambda key=key: self.wake_dependencies(key)
                wakers[key] = w
            self.wakers = wakers
            self.cfg = cfg
        self.events.set_retention(cfg.history)
        self.events.fixed_price = cfg.price_per_kwh
        self.ledger.threshold = cfg.false_wake_requests

    def snapshot(self) -> tuple[Config, dict[str, Waker]]:
        with self._lock:
            return self.cfg, self.wakers

    def waker_for(self, svc: Service) -> Waker:
        return self.snapshot()[1][svc.server]

    # -- runtime switches (dashboard / Home Assistant) ------------------------ #
    def quiet_now(self, server: Server) -> bool:
        return self.runtime.enabled(server.key, "quiet_hours") and server.in_quiet_hours()

    def keep_awake_left(self, key: str) -> float:
        return max(0.0, self.runtime.keep_awake_until(key) - time.time())

    def note_activity(self, key: str) -> None:
        self.activity[key] = time.time()
        self.sleeping_since.pop(key, None)

    def idle_seconds(self, key: str) -> float:
        w = self.wakers.get(key)
        last = max(self.activity.get(key, 0.0), self.started, (w.last_wake_at or 0.0) if w else 0.0)
        return max(0.0, time.time() - last)

    def _emit(self, event: str, server: str, **data: Any) -> None:
        for fn in list(self.listeners):
            try:
                fn(event, server, data)
            except Exception:  # noqa: BLE001 - a listener must never break waking
                LOG.exception("Event listener failed")

    # -- wake ---------------------------------------------------------------- #
    def begin_wake(self, svc: Service, **trigger: Any) -> int:
        """Called once per wake that actually sent packets."""
        event_id = self.events.start_wake(svc, **trigger)
        self.ledger.begin(svc.server, event_id, source=trigger.get("source", "request"), path=trigger.get("path", ""))
        server = self.cfg.servers.get(svc.server)
        self.sleeping_since.pop(svc.server, None)
        what = trigger.get("source", "request")
        if what == "request":
            what = f"{trigger.get('host', '')}{trigger.get('path', '')}"
        self.notifier.notify("wake", server=server.name if server else svc.server, service=svc.name, trigger=what,
                             server_key=svc.server, can_sleep=bool(server and server.sleep))
        self._emit("wake", svc.server, service=svc.key, trigger=what)
        return event_id

    def finish_wake(self, svc: Service, event_id: int | None, ok: bool, elapsed: float) -> None:
        if event_id is None:
            return
        self.events.finish_wake(event_id, ok, elapsed)
        server = self.cfg.servers.get(svc.server)
        name = server.name if server else svc.server
        self.notifier.notify("ready" if ok else "timeout", server=name, service=svc.name, seconds=round(elapsed, 1),
                             server_key=svc.server, can_sleep=bool(server and server.sleep))
        self._emit("ready" if ok else "timeout", svc.server, service=svc.key, seconds=round(elapsed, 1))
        factor = self.cfg.boot_warning_factor
        if ok and factor:
            median, n = self.events.boot_median(svc.server, exclude_id=event_id)
            if median and n >= 5 and elapsed > factor * median and elapsed - median > 15:
                LOG.warning("%s took %.0f s to boot – usually %.0f s", name, elapsed, median)
                self.events.record_warning(svc.server, f"slow boot {elapsed:.0f} s (usually {median:.0f} s)")
                self.notifier.notify("slow_boot", server=name, service=svc.name, seconds=round(elapsed),
                                     median=round(median))
                self._emit("slow_boot", svc.server, seconds=round(elapsed), median=round(median))
        if not ok and server and server.power_cycle:
            self.maybe_power_cycle(server, svc)
        if ok and server and server.smart:
            self.maybe_check_disks(svc.server, delay=30)

    # -- quarantine: clients that keep waking the server for nothing ------------- #
    def _release_key(self, client: str, user_agent: str) -> str:
        return f"quarantine:release:{client}|{user_agent}"[:600]

    def quarantine_status(self, client: str, user_agent: str, now: float | None = None) -> tuple[int, float | None]:
        """(false wakes that count, blocked until – None when the client may wake)."""
        q = self.cfg.quarantine
        if not q:
            return 0, None
        now = time.time() if now is None else now
        released = float(self.events.kv_get(self._release_key(client, user_agent), "0") or 0)
        n, last = self.events.false_wakes_of(client, user_agent, max(now - q.days * 86400, released))
        if n >= q.after and last and now < last + q.hours * 3600:
            return n, last + q.hours * 3600
        return n, None

    def quarantined(self, now: float | None = None) -> list[dict]:
        q = self.cfg.quarantine
        if not q:
            return []
        now = time.time() if now is None else now
        out = []
        for g in self.events.false_wake_groups(q.after, now - q.days * 86400):
            n, until = self.quarantine_status(g["client"], g["user_agent"], now)
            if until:
                out.append({**g, "count": n, "until": until, "name": self.cfg.client_names.get(g["client"], "")})
        return out

    def release_quarantine(self, client: str, user_agent: str) -> None:
        self.events.kv_set(self._release_key(client, user_agent), repr(time.time()))

    def _ledger_closed(self, session: Any, verdict: str) -> None:
        q = self.cfg.quarantine
        if verdict != "false" or not q:
            return
        ev = self.events.wake_event(session.event_id)
        if not ev or not ev.get("client"):
            return
        n, until = self.quarantine_status(ev["client"], ev.get("user_agent") or "")
        if until and n == q.after:
            from history import ua_family
            name = self.cfg.client_names.get(ev["client"]) or ev["client"]
            app_name = ua_family(ev.get("user_agent") or "")
            who = f"{name} ({app_name})" if app_name else name
            server = self.cfg.servers.get(session.server)
            LOG.warning("%s caused %d false wakes – it may not wake %s for %g h", who, n,
                        server.name if server else session.server, q.hours)
            self.events.record_warning(session.server, f"quarantine: {who} ({n} false wakes)")
            self.notifier.notify("quarantine", client=who, server=server.name if server else session.server,
                                 count=n, hours=f"{q.hours:g}")
            self._emit("quarantine", session.server, client=ev["client"], count=n, until=until)

    # -- wake on a DNS lookup ------------------------------------------------- #
    def dns_wake(self, host: str, client: str, now: float | None = None) -> str | None:
        """A client resolved host: wake its server like a request would. Returns the service key."""
        cfg = self.cfg
        now = now or time.time()
        svc_key = cfg.host_service_map.get(host)
        if not svc_key:
            return None
        svc = cfg.services[svc_key]
        server = cfg.servers[svc.server]
        if now - self._dns_woken.get(svc.server, 0) < dnswake.REPEAT:
            return None
        waker = self.waker_for(svc)
        if waker.waiting or waker._background or waker.is_reachable(svc):
            self._dns_woken[svc.server] = now
            return None
        reason = None
        if self.quiet_now(server):
            exc = server.quiet_hours_except or cfg.quiet_hours_except
            if not (exc and exc.match("", "", client)):
                reason = "quiet hours"
        if not reason and self.on_battery:
            reason = "on battery (UPS)"
        if not reason and cfg.wake_limit_per_day and \
                self.events.client_wakes(client, "", now - 86400) >= cfg.wake_limit_per_day:
            reason = f"wake limit {cfg.wake_limit_per_day}/day"
        if not reason and cfg.quarantine and self.quarantine_status(client, "", now)[1]:
            reason = "quarantine"
        self._dns_woken[svc.server] = now
        if reason:
            LOG.info("DNS lookup of %s by %s – not waking %s (%s)", host, client, server.name, reason)
            return None
        LOG.info("DNS lookup of %s by %s – waking %s", host, client, server.name)
        self.note_activity(svc.server)
        self.wake_service(svc, source="dns", client=client, host=host, wait=False)
        return svc.key

    # -- sleep prediction ----------------------------------------------------- #
    def prediction_model(self, key: str, now: float | None = None) -> Any:
        """The usage model of a server (rebuilt every 15 minutes), None without predict."""
        server = self.cfg.servers.get(key)
        if not server or not server.predict:
            return None
        now = now or time.time()
        built, model = self._models.get(key, (0.0, None))
        if model is None or now - built > 900 or model.weeks > server.predict.weeks:
            wakes = self.events.used_wakes(server.predict.weeks, now).get(key, [])
            model = predict_mod.build(wakes, server.predict.weeks, now, self.events.first_event_ts())
            self._models[key] = (now, model)
        return model

    def prediction(self, key: str, now: float | None = None) -> dict | None:
        server = self.cfg.servers.get(key)
        model = self.prediction_model(key, now)
        if model is None:
            return None
        now = now or time.time()
        p = server.predict
        nxt = predict_mod.next_use(model, now, p.min_share)
        return {"weeks": model.weeks, "next_use": nxt["at"] if nxt else None,
                "next_share": nxt["share"] if nxt else None,
                "usual": predict_mod.usual_times(model, p.min_share), "min_share": p.min_share,
                "grid": model.grid(),
                "quiet_ahead": predict_mod.quiet_ahead(model, now, low_share=p.low_share),
                "prewake": p.prewake, "early_sleep_minutes": p.early_sleep_minutes}

    # -- disk health after a wake --------------------------------------------- #
    def smart_result(self, key: str) -> dict | None:
        try:
            return json.loads(self.events.kv_get(f"smart:{key}", "") or "null")
        except ValueError:
            return None

    def maybe_check_disks(self, key: str, *, force: bool = False, delay: float = 0,
                          wait: bool = False) -> dict | None:
        server = self.cfg.servers.get(key)
        if not server or not server.smart:
            return None
        last = self.smart_result(key)
        if not force and last and time.time() - last.get("ts", 0) < server.smart.min_hours * 3600:
            return None
        with self._lock:
            if key in self._smart_running:
                return None
            self._smart_running.add(key)
        box: dict = {}

        def run() -> None:
            try:
                if delay:
                    time.sleep(delay)
                result = smart_mod.check(server, last)
                box["result"] = result
                self.events.kv_set(f"smart:{key}", json.dumps(result))
                new = sorted(set(result["warnings"]) - set((last or {}).get("warnings") or []))
                if result["warnings"]:
                    LOG.warning("Disks of %s: %s", server.name, "; ".join(result["warnings"]))
                if new:
                    self.events.record_warning(key, "disks: " + "; ".join(new)[:400])
                    self.notifier.notify("disk_warning", server=server.name, warnings="\n".join(new))
                elif result["error"] and not result["disks"]:
                    LOG.warning("Disk check of %s failed: %s", server.name, result["error"])
                self._emit("disks", key, ok=result["ok"], warnings=result["warnings"])
            finally:
                with self._lock:
                    self._smart_running.discard(key)

        t = threading.Thread(target=run, daemon=True, name=f"smart-{key}")
        t.start()
        if wait:
            t.join()
            return box.get("result")
        return None

    # -- config backup to Git ------------------------------------------------- #
    def backup_config(self, text: str, detail: str, mask: Callable[[str], str], *, wait: bool = False) -> dict | None:
        cfg = self.cfg.config_backup
        if not cfg or not text:
            return None
        content = text if cfg.secrets else mask(text)
        box: dict = {}

        def run() -> None:
            entry = {"ts": round(time.time()), "detail": detail}
            try:
                entry.update(ok=True, result=gitbackup.push(cfg, content, f"wake-on-demand: {detail}"))
                LOG.info("Config backed up to %s (%s)", cfg.web_url, entry["result"])
            except gitbackup.BackupError as err:
                entry.update(ok=False, error=str(err))
                LOG.warning("Config backup to %s failed: %s", cfg.web_url, err)
            self.events.kv_set("config_backup:last", json.dumps(entry))
            box["entry"] = entry

        if wait:
            run()
            return box.get("entry")
        threading.Thread(target=run, daemon=True, name="config-backup").start()
        return None

    def backup_status(self) -> dict | None:
        try:
            return json.loads(self.events.kv_get("config_backup:last", "") or "null")
        except ValueError:
            return None

    # -- last resort: power cycle through a smart plug ------------------------ #
    def maybe_power_cycle(self, server: Server, svc: Service) -> bool:
        pc = server.power_cycle
        if not pc or not self.cfg.homeassistant.enabled or self.on_battery:
            return False
        day = time.strftime("%Y-%m-%d")
        kv = f"power_cycle:{server.key}"
        last_day, _, count = self.events.kv_get(kv, "").partition("|")
        done = int(count or 0) if last_day == day else 0
        if done >= pc.max_per_day:
            LOG.warning("%s did not wake – power cycle limit (%d/day) reached", server.name, pc.max_per_day)
            return False
        self.events.kv_set(kv, f"{day}|{done + 1}")
        ha = self.cfg.homeassistant
        domain = pc.entity_id.split(".", 1)[0]

        def run() -> None:
            LOG.warning("%s did not wake – switching %s off for %.0f s", server.name, pc.entity_id, pc.off_seconds)
            self.events.record_warning(server.key, f"power cycle via {pc.entity_id}")
            self.notifier.notify("power_cycle", server=server.name, entity=pc.entity_id)
            self._emit("power_cycle", server.key, entity=pc.entity_id)
            self.audit("wake-on-demand", "power_cycle", server.key, pc.entity_id)
            try:
                power.call_ha(ha, power.HACall(f"{domain}.turn_off", pc.entity_id))
                time.sleep(pc.off_seconds)
                power.call_ha(ha, power.HACall(f"{domain}.turn_on", pc.entity_id))
            except Exception as err:  # noqa: BLE001
                LOG.warning("Power cycle of %s failed: %s", server.name, err)
                return
            time.sleep(5)   # let the PSU settle before the magic packet
            self.wakers[server.key]._last_wake = 0.0   # allow new packets right away
            self.wake_service(svc, source="power_cycle", wait=False)

        threading.Thread(target=run, daemon=True, name=f"power-cycle-{server.key}").start()
        return True

    # -- audit ----------------------------------------------------------------- #
    def audit(self, user: str, action: str, server: str = "", detail: str = "") -> None:
        self.events.record_audit(user, action, server, detail)

    def typical_boot(self, server: str) -> float | None:
        """Usual boot time: median of the last wakes, else what the primary said, else the last one."""
        median, n = self.events.boot_median(server)
        if median and n >= 3:
            return median
        w = self.wakers.get(server)
        return self.peer_typical.get(server) or (w.last_boot_seconds if w else None)

    def ask_primary(self, svc: Service, **trigger: Any) -> dict | None:
        """Follower: let the primary wake. None = no primary or not reachable (wake yourself)."""
        cfg = self.cfg
        if not cfg.primary:
            return None
        try:
            res = self.peer.wake(cfg.primary, svc.server, svc.key,
                                 **{k: str(trigger.get(k) or "") for k in ("host", "path", "user_agent", "client",
                                                                           "source")})
        except peer.PeerError as err:
            LOG.warning("Primary %s: %s – waking %s from here", cfg.primary.url, err, svc.name)
            return None
        status = res.get("status")
        if status not in ("up", "waking", "blocked"):
            LOG.warning("Primary answered %r for %s – waking from here", status, svc.name)
            return None
        w = self.wakers.get(svc.server)
        if w and status == "waking" and res.get("started_at"):
            w.last_wake_at = float(res["started_at"])
        if res.get("typical"):
            self.peer_typical[svc.server] = float(res["typical"])
        return res

    def wake_service(self, svc: Service, *, source: str, client: str = "", wait: bool = True,
                     host: str = "") -> tuple[bool, float, bool] | None:
        """Wake for dashboard, schedule, Home Assistant, a DNS lookup or a dependency."""
        waker = self.waker_for(svc)
        res = self.ask_primary(svc, source=source, client=client, host=host)
        if res is not None and res.get("status") != "blocked":
            if not wait:
                return None
            ok, elapsed = waker.wait_only(svc)
            return ok, elapsed, False
        if not wait:
            waker.start_background_wake(
                svc, on_wake=lambda: self.begin_wake(svc, source=source, client=client, host=host),
                on_done=lambda ok, elapsed, event_id: self.finish_wake(svc, event_id, ok, elapsed))
            return None
        ok, elapsed, sent, event_id = waker.wake_and_wait(
            svc, on_wake=lambda: self.begin_wake(svc, source=source, client=client))
        self.finish_wake(svc, event_id, ok, elapsed)
        return ok, elapsed, sent

    def wake_server(self, key: str, *, source: str, client: str = "", wait: bool = False) -> bool:
        cfg, wakers = self.snapshot()
        if key not in cfg.servers:
            return False
        services = cfg.services_of(key)
        if services:
            self.wake_service(services[0], source=source, client=client, wait=wait)
        else:  # a server without services: just send the packets
            wakers[key].send_wake()
        return True

    def wake_dependencies(self, key: str) -> None:
        cfg = self.cfg
        for dep in cfg.servers[key].depends_on:
            services = cfg.services_of(dep)
            LOG.info("%s depends on %s – waking it first", cfg.servers[key].name, cfg.servers[dep].name)
            if not services:
                self.wakers[dep].send_wake()
                continue
            result = self.wake_service(services[0], source="dependency", wait=True)
            if result and not result[0]:
                LOG.warning("Dependency %s did not come up – waking %s anyway", cfg.servers[dep].name,
                            cfg.servers[key].name)

    # -- sleep --------------------------------------------------------------- #
    def sleep_server(self, key: str, *, source: str, reason: str = "") -> tuple[bool, str]:
        cfg, wakers = self.snapshot()
        server = cfg.servers.get(key)
        if not server or not server.sleep:
            return False, "No sleep method configured for this server"
        LOG.info("Putting %s to sleep (%s%s) via %s", server.name, source, f", {reason}" if reason else "",
                 server.sleep.method)
        try:
            power.put_to_sleep(server.sleep, server.ip, cfg.homeassistant)
        except Exception as err:  # noqa: BLE001
            msg = str(err) or err.__class__.__name__
            LOG.warning("Sleep for %s failed: %s", server.name, msg)
            self.events.record_sleep(key, source, ok=False, reason=msg)
            self.notifier.notify("sleep_failed", server=server.name, error=msg)
            self._emit("sleep_failed", key, error=msg)
            return False, msg
        wakers[key].forget_reachable()
        self.sleeping_since[key] = time.time()
        self.runtime.set_keep_awake(key, 0)
        self.events.record_sleep(key, source, ok=True, reason=reason)
        self.notifier.notify("sleep", server=server.name, reason=reason or source)
        self._emit("sleep", key, source=source, reason=reason)
        return True, ""


class Runtime:
    """Switches that the dashboard and Home Assistant can flip without editing the config.

    Stored in the history database, so they survive a restart."""

    FLAGS = ("auto_sleep", "wake_schedule", "quiet_hours")

    def __init__(self, store: EventStore) -> None:
        self.store = store

    def enabled(self, server: str, flag: str) -> bool:
        return self.store.kv_get(f"{flag}:{server}", "1") == "1"

    def set_enabled(self, server: str, flag: str, value: bool) -> None:
        if flag not in self.FLAGS:
            raise ValueError(f"unknown switch {flag}")
        self.store.kv_set(f"{flag}:{server}", "1" if value else "0")

    def keep_awake_until(self, server: str) -> float:
        try:
            return float(self.store.kv_get(f"keep_awake:{server}", "0"))
        except ValueError:
            return 0.0

    def set_keep_awake(self, server: str, until: float) -> None:
        self.store.kv_set(f"keep_awake:{server}", str(until))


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


def _bearer_ok(token: str | None) -> bool:
    auth = request.headers.get("Authorization", "")
    return bool(token) and auth.startswith("Bearer ") and hmac.compare_digest(auth[7:], token)


def _page(html: str, svc: Service) -> tuple[Response, int]:
    resp = Response(html, 503, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Retry-After"] = "5"
    resp.headers["X-Wake-Service"] = svc.key
    return resp, 503


_PROBES = ThreadPoolExecutor(max_workers=16, thread_name_prefix="metrics-probe")


def _label(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def render_metrics(state: "State", events: EventStore, auto: Any = None) -> str:
    """Prometheus text format, no client library needed."""
    cfg, wakers = state.snapshot()
    probes = {k: _PROBES.submit(wakers[s.server].service_up, s, 0.5) for k, s in cfg.services.items()}
    counts = events.metric_counts()
    out = [
        "# HELP wake_on_demand_service_up Service port answers (1) or not (0).",
        "# TYPE wake_on_demand_service_up gauge",
    ]
    for k, s in cfg.services.items():
        out.append(f'wake_on_demand_service_up{{server="{_label(s.server)}",service="{_label(k)}"}} '
                   f"{int(probes[k].result())}")
    out += ["# HELP wake_on_demand_waiting_requests Requests currently held while a server wakes.",
            "# TYPE wake_on_demand_waiting_requests gauge"]
    out += [f'wake_on_demand_waiting_requests{{server="{_label(k)}"}} {w.waiting}' for k, w in wakers.items()]
    out += ["# HELP wake_on_demand_last_boot_seconds Seconds the last wake took until the service answered.",
            "# TYPE wake_on_demand_last_boot_seconds gauge"]
    for k, w in wakers.items():
        if w.last_boot_seconds is not None:
            out.append(f'wake_on_demand_last_boot_seconds{{server="{_label(k)}"}} {w.last_boot_seconds:.1f}')
    out += ["# HELP wake_on_demand_quiet_hours Server is in its quiet hours (1) or not (0).",
            "# TYPE wake_on_demand_quiet_hours gauge"]
    out += [f'wake_on_demand_quiet_hours{{server="{_label(k)}"}} {int(state.quiet_now(s))}'
            for k, s in cfg.servers.items()]
    out += ["# HELP wake_on_demand_wakes_total Wakes in the stored history by result.",
            "# TYPE wake_on_demand_wakes_total counter"]
    out += [f'wake_on_demand_wakes_total{{server="{_label(srv)}",result="{_label(res)}"}} {n}'
            for (srv, res), n in sorted(counts["wakes"].items())]
    out += ["# HELP wake_on_demand_suppressed_total Requests that did not wake a server (stored history).",
            "# TYPE wake_on_demand_suppressed_total counter",
            f"wake_on_demand_suppressed_total {counts['suppressed']}",
            "# HELP wake_on_demand_rejected_total Requests for unknown hosts (stored history).",
            "# TYPE wake_on_demand_rejected_total counter",
            f"wake_on_demand_rejected_total {counts['rejected']}"]
    out += ["# HELP wake_on_demand_sleeps_total Sleep commands in the stored history by result.",
            "# TYPE wake_on_demand_sleeps_total counter"]
    out += [f'wake_on_demand_sleeps_total{{server="{_label(srv)}",result="{_label(res)}"}} {n}'
            for (srv, res), n in sorted(counts.get("sleeps", {}).items())]
    ledger = counts.get("ledger", {})
    out += ["# HELP wake_on_demand_wake_energy_wh_total Energy of the woken sessions (power sensor), stored history.",
            "# TYPE wake_on_demand_wake_energy_wh_total counter"]
    out += [f'wake_on_demand_wake_energy_wh_total{{server="{_label(k)}"}} {v["wh"]:.1f}' for k, v in sorted(ledger.items())]
    out += ["# HELP wake_on_demand_wake_cost_total Cost of the woken sessions, stored history.",
            "# TYPE wake_on_demand_wake_cost_total counter"]
    out += [f'wake_on_demand_wake_cost_total{{server="{_label(k)}"}} {v["cost"]:.4f}' for k, v in sorted(ledger.items())]
    out += ["# HELP wake_on_demand_false_wakes_total Wakes nobody used (false wakes), stored history.",
            "# TYPE wake_on_demand_false_wakes_total counter"]
    out += [f'wake_on_demand_false_wakes_total{{server="{_label(k)}"}} {v["false"]}' for k, v in sorted(ledger.items())]
    out += ["# HELP wake_on_demand_job_runs_total Job runs in the stored history by result.",
            "# TYPE wake_on_demand_job_runs_total counter"]
    out += [f'wake_on_demand_job_runs_total{{job="{_label(j)}",result="{_label(r)}"}} {n}'
            for (j, r), n in sorted(counts.get("jobs", {}).items())]
    if cfg.jobs:
        out += ["# HELP wake_on_demand_job_running A job is running (1) or not (0).",
                "# TYPE wake_on_demand_job_running gauge"]
        out += [f'wake_on_demand_job_running{{job="{_label(k)}"}} {int(state.jobs.running(k))}' for k in cfg.jobs]
        out += ["# HELP wake_on_demand_job_last_duration_seconds How long the last run of a job took.",
                "# TYPE wake_on_demand_job_last_duration_seconds gauge"]
        for k in cfg.jobs:
            last = state.jobs.last(k) or {}
            if last.get("finished") and last.get("started"):
                out.append(f'wake_on_demand_job_last_duration_seconds{{job="{_label(k)}"}} '
                           f'{last["finished"] - last["started"]:.0f}')
    if cfg.quarantine:
        out += ["# HELP wake_on_demand_quarantined_clients Clients that may not wake right now (false wakes).",
                "# TYPE wake_on_demand_quarantined_clients gauge",
                f"wake_on_demand_quarantined_clients {len(state.quarantined())}"]
    disks = [(k, state.smart_result(k)) for k, s in cfg.servers.items() if s.smart]
    if any(r for _k, r in disks):
        out += ["# HELP wake_on_demand_disk_healthy Last SMART check of a disk found no problem (1) or a problem (0).",
                "# TYPE wake_on_demand_disk_healthy gauge"]
        temps = []
        for k, r in disks:
            for d in (r or {}).get("disks") or []:
                labels = f'server="{_label(k)}",device="{_label(d.get("device", "?"))}"'
                out.append(f"wake_on_demand_disk_healthy{{{labels}}} {int(not d.get('warnings') and not d.get('error'))}")
                if isinstance(d.get("temperature"), (int, float)):
                    temps.append(f"wake_on_demand_disk_temperature_celsius{{{labels}}} {d['temperature']}")
        if temps:
            out += ["# HELP wake_on_demand_disk_temperature_celsius Disk temperature at the last SMART check.",
                    "# TYPE wake_on_demand_disk_temperature_celsius gauge", *temps]
    out += ["# HELP wake_on_demand_keep_awake_seconds Seconds of keep-awake left (0 = off).",
            "# TYPE wake_on_demand_keep_awake_seconds gauge"]
    out += [f'wake_on_demand_keep_awake_seconds{{server="{_label(k)}"}} {state.keep_awake_left(k):.0f}'
            for k in cfg.servers]
    out += ["# HELP wake_on_demand_energy_today_kwh Energy measured today (Home Assistant power sensor).",
            "# TYPE wake_on_demand_energy_today_kwh gauge"]
    out += [f'wake_on_demand_energy_today_kwh{{server="{_label(k)}"}} {events.energy_today(k)}'
            for k, s in cfg.servers.items() if s.power_sensor]
    if auto is not None:
        now = time.time()
        out += ["# HELP wake_on_demand_server_up Server is awake (1) or asleep/off (0), as the background loop saw it.",
                "# TYPE wake_on_demand_server_up gauge"]
        out += [f'wake_on_demand_server_up{{server="{_label(k)}"}} {int(bool(auto.up.get(k)))}' for k in cfg.servers]
        out += ["# HELP wake_on_demand_awake_seconds Seconds since the server came up (0 when asleep).",
                "# TYPE wake_on_demand_awake_seconds gauge"]
        out += [f'wake_on_demand_awake_seconds{{server="{_label(k)}"}} '
                f'{(now - auto.awake_since[k]) if k in auto.awake_since else 0:.0f}' for k in cfg.servers]
        out += ["# HELP wake_on_demand_idle_seconds Seconds since the last real request.",
                "# TYPE wake_on_demand_idle_seconds gauge"]
        out += [f'wake_on_demand_idle_seconds{{server="{_label(k)}"}} {auto.idle_for(k, now):.0f}' for k in cfg.servers]
        out += ["# HELP wake_on_demand_power_watts Current power from the Home Assistant sensor.",
                "# TYPE wake_on_demand_power_watts gauge"]
        out += [f'wake_on_demand_power_watts{{server="{_label(k)}"}} {w}' for k, w in auto.watts.items()]
        out += ["# HELP wake_on_demand_sleep_blocked Something keeps the server awake (calendar, backup, busy).",
                "# TYPE wake_on_demand_sleep_blocked gauge"]
        out += [f'wake_on_demand_sleep_blocked{{server="{_label(k)}"}} '
                f'{int(bool(auto.holds.get(k)) or now < auto.busy_until.get(k, 0))}' for k in cfg.servers]
        if auto.home is not None:
            out += ["# HELP wake_on_demand_someone_home Presence from Home Assistant.",
                    "# TYPE wake_on_demand_someone_home gauge", f"wake_on_demand_someone_home {int(auto.home)}"]
        if cfg.ups:
            out += ["# HELP wake_on_demand_on_battery The UPS runs on battery (1) or not (0).",
                    "# TYPE wake_on_demand_on_battery gauge", f"wake_on_demand_on_battery {int(state.on_battery)}"]
        if cfg.price_sensor and auto.price is not None:
            out += ["# HELP wake_on_demand_price_per_kwh Current electricity price from Home Assistant.",
                    "# TYPE wake_on_demand_price_per_kwh gauge", f"wake_on_demand_price_per_kwh {auto.price}"]
    return "\n".join(out) + "\n"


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
    background: bool | None = None,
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
    events = EventStore.open(data_dir, retention=cfg.history)
    state = State(cfg, config_path, events=events)
    notifier = state.notifier
    begin_wake, finish_wake = state.begin_wake, state.finish_wake
    app.config.update(STATE=state, EVENTS=events, LOGS=LOG_BUFFER, NOTIFIER=notifier,
                      BEGIN_WAKE=begin_wake, FINISH_WAKE=finish_wake)

    from automation import Automation
    automation = Automation(state)
    app.config["AUTOMATION"] = automation
    if background is None:
        background = env.get("WAKE_BACKGROUND", "1").lower() not in ("0", "false", "no")
    dns_watcher = dnswake.DnsWatcher(state)
    app.config["DNS"] = dns_watcher
    if background:
        automation.start()
        dns_watcher.start()

    used_at: dict[str, float] = {}

    def allowed(scope: str) -> bool:
        cfg = state.cfg
        ok, name = tokens.check(tokens.supplied_token(request.headers, request.args), scope,
                                cfg.api_token, cfg.api_tokens)
        request.environ["wake.token_name"] = name
        if ok and name and time.time() - used_at.get(name, 0) > 60:
            used_at[name] = time.time()
            events.kv_set(f"token_used:{name}", str(round(time.time())))
        return ok

    def token_user() -> str:
        return f"token:{request.environ.get('wake.token_name') or '-'}"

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
            proxy = request.remote_addr or ""
            notifier.notify("rejected", host=host or "<none>", proxy=cfg.proxy_name(proxy) or proxy)
            # Deliberately no details: this body may reach the internet.
            return _reply(403, status="forbidden")
        svc = cfg.services[svc_key]
        waker = state.waker_for(svc)
        reason = ignore_reason(cfg, uri, user_agent)

        if waker.is_reachable(svc):
            if not reason:  # background polling does not keep a server awake
                state.note_activity(svc.server)
                state.ledger.request(svc.server, uri)
                if cfg.primary:
                    state.peer.activity(cfg.primary, svc.server)
            return _reply(200, svc, status="authorized")

        server = cfg.servers[svc.server]
        browser = cfg.waiting_page and is_browser_navigation(request.headers)
        if not reason and state.quiet_now(server):
            exc = server.quiet_hours_except or cfg.quiet_hours_except
            proxy_ip = request.remote_addr or ""
            why = exc.match(proxy_ip, cfg.proxy_name(proxy_ip), client_ip()) if exc else None
            if why:
                LOG.info("Quiet hours for %s, but %s is an exception – waking", server.name, why)
            else:
                reason = "quiet hours"
        if not reason and state.on_battery:
            reason = "on battery (UPS)"
        if not reason and cfg.wake_limit_per_day:
            n = events.client_wakes(client_ip(), user_agent, time.time() - 86400)
            if n >= cfg.wake_limit_per_day:
                reason = f"wake limit {cfg.wake_limit_per_day}/day"
        if not reason and cfg.quarantine:
            n, until = state.quarantine_status(client_ip(), user_agent)
            if until:
                reason = f"quarantine ({n} false wakes)"
        if reason:
            LOG.info("Wake suppressed for %s (%s, uri=%s)", svc.name, reason, uri or "-")
            events.record_suppressed(svc, host, uri, user_agent, reason)
            if browser and reason == "quiet hours":
                return _page(render_waiting_page(request.headers, svc, server, quiet=True, cfg=cfg), svc)
            return _reply(200, svc, status="authorized", wake_ignored=True)

        trigger = dict(host=host, path=uri, user_agent=user_agent, client=client_ip(),
                       proxy=request.remote_addr or "", source="request")

        if cfg.primary:
            res = state.ask_primary(svc, **trigger)
            if res is not None:
                if res.get("status") == "blocked":
                    why = f"primary: {res.get('reason') or 'blocked'}"
                    LOG.info("Wake suppressed for %s (%s)", svc.name, why)
                    events.record_suppressed(svc, host, uri, user_agent, why)
                    return _reply(200, svc, status="authorized", wake_ignored=True)
                state.note_activity(svc.server)
                if browser:
                    return _page(render_waiting_page(request.headers, svc, server, started_at=waker.last_wake_at,
                                                     typical=state.typical_boot(svc.server), cfg=cfg), svc)
                ok, elapsed = waker.wait_only(svc)
                if ok:
                    return _reply(200, svc, status="authorized", wait_seconds=round(elapsed, 1), via="primary")
                return _reply(503, svc, status="unavailable", error="Service did not come up in time.")

        if browser:
            state.note_activity(svc.server)
            # Answer at once with a page that reloads itself until the service is up,
            # instead of holding the browser (and the proxy's timeout) for minutes.
            waker.start_background_wake(
                svc, on_wake=lambda: begin_wake(svc, **trigger),
                on_done=lambda ok, elapsed, event_id: finish_wake(svc, event_id, ok, elapsed))
            return _page(render_waiting_page(request.headers, svc, server, started_at=waker.last_wake_at,
                                             typical=state.typical_boot(svc.server), cfg=cfg), svc)

        state.note_activity(svc.server)
        ok, elapsed, sent, event_id = waker.wake_and_wait(svc, on_wake=lambda: begin_wake(svc, **trigger))
        finish_wake(svc, event_id, ok, elapsed)
        if ok:
            return _reply(200, svc, wake_sent=sent, status="authorized", wait_seconds=round(elapsed, 1))
        return _reply(503, svc, wake_sent=sent, status="unavailable", error="Service did not come up in time.")

    @app.get("/check/<service_key>")
    def check(service_key: str):
        if not allowed("wake"):
            return _reply(401, status="unauthorized")
        svc = state.cfg.services.get(service_key.lower())
        if not svc:
            return _reply(404, status="error", error="Unknown service")
        LOG.info("Manual wake check for %s from %s", svc.name, request.remote_addr)
        client = request.remote_addr or ""
        ok, elapsed, sent, event_id = state.waker_for(svc).wake_and_wait(
            svc, on_wake=lambda: begin_wake(svc, source="check", client=client))
        finish_wake(svc, event_id, ok, elapsed)
        return _reply(
            200 if ok else 503, svc, wake_sent=sent,
            status="ready" if ok else "unavailable", service=svc.key, wait_seconds=round(elapsed, 1),
        )

    @app.post("/relay/wake")
    def relay_wake():
        # Lets another wake-on-demand (in a different VLAN) send a magic packet in this
        # network. Only with an API token – otherwise anyone could wake machines here.
        if not state.cfg.api_token and not state.cfg.api_tokens:
            return _reply(403, status="forbidden", error="Set WAKE_API_TOKEN to use the relay.")
        if not allowed("relay"):
            return _reply(401, status="unauthorized")
        body = request.get_json(silent=True) or {}
        try:
            mac = str(body.get("mac", ""))
            _normalize_mac(mac)
            broadcast = str(body.get("broadcast") or SERVER_DEFAULTS["broadcast"])
            socket.inet_aton(broadcast)
            port = int(body.get("port") or 9)
            packets = max(1, min(int(body.get("packets") or 3), 10))
        except (ValueError, OSError, ConfigError):
            return _reply(400, status="error", error="mac, broadcast and port must be valid")
        relay = Waker(Server(key="relay", name=f"relay {mac}", mac=mac, ip="0.0.0.0", broadcast=broadcast,
                             wake_port=port, wake_packets=packets))
        try:
            relay.send_magic_packets()
        except OSError as err:
            return _reply(502, status="error", error=str(err))
        LOG.info("Relayed wake for %s via %s (asked by %s)", mac, broadcast, request.remote_addr)
        return _reply(200, status="sent")

    @app.get("/health")
    def health():
        # Liveness of this service only – never wakes or probes the target.
        return _reply(200, status="ok")

    @app.get("/status")
    def status():
        if not allowed("status"):
            return _reply(401, status="unauthorized")
        cfg, wakers = state.snapshot()
        return _reply(
            200,
            servers={k: s.name for k, s in cfg.servers.items()},
            services={
                k: {"name": s.name, "server": s.server,
                    "reachable": wakers[s.server].service_up(s, timeout=0.5)}
                for k, s in cfg.services.items()
            },
        )

    @app.get("/metrics")
    def metrics():
        if not allowed("metrics"):
            return Response("unauthorized\n", 401, mimetype="text/plain")
        return Response(render_metrics(state, events, automation), mimetype="text/plain; version=0.0.4")

    # -- a second instance follows this one ------------------------------------------ #
    def _service_for(server_key: str, service_key: str) -> Service | None:
        cfg = state.cfg
        svc = cfg.services.get(service_key)
        if svc and svc.server == server_key:
            return svc
        services = cfg.services_of(server_key)
        return services[0] if services else None

    def _seen_peer(asked: bool = False) -> str:
        name = (request.headers.get("X-Wake-Instance") or request.remote_addr or "?")[:60]
        ua = request.headers.get("User-Agent", "")
        try:
            old = json.loads(events.kv_get(f"peer_seen:{name}", "") or "{}")
        except ValueError:
            old = {}
        rec = {"ts": round(time.time()), "ip": request.remote_addr or "",
               "kind": "zoraxy" if ua.lower().startswith("zoraxy-wake-on-demand") else "instance",
               "version": ua.split("/", 1)[1][:20] if ua.lower().startswith("zoraxy-wake-on-demand/") else "",
               "asked": old.get("asked"), "asks": int(old.get("asks") or 0)}
        if asked:
            rec["asked"], rec["asks"] = rec["ts"], rec["asks"] + 1
        events.kv_set(f"peer_seen:{name}", json.dumps(rec))
        return name

    @app.post("/peer/wake")
    def peer_wake():
        if not allowed("peer"):
            return _reply(401, status="unauthorized")
        body = request.get_json(silent=True) or {}
        svc = _service_for(str(body.get("server", "")).lower(), str(body.get("service", "")).lower())
        if not svc:
            return _reply(404, status="unknown", error="No such server or service here")
        name = _seen_peer(asked=True)
        waker = state.waker_for(svc)
        typical = state.typical_boot(svc.server)
        if waker.is_reachable(svc):
            return _reply(200, status="up", typical=typical)
        if state.on_battery:
            return _reply(200, status="blocked", reason="on battery (UPS)")
        source = str(body.get("source") or "request")
        if source == "request" and state.cfg.quarantine:
            n, until = state.quarantine_status(str(body.get("client") or ""), str(body.get("user_agent") or ""))
            if until:
                return _reply(200, status="blocked", reason=f"quarantine ({n} false wakes)")
        state.note_activity(svc.server)
        trigger = {k: str(body.get(k) or "")[:500] for k in ("host", "path", "user_agent", "client")}
        source = source if source in ("request", "dashboard", "check", "dns", "prediction") else "peer"
        trigger["proxy"] = request.remote_addr or ""
        LOG.info("%s asks to wake %s (%s)", name, svc.name, trigger.get("host") or source)
        waker.start_background_wake(
            svc, on_wake=lambda: begin_wake(svc, **trigger, source=source),
            on_done=lambda ok, elapsed, event_id: finish_wake(svc, event_id, ok, elapsed))
        return _reply(200, status="waking", started_at=waker.last_wake_at or time.time(), typical=typical,
                      cooldown_left=round(waker.cooldown_left))

    @app.post("/peer/activity")
    def peer_activity():
        if not allowed("peer"):
            return _reply(401, status="unauthorized")
        _seen_peer()
        for key in (request.get_json(silent=True) or {}).get("servers") or []:
            if str(key).lower() in state.cfg.servers:
                state.note_activity(str(key).lower())
                state.ledger.request(str(key).lower(), "(follower)")
        return _reply(200, status="ok")

    @app.get("/peer/status")
    def peer_status():
        if not allowed("peer"):
            return _reply(401, status="unauthorized")
        _seen_peer()
        cfg, wakers = state.snapshot()
        return _reply(200, status="ok", version=env.get("WAKE_VERSION") or "dev",
                      servers={k: {"name": s.name, "up": bool(automation.up.get(k)),
                                   "cooldown_left": round(wakers[k].cooldown_left)}
                               for k, s in cfg.servers.items()})

    # -- integration API (HACS integration, scripts) ------------------------------------ #
    def server_state(key: str, probes: dict) -> dict:
        cfg, wakers = state.snapshot()
        server, w = cfg.servers[key], wakers[key]
        services = {k: {"name": s.name, "up": bool(probes[k].result())} for k, s in cfg.services.items()
                    if s.server == key}
        info = automation.server_info(key)
        last = events.last_wake(key)
        return {
            "name": server.name, "ip": server.ip, "mac": server.mac,
            "awake": any(v["up"] for v in services.values()),
            "waking": bool(w.waiting or w._background), "cooldown_left": round(w.cooldown_left),
            "in_quiet_hours": state.quiet_now(server), "can_sleep": bool(server.sleep),
            "last_wake": last["ts"] if last else None, "last_wake_status": last["status"] if last else None,
            "last_boot_seconds": w.last_boot_seconds or (last or {}).get("wait_seconds"),
            "typical_boot_seconds": state.typical_boot(key),
            "keep_awake_until": info.get("keep_awake_until"), "idle_seconds": info.get("idle_seconds"),
            "sleep_in": info.get("sleep_in"), "next_wake": info.get("next_wake"),
            "switches": info.get("switches"), "watts": info.get("watts"),
            "energy_today_kwh": info.get("energy_today_kwh"), "cost_today": info.get("cost_today"),
            "kept_awake_by": (info.get("holds") or [{}])[0].get("reason") if info.get("holds") else None,
            "busy_reason": info.get("busy_reason"), "services": services,
            "last_wake_wh": (last or {}).get("wh"), "last_wake_cost": (last or {}).get("cost"),
            "last_wake_verdict": (last or {}).get("verdict") or None,
            "jobs_running": state.jobs.running_on(key),
            "disks": smart_mod.summary(state.smart_result(key)) if server.smart else None,
            "prediction": {k: v for k, v in (state.prediction(key) or {}).items()
                           if k in ("next_use", "next_share", "usual", "weeks", "quiet_ahead")}
            if server.predict else None,
        }

    @app.get("/v1/state")
    def v1_state():
        if not allowed("status"):
            return _reply(401, status="unauthorized")
        cfg, wakers = state.snapshot()
        probes = {k: _PROBES.submit(wakers[s.server].service_up, s, 0.5) for k, s in cfg.services.items()}
        return _reply(200, status="ok", version=env.get("WAKE_VERSION") or "dev",
                      servers={k: server_state(k, probes) for k in cfg.servers},
                      on_battery=state.on_battery if cfg.ups else None,
                      someone_home=automation.home if cfg.presence else None,
                      price_per_kwh=automation.price if cfg.price_sensor else (cfg.price_per_kwh or None),
                      currency=cfg.currency, follows_primary=bool(cfg.primary),
                      jobs={k: {**{f: v[f] for f in ("name", "server", "steps", "next_run", "running")},
                                "last": {f: (v["last"] or {}).get(f) for f in
                                         ("status", "started", "finished", "step", "steps", "current", "message")}
                                if v["last"] else None}
                            for k, v in state.jobs.info().items()})

    @app.post("/v1/server/<key>/<action>")
    def v1_action(key: str, action: str):
        if not allowed("control"):
            return _reply(401, status="unauthorized")
        server = state.cfg.servers.get(key.lower())
        if not server:
            return _reply(404, status="error", error="Unknown server")
        body = request.get_json(silent=True) or {}
        user = token_user()
        if action == "wake":
            state.audit(user, "wake", server.key)
            state.note_activity(server.key)
            state.wake_server(server.key, source="api", client=request.remote_addr or "")
            return _reply(202, status="waking")
        if action == "sleep":
            if not server.sleep:
                return _reply(400, status="error", error="No sleep method configured for this server")
            state.audit(user, "sleep", server.key)
            ok, msg = state.sleep_server(server.key, source="api")
            return _reply(200, status="sleeping") if ok else _reply(502, status="error", error=msg)
        if action == "keep-awake":
            try:
                hours = float(body.get("hours", 1))
            except (TypeError, ValueError):
                return _reply(400, status="error", error="hours must be a number")
            until = 0.0 if hours == 0 else time.time() + (hours if hours > 0 else 24 * 365 * 10) * 3600
            state.runtime.set_keep_awake(server.key, until)
            state.audit(user, "keep_awake", server.key, "off" if not until else f"{hours:g} h")
            if hours and not automation.up.get(server.key):
                state.note_activity(server.key)
                state.wake_server(server.key, source="api", client=request.remote_addr or "")
            state._emit("keep_awake", server.key, until=until)
            return _reply(200, status="ok", keep_awake_until=until or None)
        if action == "switch":
            flag = str(body.get("flag", ""))
            if flag not in Runtime.FLAGS:
                return _reply(400, status="error", error="flag must be one of " + ", ".join(Runtime.FLAGS))
            state.runtime.set_enabled(server.key, flag, bool(body.get("enabled")))
            state.audit(user, "switch", server.key, f"{flag} {'on' if body.get('enabled') else 'off'}")
            if automation.mqtt:
                automation.mqtt.publish_server(server.key)
            state._emit("switch", server.key, flag=flag, enabled=bool(body.get("enabled")))
            return _reply(200, status="ok")
        return _reply(404, status="error", error="Unknown action")

    @app.post("/v1/job/<key>/<action>")
    def v1_job(key: str, action: str):
        if not allowed("control"):
            return _reply(401, status="unauthorized")
        key = key.lower()
        if key not in state.cfg.jobs:
            return _reply(404, status="error", error="Unknown job")
        if state.cfg.primary:
            return _reply(409, status="error", error="Jobs run on the leading instance")
        if action == "run":
            ok, msg = state.jobs.start(key, "api")
            if not ok:
                return _reply(409, status="error", error=msg)
            state.audit(token_user(), "job", state.cfg.jobs[key].server, key)
            return _reply(202, status="running")
        if action == "cancel":
            if not state.jobs.cancel(key):
                return _reply(409, status="error", error="Job is not running")
            state.audit(token_user(), "job_cancel", state.cfg.jobs[key].server, key)
            return _reply(200, status="cancelling")
        return _reply(404, status="error", error="Unknown action")

    @app.post("/hook/wake/<key>")
    def hook_wake(key: str):
        """Webhook for Sonarr, Radarr & co.: wake the server (e.g. on a finished download)."""
        if not allowed("hook"):
            return _reply(401, status="unauthorized")
        server = state.cfg.servers.get(key.lower())
        if not server:
            return _reply(404, status="error", error="Unknown server")
        body = request.get_json(silent=True) or {}
        event = str(body.get("eventType") or "")
        if event.lower() == "test":
            return _reply(200, status="test ok")
        only = [e.strip().lower() for e in (request.args.get("events") or "").split(",") if e.strip()]
        if only and event.lower() not in only:
            return _reply(200, status="ignored", event=event)
        detail = event or "webhook"
        if body.get("series") or body.get("movie"):
            detail += ": " + str((body.get("series") or body.get("movie") or {}).get("title") or "")[:80]
        LOG.info("Webhook wakes %s (%s)", server.name, detail)
        state.audit(token_user(), "hook", server.key, detail)
        state.note_activity(server.key)
        state.wake_server(server.key, source="hook", client=request.remote_addr or "")
        return _reply(202, status="waking")

    family_mod.register_family(app, state, lambda: automation)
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
