"""Putting servers to sleep and talking to Home Assistant.

Sleep methods (per server, ``sleep.method``):

``ssh``
    Runs a command on the server over SSH (default ``systemctl suspend``).
    Needs a private key mounted into the container.
``webhook``
    POSTs to a URL, e.g. a small agent on the server or an n8n/Node-RED flow.
``homeassistant``
    Calls a Home Assistant service, e.g. ``script.turn_on`` on ``script.big_sleep``
    or ``shell_command.big_suspend``.

Home Assistant can also wake a server (``wake_method: homeassistant`` or ``both``),
e.g. through its Wake-on-LAN switch or a smart plug.
"""

from __future__ import annotations

import json
import logging
import os
import shlex
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

LOG = logging.getLogger("wake-on-demand")

SLEEP_METHODS = ("ssh", "webhook", "homeassistant")
WAKE_METHODS = ("wol", "homeassistant", "both")
DEFAULT_SLEEP_COMMAND = "systemctl suspend"


class PowerError(ValueError):
    pass


@dataclass(frozen=True)
class HAConfig:
    url: str = ""
    token: str = ""

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.token)


@dataclass(frozen=True)
class HACall:
    service: str          # domain.service, e.g. switch.turn_on
    entity_id: str = ""

    def __str__(self) -> str:
        return f"{self.service}({self.entity_id})" if self.entity_id else self.service


@dataclass(frozen=True)
class SleepConfig:
    method: str
    # ssh
    user: str = "root"
    port: int = 22
    key: str = ""
    command: str = DEFAULT_SLEEP_COMMAND
    # webhook
    url: str = ""
    token: str = ""
    # homeassistant
    call: HACall | None = None


def parse_ha(raw: Any, env_token: str | None = None) -> HAConfig:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise PowerError("homeassistant must be a mapping with url and token")
    url = str(raw.get("url") or "").strip().rstrip("/")
    if url and not url.startswith(("http://", "https://")):
        raise PowerError("homeassistant.url must start with http:// or https://")
    return HAConfig(url, str(env_token or raw.get("token") or "").strip())


def parse_ha_call(raw: Any, where: str) -> HACall | None:
    if not raw:
        return None
    if isinstance(raw, str):
        raw = {"service": raw}
    if not isinstance(raw, dict):
        raise PowerError(f"{where} must be a mapping with service and entity_id")
    service = str(raw.get("service") or "").strip()
    if not service:
        return None
    if service.count(".") != 1 or not all(service.split(".")):
        raise PowerError(f"{where}.service must look like domain.service, e.g. switch.turn_on")
    return HACall(service, str(raw.get("entity_id") or "").strip())


