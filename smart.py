"""Disk health after a wake: ``smartctl`` over SSH.

A server that is switched on and off every day wears its disks differently. After
a wake (at most every ``min_hours``) wake-on-demand reads the SMART data and warns
when a disk reports a problem or its counters of bad sectors grow::

    servers:
      big:
        sleep: {method: ssh, user: root, port: 2220}    # the SSH login is shared
        smart:
          devices: [/dev/sda, /dev/nvme0]               # optional, default: smartctl --scan
          sudo: false                                   # true: "sudo -n smartctl" (non-root user)
          min_hours: 12

Needs ``smartmontools`` (version 7 or newer, for JSON output) on the server.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, replace
from typing import Any

import power

DEVICE_RE = re.compile(r"^/dev/[A-Za-z0-9/_.:-]+$")
SEPARATOR = "@@wod@@"
WEAR_WARN = 90          # NVMe "percentage used"
TEMP_WARN = 60          # °C


class SmartError(ValueError):
    pass


@dataclass(frozen=True)
class SmartConfig:
    devices: tuple[str, ...] = ()
    sudo: bool = False
    min_hours: float = 12.0


def parse_smart(raw: Any, where: str, sleep: Any) -> SmartConfig | None:
    if raw in (None, False, "", {}):
        return None
    if raw is True:
        raw = {}
    if not isinstance(raw, dict):
        raise SmartError(f"{where} must be a mapping (devices, sudo, min_hours) or true")
    if not sleep or sleep.method != "ssh":
        raise SmartError(f"{where} reads the disks over SSH – set {where.rsplit('.', 1)[0]}.sleep with method ssh")
    devices = raw.get("devices") or []
    if isinstance(devices, str):
        devices = [d for d in re.split(r"[,\s]+", devices) if d]
    for d in devices:
        if not DEVICE_RE.match(str(d)):
            raise SmartError(f"{where}.devices: '{d}' is not a device like /dev/sda")
    try:
        hours = float(raw.get("min_hours") if raw.get("min_hours") not in (None, "") else 12)
    except (TypeError, ValueError):
        raise SmartError(f"{where}.min_hours must be a number") from None
    if hours < 0:
        raise SmartError(f"{where}.min_hours must be 0 or more")
    return SmartConfig(tuple(str(d) for d in devices), bool(raw.get("sudo")), hours)


def remote_command(cfg: SmartConfig) -> str:
    tool = "sudo -n smartctl" if cfg.sudo else "smartctl"
    if cfg.devices:
        devs = " ".join(shlex.quote(d) for d in cfg.devices)
        return f"for d in {devs}; do {tool} -H -A -i -j \"$d\"; echo '{SEPARATOR}'; done"
    return (f"{tool} --scan | while read -r d _ t _; do {tool} -H -A -i -j -d \"$t\" \"$d\"; "
            f"echo '{SEPARATOR}'; done")


def _attr(doc: dict, ident: int) -> int | None:
    for a in ((doc.get("ata_smart_attributes") or {}).get("table") or []):
        if a.get("id") == ident:
            try:
                return int((a.get("raw") or {}).get("value"))
            except (TypeError, ValueError):
                return None
    return None


def evaluate(doc: dict, previous: dict | None = None) -> dict:
    """One disk from smartctl's JSON, with the problems worth a warning."""
    dev = (doc.get("device") or {}).get("name") or "?"
    nvme = doc.get("nvme_smart_health_information_log") or {}
    disk = {
        "device": dev,
        "model": doc.get("model_name") or doc.get("model_family") or "",
        "passed": (doc.get("smart_status") or {}).get("passed"),
        "temperature": (doc.get("temperature") or {}).get("current"),
        "reallocated": _attr(doc, 5),
        "pending": _attr(doc, 197),
        "uncorrectable": _attr(doc, 198),
        "media_errors": nvme.get("media_errors"),
        "wear": nvme.get("percentage_used"),
        "critical_warning": nvme.get("critical_warning"),
        "hours": (doc.get("power_on_time") or {}).get("hours"),
    }
    warnings = []
    errors = [m.get("string", "") for m in ((doc.get("smartctl") or {}).get("messages") or [])
              if m.get("severity") == "error"]
    if disk["passed"] is None and errors:
        disk["error"] = errors[0][:200]
        return {**disk, "warnings": []}
    if disk["passed"] is False:
        warnings.append("SMART status FAILED")
    prev = previous or {}
    for key, label in (("reallocated", "reallocated sectors"), ("pending", "pending sectors"),
                       ("uncorrectable", "uncorrectable sectors"), ("media_errors", "media errors")):
        now, before = disk.get(key), prev.get(key)
        if now is None or not now:
            continue
        if before is not None and now > before:
            warnings.append(f"{label} {before} → {now}")
        elif key in ("pending", "uncorrectable"):      # these stay a problem as long as they are there
            warnings.append(f"{now} {label}")
    if disk["critical_warning"]:
        warnings.append(f"NVMe critical warning {disk['critical_warning']}")
    if disk["wear"] is not None and disk["wear"] >= WEAR_WARN:
        warnings.append(f"{disk['wear']} % worn")
    if disk["temperature"] is not None and disk["temperature"] >= TEMP_WARN:
        warnings.append(f"{disk['temperature']} °C")
    disk["warnings"] = warnings
    return disk


