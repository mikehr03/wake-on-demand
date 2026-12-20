"""Two instances, one source of truth.

With a Zoraxy in the DMZ and one inside, each with its own wake-on-demand, both
would send magic packets, keep their own cooldown and count the same wake twice.
Give the second one a ``primary:`` section and it asks the first one instead::

    primary:
      url: http://192.168.7.10:8080    # API port of the leading instance
      token: "…"                      # a token there with scope peer
      name: dmz                       # how this instance shows up there (optional)

The follower still decides by its own rules (ignore rules, quiet hours, wake
limit). When a server has to be woken it calls ``POST /peer/wake`` on the
primary, which sends the packets, applies the cooldown and writes the history;
the follower only waits until the service answers. Requests that pass while the
server is up are reported (``/peer/activity``) so auto-sleep on the primary
sees them. Sleeping, schedules, calendar, backups, presence, UPS and reports run
only on the primary. If the primary cannot be reached, the follower wakes on its
own as before.
"""

from __future__ import annotations

import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

LOG = logging.getLogger("wake-on-demand")
ACTIVITY_EVERY = 60.0      # report activity per server at most this often
WAKE_REPEAT = 15.0         # ask the primary again for the same service after this long
TIMEOUT = 4.0


class PeerError(ValueError):
    pass


@dataclass(frozen=True)
class PrimaryConfig:
    url: str
    token: str
    name: str = ""


def parse_primary(raw: Any) -> PrimaryConfig | None:
    if not raw:
        return None
    if isinstance(raw, str):
        raw = {"url": raw}
    if not isinstance(raw, dict):
        raise PeerError("primary must be a mapping with url and token")
    url = str(raw.get("url") or "").strip().rstrip("/")
    if not url:
        return None
    if not url.startswith(("http://", "https://")):
        raise PeerError("primary.url must start with http:// or https://")
    token = str(raw.get("token") or "").strip()
    if not token:
        raise PeerError("primary.token is required (a token of the primary with scope peer)")
    name = str(raw.get("name") or "").strip() or socket.gethostname()
    return PrimaryConfig(url, token, name[:60])


class PeerClient:
    """Talks to the primary. Remembers whether the last call worked (for the dashboard)."""

    def __init__(self) -> None:
        self.last_ok: float | None = None
        self.last_error: str = ""
        self.last_error_at: float | None = None
        self._activity: dict[str, float] = {}
        self._wakes: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def _call(self, cfg: PrimaryConfig, method: str, path: str, body: dict | None = None,
              timeout: float = TIMEOUT) -> dict:
        data = json.dumps(body or {}).encode() if method == "POST" else None
        req = urllib.request.Request(f"{cfg.url}{path}", data=data, method=method, headers={
            "X-Wake-Token": cfg.token, "Content-Type": "application/json", "X-Wake-Instance": cfg.name})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - user-configured URL
                out = json.loads(resp.read(200_000) or b"{}")
        except urllib.error.HTTPError as err:
            msg = "token rejected" if err.code in (401, 403) else f"HTTP {err.code}"
            self._fail(msg)
            raise PeerError(msg) from None
        except (OSError, ValueError) as err:
            msg = f"not reachable: {getattr(err, 'reason', err)}"
            self._fail(msg)
            raise PeerError(msg) from None
        self.last_ok = time.time()
        self.last_error = ""
        return out if isinstance(out, dict) else {}

    def _fail(self, msg: str) -> None:
        self.last_error, self.last_error_at = msg, time.time()

    def status(self, cfg: PrimaryConfig) -> dict:
        return self._call(cfg, "GET", "/peer/status")

    def wake(self, cfg: PrimaryConfig, server: str, service: str, **trigger: Any) -> dict:
        """Ask the primary to wake. Repeats within WAKE_REPEAT seconds reuse the last answer."""
        now = time.monotonic()
        with self._lock:
            last = self._wakes.get(service)
            if last and now - last[0] < WAKE_REPEAT:
                return last[1]
        out = self._call(cfg, "POST", "/peer/wake", {"server": server, "service": service, **trigger})
        with self._lock:
            self._wakes[service] = (now, out)
        return out

    def activity(self, cfg: PrimaryConfig, server: str) -> None:
        """Tell the primary (in the background, throttled) that a request went through."""
        now = time.monotonic()
        with self._lock:
            if now - self._activity.get(server, -ACTIVITY_EVERY) < ACTIVITY_EVERY:
                return
            self._activity[server] = now

        def run() -> None:
            try:
                self._call(cfg, "POST", "/peer/activity", {"servers": [server]})
            except PeerError as err:
                LOG.debug("Reporting activity to the primary failed: %s", err)

        threading.Thread(target=run, daemon=True, name="peer-activity").start()

    def info(self, cfg: PrimaryConfig | None) -> dict | None:
        if not cfg:
            return None
        return {"url": cfg.url, "name": cfg.name, "last_ok": self.last_ok,
                "error": self.last_error if (self.last_error_at or 0) >= (self.last_ok or 0) else ""}