def parse_sleep(raw: Any, where: str) -> SleepConfig | None:
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise PowerError(f"{where} must be a mapping")
    method = str(raw.get("method") or "").strip().lower()
    if not method:
        return None
    if method not in SLEEP_METHODS:
        raise PowerError(f"{where}.method must be one of {', '.join(SLEEP_METHODS)}")
    if method == "ssh":
        try:
            port = int(raw.get("port") or 22)
        except (TypeError, ValueError):
            raise PowerError(f"{where}.port must be a number") from None
        return SleepConfig("ssh", user=str(raw.get("user") or "root").strip(), port=port,
                           key=str(raw.get("key") or "").strip(),
                           command=str(raw.get("command") or DEFAULT_SLEEP_COMMAND).strip())
    if method == "webhook":
        url = str(raw.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise PowerError(f"{where}.url must start with http:// or https://")
        return SleepConfig("webhook", url=url, token=str(raw.get("token") or ""))
    call = parse_ha_call(raw, where)
    if not call:
        raise PowerError(f"{where}.service is required for Home Assistant (e.g. script.turn_on)")
    return SleepConfig("homeassistant", call=call)


# --------------------------------------------------------------------------- #
# Actions
# --------------------------------------------------------------------------- #
def call_ha(ha: HAConfig, call: HACall, timeout: float = 10) -> None:
    if not ha.enabled:
        raise PowerError("Home Assistant is not configured (homeassistant.url and token)")
    domain, service = call.service.split(".", 1)
    body = json.dumps({"entity_id": call.entity_id} if call.entity_id else {}).encode()
    req = urllib.request.Request(
        f"{ha.url}/api/services/{domain}/{service}", data=body, method="POST",
        headers={"Authorization": f"Bearer {ha.token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - user-configured URL
        resp.read(512)


def ha_service(ha: HAConfig, service: str, entity_id: str = "", data: dict | None = None,
               timeout: float = 15) -> None:
    """Call any Home Assistant service with extra data (used by jobs)."""
    if not ha.enabled:
        raise PowerError("Home Assistant is not configured (homeassistant.url and token)")
    domain, name = service.split(".", 1)
    body = dict(data or {})
    if entity_id:
        body["entity_id"] = entity_id
    req = urllib.request.Request(
        f"{ha.url}/api/services/{domain}/{name}", data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {ha.token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - user-configured URL
        resp.read(512)


def _usable_key(path: str, data_dir: str) -> str:
    """ssh refuses keys that others can read, and bind-mounted keys often are (or are
    read-only). Use a private copy with mode 600 in the data folder in that case."""
    try:
        st = os.stat(path)
    except OSError:
        return path   # ssh reports the missing file itself
    if st.st_uid == os.getuid() and not st.st_mode & 0o077:
        return path
    copy = os.path.join(data_dir, ".ssh-" + os.path.basename(path))
    try:
        with open(path, "rb") as src:
            key = src.read()
        fd = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as dst:
            dst.write(key)
        os.chmod(copy, 0o600)
        return copy
    except OSError as err:
        raise PowerError(f"SSH key {path} is not readable: {err.strerror}") from None


def ssh_command(cfg: SleepConfig, host: str) -> list[str]:
    data_dir = os.environ.get("WAKE_DATA_DIR") or "/tmp"
    cmd = ["ssh", "-p", str(cfg.port),
           "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
           "-o", "StrictHostKeyChecking=accept-new",
           "-o", f"UserKnownHostsFile={os.path.join(data_dir, 'known_hosts')}"]
    if cfg.key:
        cmd += ["-i", _usable_key(cfg.key, data_dir), "-o", "IdentitiesOnly=yes"]
    return cmd + [f"{cfg.user}@{host}", cfg.command]


def put_to_sleep(cfg: SleepConfig, host: str, ha: HAConfig) -> None:
    """Raises on failure. A suspend often drops the SSH connection – that counts as success."""
    if cfg.method == "ssh":
        try:
            res = subprocess.run(ssh_command(cfg, host), capture_output=True, text=True, timeout=25)
        except FileNotFoundError:
            raise PowerError("ssh is not installed in this container") from None
        except subprocess.TimeoutExpired:
            return  # the machine went down while the command ran
        # 255 = connection closed by the suspending host after the command started
        if res.returncode not in (0, 255) or (res.returncode == 255 and "Permission denied" in res.stderr):
            raise PowerError((res.stderr or res.stdout or f"exit code {res.returncode}").strip()[:300])
        if res.returncode == 255 and ("Connection refused" in res.stderr or "timed out" in res.stderr
                                      or "No route" in res.stderr or "Could not resolve" in res.stderr):
            raise PowerError(res.stderr.strip()[:300])
    elif cfg.method == "webhook":
        headers = {"Content-Type": "application/json"}
        if cfg.token:
            headers["Authorization"] = f"Bearer {cfg.token}"
        req = urllib.request.Request(cfg.url, data=json.dumps({"action": "sleep", "host": host}).encode(),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - user-configured URL
            resp.read(256)
    elif cfg.method == "homeassistant" and cfg.call:
        call_ha(ha, cfg.call)
    else:  # pragma: no cover - parse_sleep prevents this
        raise PowerError(f"unknown sleep method {cfg.method}")


def test_sleep(cfg: SleepConfig, host: str, ha: HAConfig) -> str:
    """Check the sleep method without putting the server to sleep. Raises PowerError."""
    if cfg.method == "ssh":
        from dataclasses import replace
        try:
            res = subprocess.run(ssh_command(replace(cfg, command="true"), host),
                                 capture_output=True, text=True, timeout=20)
        except FileNotFoundError:
            raise PowerError("ssh is not installed in this container") from None
        except subprocess.TimeoutExpired:
            raise PowerError(f"no answer from {host}:{cfg.port} within 20 s") from None
        if res.returncode != 0:
            raise PowerError((res.stderr or res.stdout or f"exit code {res.returncode}").strip()[:300])
        return f"SSH login as {cfg.user}@{host}:{cfg.port} works – the sleep command was not run"
    if cfg.method == "webhook":
        # Only a TCP connection: a GET could already trigger the hook.
        import socket
        u = urllib.parse.urlsplit(cfg.url)
        port = u.port or (443 if u.scheme == "https" else 80)
        try:
            with socket.create_connection((u.hostname or "", port), timeout=5):
                pass
        except OSError as err:
            raise PowerError(f"{u.hostname}:{port} not reachable: {err}") from None
        return f"{u.hostname}:{port} is reachable – the webhook was not called"
    if cfg.method == "homeassistant" and cfg.call:
        if not ha.enabled:
            raise PowerError("Home Assistant is not configured (homeassistant.url and token)")
        try:
            if cfg.call.entity_id:
                st = ha_state(ha, cfg.call.entity_id)
                if not st:
                    raise PowerError(f"{cfg.call.entity_id} not found in Home Assistant")
                return f"{cfg.call.entity_id} exists ({st.get('state')}) – {cfg.call.service} was not called"
            domain, _, service = cfg.call.service.partition(".")
            services = ha_get(ha, "/api/services") or []
            known = {s.get("domain"): s.get("services") or {} for s in services if isinstance(s, dict)}
            if service not in known.get(domain, {}):
                raise PowerError(f"service {cfg.call.service} not found in Home Assistant")
            return f"service {cfg.call.service} exists – it was not called"
        except PowerError:
            raise
        except urllib.error.HTTPError as err:
            if err.code == 404:
                raise PowerError(f"{cfg.call.entity_id or cfg.call.service} not found in Home Assistant") from None
            raise PowerError(f"Home Assistant answered HTTP {err.code}") from None
        except (OSError, ValueError) as err:
            raise PowerError(f"Home Assistant not reachable: {getattr(err, 'reason', err)}") from None
    raise PowerError(f"unknown sleep method {cfg.method}")


def describe_sleep(cfg: SleepConfig | None) -> str:
    if not cfg:
        return ""
    if cfg.method == "ssh":
        return f"ssh {cfg.user}@…:{cfg.port} {shlex.quote(cfg.command)}"
    if cfg.method == "webhook":
        return "webhook"
    return f"Home Assistant {cfg.call}"


# --------------------------------------------------------------------------- #
# Home Assistant reads (PR 4: energy, presence, calendar, busy checks)
# --------------------------------------------------------------------------- #
def ha_get(ha: HAConfig, path: str, timeout: float = 8) -> Any:
    if not ha.enabled:
        raise PowerError("Home Assistant is not configured (homeassistant.url and token)")
    req = urllib.request.Request(f"{ha.url}{path}", headers={"Authorization": f"Bearer {ha.token}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - user-configured URL
        return json.loads(resp.read(16_000_000) or b"null")


def ha_state(ha: HAConfig, entity_id: str) -> dict:
    return ha_get(ha, f"/api/states/{urllib.parse.quote(entity_id)}") or {}


def ha_number(ha: HAConfig, entity_id: str) -> float | None:
    """Numeric state of a sensor, converted to the base unit (W, not kW)."""
    st = ha_state(ha, entity_id)
    try:
        value = float(st.get("state"))
    except (TypeError, ValueError):
        return None
    unit = str((st.get("attributes") or {}).get("unit_of_measurement") or "").strip()
    return value * 1000 if unit.lower() == "kw" else value


def ha_calendar(ha: HAConfig, entity_id: str, start: float, end: float) -> list[dict]:
    from datetime import datetime, timezone

    def iso(ts: float) -> str:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    q = urllib.parse.urlencode({"start": iso(start), "end": iso(end)})
    events = ha_get(ha, f"/api/calendars/{urllib.parse.quote(entity_id)}?{q}") or []
    out = []
    for ev in events:
        s, e = ev.get("start") or {}, ev.get("end") or {}
        try:
            st = _parse_ha_time(s.get("dateTime") or s.get("date"))
            en = _parse_ha_time(e.get("dateTime") or e.get("date"))
        except ValueError:
            continue
        out.append({"summary": str(ev.get("summary") or ""), "start": st, "end": en,
                    "uid": str(ev.get("uid") or f"{ev.get('summary')}@{st}")})
    return out


def _parse_ha_time(value: Any) -> float:
    from datetime import datetime
    if not value:
        raise ValueError("no time")
    text = str(value)
    if len(text) == 10:  # all-day event: local midnight
        dt = datetime.strptime(text, "%Y-%m-%d")
        return dt.timestamp()
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


# --------------------------------------------------------------------------- #
# Relay: let a wake-on-demand in the server's network send the packet
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class RelayConfig:
    url: str
    token: str = ""


def parse_relay(raw: Any, where: str) -> RelayConfig | None:
    if not raw:
        return None
    if isinstance(raw, str):
        raw = {"url": raw}
    if not isinstance(raw, dict):
        raise PowerError(f"{where} must be a mapping with url and token")
    url = str(raw.get("url") or "").strip().rstrip("/")
    if not url:
        return None
    if not url.startswith(("http://", "https://")):
        raise PowerError(f"{where}.url must start with http:// or https://")
    return RelayConfig(url, str(raw.get("token") or ""))


def relay_wake(relay: RelayConfig, mac: str, broadcast: str, port: int, packets: int) -> None:
    body = json.dumps({"mac": mac, "broadcast": broadcast, "port": port, "packets": packets}).encode()
    headers = {"Content-Type": "application/json"}
    if relay.token:
        headers["X-Wake-Token"] = relay.token
    req = urllib.request.Request(f"{relay.url}/relay/wake", data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310 - user-configured URL
        resp.read(256)
