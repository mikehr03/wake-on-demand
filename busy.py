"""Busy checks: is a server still doing something before auto-sleep puts it down?

Auto-sleep only sees requests through the reverse proxy. These checks look at
the server itself just before it would be put to sleep::

    busy_checks:
      - type: jellyfin              # active playback, transcodes, running tasks (library scan)
        url: http://192.168.1.50:8096
        api_key: "..."              # Jellyfin dashboard → API keys
      - type: command               # over SSH (the sleep: ssh settings); exit code 0 = busy
        command: "pgrep -x rsync || pgrep -x borg"
      - type: homeassistant         # an entity in a given state = busy
        entity_id: binary_sensor.nas_backup
        state: "on"
      - type: sonarr                # downloads in the queue or being imported (also: radarr)
        url: http://192.168.1.50:8989
        api_key: "..."              # Settings → General → API Key

A check that fails (timeout, wrong key) counts as busy – better awake than
asleep in the middle of something.
"""

from __future__ import annotations

import json
import logging
import subprocess
import urllib.request
from dataclasses import dataclass
from typing import Any

import power

LOG = logging.getLogger("wake-on-demand")
TYPES = ("jellyfin", "command", "homeassistant", "sonarr", "radarr")
ARR = ("sonarr", "radarr")
# Queue items in these states still need the server (download running, waiting for import, importing).
ARR_BUSY = ("downloading", "importpending", "importing", "importblocked")


@dataclass(frozen=True)
class BusyCheck:
    type: str
    url: str = ""
    api_key: str = ""
    command: str = ""
    entity_id: str = ""
    state: str = "on"
    include_paused: bool = True


def parse_busy(raw: Any, where: str) -> tuple[BusyCheck, ...]:
    if not raw:
        return ()
    if not isinstance(raw, list):
        raise power.PowerError(f"{where} must be a list of checks")
    out = []
    for i, c in enumerate(raw):
        w = f"{where}[{i}]"
        if not isinstance(c, dict):
            raise power.PowerError(f"{w} must be a mapping with a type")
        kind = str(c.get("type") or "").strip().lower()
        if kind not in TYPES:
            raise power.PowerError(f"{w}.type must be one of {', '.join(TYPES)}")
        if kind in ARR:
            url = str(c.get("url") or "").strip().rstrip("/")
            if not url.startswith(("http://", "https://")) or not c.get("api_key"):
                raise power.PowerError(f"{w}: {kind.capitalize()} needs url (http://…) and api_key")
            out.append(BusyCheck(kind, url=url, api_key=str(c["api_key"])))
        elif kind == "jellyfin":
            url = str(c.get("url") or "").strip().rstrip("/")
            if not url.startswith(("http://", "https://")) or not c.get("api_key"):
                raise power.PowerError(f"{w}: Jellyfin needs url (http://…) and api_key")
            out.append(BusyCheck("jellyfin", url=url, api_key=str(c["api_key"]),
                                 include_paused=bool(c.get("include_paused", True))))
        elif kind == "command":
            if not str(c.get("command") or "").strip():
                raise power.PowerError(f"{w}.command is required")
            out.append(BusyCheck("command", command=str(c["command"]).strip()))
        else:
            if not str(c.get("entity_id") or "").strip():
                raise power.PowerError(f"{w}.entity_id is required")
            out.append(BusyCheck("homeassistant", entity_id=str(c["entity_id"]).strip(),
                                 state=str(c.get("state", "on")).strip()))
    return tuple(out)


def _jellyfin(c: BusyCheck, path: str) -> Any:
    req = urllib.request.Request(f"{c.url}{path}", headers={
        "Authorization": f'MediaBrowser Token="{c.api_key}"', "X-Emby-Token": c.api_key})
    with urllib.request.urlopen(req, timeout=6) as resp:  # noqa: S310 - user-configured URL
        return json.loads(resp.read(5_000_000) or b"null")


def _arr(c: BusyCheck) -> str | None:
    req = urllib.request.Request(f"{c.url}/api/v3/queue?pageSize=100&includeUnknownSeriesItems=true",
                                 headers={"X-Api-Key": c.api_key})
    with urllib.request.urlopen(req, timeout=6) as resp:  # noqa: S310 - user-configured URL
        data = json.loads(resp.read(5_000_000) or b"{}")
    records = data.get("records") if isinstance(data, dict) else data
    active = []
    for r in records or []:
        st = str(r.get("trackedDownloadState") or r.get("status") or "").lower()
        if st in ARR_BUSY:
            active.append(r)
    if not active:
        return None
    first = active[0]
    title = first.get("title") or (first.get("series") or first.get("movie") or {}).get("title") or "?"
    state = str(first.get("trackedDownloadState") or first.get("status"))
    return f"{c.type.capitalize()}: {title[:60]} ({state})" + (f" (+{len(active) - 1})" if len(active) > 1 else "")


def run_check(c: BusyCheck, server: Any, ha: power.HAConfig) -> str | None:
    """A short reason if the server is busy, else None. Errors count as busy."""
    try:
        if c.type in ARR:
            return _arr(c)
        if c.type == "jellyfin":
            sessions = _jellyfin(c, "/Sessions?activeWithinSeconds=900") or []
            playing = [s for s in sessions if s.get("NowPlayingItem")
                       and (c.include_paused or not (s.get("PlayState") or {}).get("IsPaused"))]
            if playing:
                s = playing[0]
                what = (s.get("NowPlayingItem") or {}).get("Name") or "?"
                return f"Jellyfin: {s.get('UserName') or 'someone'} is watching {what}" + (
                    f" (+{len(playing) - 1})" if len(playing) > 1 else "")
            tasks = _jellyfin(c, "/ScheduledTasks?isHidden=false") or []
            running = [t.get("Name") for t in tasks if t.get("State") == "Running"]
            if running:
                return "Jellyfin task running: " + ", ".join(running[:2])
            return None
        if c.type == "command":
            sleep_cfg = server.sleep if server.sleep and server.sleep.method == "ssh" else None
            if not sleep_cfg:
                return "busy check 'command' needs sleep.method ssh (for user, port and key)"
            ssh_cfg = power.SleepConfig("ssh", user=sleep_cfg.user, port=sleep_cfg.port, key=sleep_cfg.key,
                                        command=c.command)
            res = subprocess.run(power.ssh_command(ssh_cfg, server.ip), capture_output=True, text=True, timeout=20)
            if res.returncode == 0:
                first = (res.stdout.strip().splitlines() or [c.command])[0]
                return f"command: {first[:80]}"
            if res.returncode == 255:
                return f"SSH failed: {res.stderr.strip()[:120]}"
            return None
        state = power.ha_state(ha, c.entity_id).get("state")
        if str(state) == c.state:
            return f"{c.entity_id} is {state}"
        return None
    except Exception as err:  # noqa: BLE001
        return f"{c.type} check failed ({err})"


def busy_reason(server: Any, ha: power.HAConfig) -> str | None:
    for c in server.busy_checks:
        reason = run_check(c, server, ha)
        if reason:
            return reason
    return None
