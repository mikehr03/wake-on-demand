"""Wake on a DNS lookup: read the AdGuard Home (or Pi-hole 6) query log and wake a server as soon as a
client resolves one of its hostnames – a few seconds before the first request arrives::

    dns_prewake:
      url: http://192.168.7.4:3000     # AdGuard Home (web interface / API)
      username: admin
      password: "…"
      clients: ["192.168.1.40"]        # optional: only lookups of these clients (IP or network)
      ignore_clients: ["192.168.1.2"]  # optional: e.g. the reverse proxy itself
      interval_seconds: 5
      # type: pihole                   # Pi-hole 6 instead: url http://pi.hole, password = web/app password

The same rules as for requests apply: quiet hours, UPS, wake limit and quarantine.
"""

from __future__ import annotations

import base64
import datetime
import ipaddress
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from app import State

LOG = logging.getLogger("wake-on-demand")
MAX_AGE = 60.0          # ignore log entries older than this (e.g. after a restart)
REPEAT = 120.0          # one wake per server and this many seconds at most


class DnsError(ValueError):
    pass


@dataclass(frozen=True)
class DnsConfig:
    url: str
    username: str = ""
    password: str = ""
    clients: tuple = ()
    ignore_clients: tuple = ()
    interval: float = 5.0
    kind: str = "adguard"           # adguard | pihole


def source_name(cfg: DnsConfig) -> str:
    return "Pi-hole" if cfg.kind == "pihole" else "AdGuard Home"


def _nets(raw: Any, where: str) -> tuple:
    if isinstance(raw, str):
        raw = [x for x in raw.replace(",", " ").split() if x]
    if not isinstance(raw, list):
        raise DnsError(f"{where} must be a list of IP addresses or networks")
    try:
        return tuple(ipaddress.ip_network(str(x).strip(), strict=False) for x in raw if str(x).strip())
    except ValueError as err:
        raise DnsError(f"{where}: {err}") from None


