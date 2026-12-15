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


def describe_sleep(cfg: SleepConfig | None) -> str:
    if not cfg:
        return ""
    if cfg.method == "ssh":
        return f"ssh {cfg.user}@…:{cfg.port} {shlex.quote(cfg.command)}"
    if cfg.method == "webhook":
        return "webhook"
    return f"Home Assistant {cfg.call}"