def parse_output(text: str, previous: list[dict] | None = None) -> list[dict]:
    before = {d.get("device"): d for d in previous or []}
    disks = []
    for chunk in text.split(SEPARATOR):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            doc = json.loads(chunk)
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        dev = (doc.get("device") or {}).get("name")
        disks.append(evaluate(doc, before.get(dev)))
    return disks


def check(server: Any, previous: dict | None = None, timeout: float = 90) -> dict:
    """Run the check. Returns {ts, ok, disks, warnings, error}; never raises."""
    cfg: SmartConfig = server.smart
    result: dict = {"ts": round(time.time()), "ok": False, "disks": [], "warnings": [], "error": ""}
    ssh = replace(server.sleep, command=remote_command(cfg))
    try:
        res = subprocess.run(power.ssh_command(ssh, server.ip), capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        result["error"] = "ssh is not installed in this container"
        return result
    except subprocess.TimeoutExpired:
        result["error"] = f"no answer within {timeout:.0f} s"
        return result
    except power.PowerError as err:
        result["error"] = str(err)
        return result
    disks = parse_output(res.stdout, (previous or {}).get("disks"))
    if not disks:
        err = (res.stderr or res.stdout or "").strip().splitlines()
        hint = err[-1][:200] if err else f"exit code {res.returncode}"
        if "command not found" in hint or "not found" in hint:
            hint = "smartctl not found – install smartmontools on the server"
        elif "password is required" in hint or "sudo" in hint:
            hint = "sudo asks for a password – allow smartctl without one (NOPASSWD)"
        result["error"] = hint
        return result
    result["disks"] = disks
    result["warnings"] = [f"{d['device']}: {w}" for d in disks for w in d.get("warnings", [])]
    result["ok"] = not result["warnings"] and not any(d.get("error") for d in disks)
    errors = [f"{d['device']}: {d['error']}" for d in disks if d.get("error")]
    if errors:
        result["error"] = "; ".join(errors)[:300]
    return result


def summary(result: dict | None) -> dict | None:
    """Compact form for the API and Home Assistant."""
    if not result:
        return None
    return {"ok": result.get("ok"), "checked": result.get("ts"), "disks": len(result.get("disks") or []),
            "warnings": result.get("warnings") or [], "error": result.get("error") or "",
            "max_temperature": max((d["temperature"] for d in result.get("disks") or []
                                    if isinstance(d.get("temperature"), (int, float))), default=None)}


def probe(server: Any, timeout: float = 20) -> tuple[str, str]:
    """For the self-check: is smartctl there and allowed? Returns (ok | warn | error, detail)."""
    cfg: SmartConfig = server.smart
    tool = "sudo -n smartctl" if cfg.sudo else "smartctl"
    ssh = replace(server.sleep, command=f"{tool} --version | head -n 1")
    try:
        res = subprocess.run(power.ssh_command(ssh, server.ip), capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return "error", "ssh is not installed in this container"
    except subprocess.TimeoutExpired:
        return "warn", f"no answer within {timeout:.0f} s"
    except power.PowerError as err:
        return "error", str(err)
    out = (res.stdout or "").strip()
    if res.returncode == 0 and out.startswith("smartctl"):
        version = out.split()[1] if len(out.split()) > 1 else ""
        try:
            major = int(version.split(".")[0])
        except ValueError:
            major = 0
        if major and major < 7:
            return "warn", f"{out[:80]} – version 7 or newer is needed for JSON output"
        return "ok", out[:80]
    err = (res.stderr or out or "").strip().splitlines()
    hint = err[-1][:200] if err else f"exit code {res.returncode}"
    if "not found" in hint:
        hint = "smartctl not found – install smartmontools on the server"
    elif "password" in hint or "sudo" in hint:
        hint = "sudo asks for a password – allow smartctl without one (NOPASSWD)"
    return "error", hint