def parse_dns(raw: Any) -> DnsConfig | None:
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise DnsError("dns_prewake must be a mapping with url, username and password")
    if not raw.get("enabled", True):
        return None
    url = str(raw.get("url") or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise DnsError("dns_prewake.url must be the address of AdGuard Home or Pi-hole, e.g. http://192.168.7.4:3000")
    try:
        interval = float(raw.get("interval_seconds") or 5)
    except (TypeError, ValueError):
        raise DnsError("dns_prewake.interval_seconds must be a number") from None
    if not 2 <= interval <= 60:
        raise DnsError("dns_prewake.interval_seconds must be between 2 and 60")
    kind = str(raw.get("type") or "adguard").strip().lower()
    if kind not in ("adguard", "pihole"):
        raise DnsError("dns_prewake.type must be adguard or pihole")
    return DnsConfig(url, str(raw.get("username") or "").strip(), str(raw.get("password") or ""),
                     _nets(raw.get("clients") or [], "dns_prewake.clients"),
                     _nets(raw.get("ignore_clients") or [], "dns_prewake.ignore_clients"), interval, kind)


def parse_time(value: str) -> float | None:
    """AdGuard writes RFC 3339 with nanoseconds: 2026-12-20T19:20:46.123456789+01:00."""
    v = str(value or "").strip().replace("Z", "+00:00")
    if "." in v:
        head, rest = v.split(".", 1)
        n = len(rest) - len(rest.lstrip("0123456789"))
        digits = rest[:n]
        tz = rest[len(digits):]
        v = f"{head}.{digits[:6].ljust(6, '0')}{tz}"
    try:
        return datetime.datetime.fromisoformat(v).timestamp()
    except ValueError:
        return None


_PIHOLE_SID: dict[str, tuple[str, float]] = {}   # url -> (session id, valid until)


def _pihole_json(req: urllib.request.Request) -> Any:
    with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 - user-configured URL
        return json.loads(resp.read(4_000_000) or b"{}")


def _pihole_login(cfg: DnsConfig) -> str:
    if not cfg.password:
        return ""   # Pi-hole without a password needs no session
    sid, until = _PIHOLE_SID.get(cfg.url, ("", 0.0))
    if sid and time.time() < until:
        return sid
    req = urllib.request.Request(f"{cfg.url}/api/auth", data=json.dumps({"password": cfg.password}).encode(),
                                 method="POST", headers={"Content-Type": "application/json"})
    try:
        data = _pihole_json(req)
    except urllib.error.HTTPError as err:
        raise DnsError("Pi-hole refused the password" if err.code in (400, 401, 403)
                       else f"Pi-hole answered HTTP {err.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as err:
        raise DnsError(f"Pi-hole not reachable: {getattr(err, 'reason', err)}") from None
    sess = (data or {}).get("session") or {}
    if not sess.get("valid") or not sess.get("sid"):
        raise DnsError("Pi-hole refused the password")
    _PIHOLE_SID[cfg.url] = (sess["sid"], time.time() + max(60, float(sess.get("validity") or 300)) - 30)
    return sess["sid"]


def fetch_pihole(cfg: DnsConfig, limit: int = 200) -> list[dict]:
    """Pi-hole 6: GET /api/queries with a session."""
    for attempt in (1, 2):
        sid = _pihole_login(cfg)
        headers = {"Accept": "application/json"}
        if sid:
            headers["X-FTL-SID"] = sid
        req = urllib.request.Request(f"{cfg.url}/api/queries?" + urllib.parse.urlencode({"length": limit}),
                                     headers=headers)
        try:
            data = _pihole_json(req)
        except urllib.error.HTTPError as err:
            if err.code == 401 and attempt == 1:
                _PIHOLE_SID.pop(cfg.url, None)    # session expired: log in again
                continue
            raise DnsError("Pi-hole refused the login (401)" if err.code == 401
                           else f"Pi-hole answered HTTP {err.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as err:
            raise DnsError(f"Pi-hole not reachable: {getattr(err, 'reason', err)}") from None
        return (data.get("queries") or []) if isinstance(data, dict) else []
    return []


def fetch(cfg: DnsConfig, limit: int = 200) -> list[dict]:
    """The newest entries of the query log."""
    if cfg.kind == "pihole":
        return fetch_pihole(cfg, limit)
    url = f"{cfg.url}/control/querylog?" + urllib.parse.urlencode({"limit": limit})
    headers = {"Accept": "application/json"}
    if cfg.username:
        token = base64.b64encode(f"{cfg.username}:{cfg.password}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 - user-configured URL
            data = json.loads(resp.read(4_000_000) or b"{}")
    except urllib.error.HTTPError as err:
        raise DnsError("AdGuard Home refused the login (401/403)" if err.code in (401, 403)
                       else f"AdGuard Home answered HTTP {err.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as err:
        raise DnsError(f"AdGuard Home not reachable: {getattr(err, 'reason', err)}") from None
    return (data.get("data") or []) if isinstance(data, dict) else []


def lookups(entries: list[dict]) -> list[tuple[float, str, str]]:
    """(time, hostname, client) of each entry, oldest first."""
    out = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        t = e.get("time")
        ts = float(t) if isinstance(t, (int, float)) else parse_time(t)     # Pi-hole: unix time
        q = e.get("question") or {}
        host = str(q.get("name") or q.get("host") or e.get("domain") or "").strip().lower().rstrip(".")
        client = e.get("client")
        if isinstance(client, dict):                                        # Pi-hole: {ip, name}
            client = client.get("ip")
        if ts and host:
            out.append((ts, host, str(client or "").strip()))
    return sorted(out)


def client_ok(cfg: DnsConfig, client: str) -> bool:
    try:
        ip = ipaddress.ip_address(client.split("%")[0])
    except ValueError:
        return not cfg.clients
    if any(ip in n for n in cfg.ignore_clients):
        return False
    return not cfg.clients or any(ip in n for n in cfg.clients)


class DnsWatcher:
    def __init__(self, state: "State") -> None:
        self.state = state
        self.last_seen = time.time()            # newest log entry already handled
        self.woken: dict[str, float] = {}       # server -> when we last woke it from DNS
        self.status: dict[str, Any] = {"ok": None, "error": "", "checked": None, "last_hit": None}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.fetch = fetch                      # tests replace this

    def start(self) -> None:
        if not self._thread:
            self._thread = threading.Thread(target=self._run, daemon=True, name="dns-prewake")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        self._stop.wait(5)
        while not self._stop.is_set():
            cfg = self.state.cfg.dns_prewake
            if not cfg:
                self._stop.wait(15)
                continue
            try:
                self.poll()
            except Exception:  # noqa: BLE001 - keep the watcher alive
                LOG.exception("DNS pre-wake failed")
            self._stop.wait(cfg.interval)

    def poll(self, now: float | None = None) -> list[str]:
        """One look at the query log. Returns the services it started to wake."""
        cfg = self.state.cfg.dns_prewake
        if not cfg:
            return []
        now = now or time.time()
        try:
            entries = self.fetch(cfg)
        except DnsError as err:
            if self.status.get("error") != str(err):
                LOG.warning("DNS pre-wake: %s", err)
            self.status.update(ok=False, error=str(err), checked=now)
            return []
        self.status.update(ok=True, error="", checked=now)
        woke = []
        newest = self.last_seen
        for ts, host, client in lookups(entries):
            if ts <= self.last_seen:
                continue
            newest = max(newest, ts)
            if now - ts > MAX_AGE or not client_ok(cfg, client):
                continue
            svc = self.state.dns_wake(host, client, now)
            if svc:
                woke.append(svc)
                self.status["last_hit"] = {"ts": ts, "host": host, "client": client}
        self.last_seen = newest
        return woke
