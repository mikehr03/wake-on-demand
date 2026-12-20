"""Update hint: is there a newer release on GitHub? (``update_check: true``, off by default)

Asks the GitHub API at most twice a day, from the background loop. Nothing is
downloaded or installed – the dashboard only shows a link to the release notes.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request
from typing import Any

LOG = logging.getLogger("wake-on-demand")
REPO = "mikehr03/wake-on-demand"
URL = f"https://api.github.com/repos/{REPO}/releases/latest"
EVERY = 12 * 3600
_running = threading.Lock()


def parse_version(v: str) -> tuple[int, ...] | None:
    m = re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?", (v or "").strip())
    return tuple(int(x or 0) for x in m.groups()) if m else None


def current() -> str:
    return os.environ.get("WAKE_VERSION") or "dev"


def fetch() -> dict:
    req = urllib.request.Request(URL, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "wake-on-demand-update-check"})
    with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310 - fixed https URL
        data = json.loads(resp.read(500_000) or b"{}")
    return {"tag": str(data.get("tag_name") or ""), "name": str(data.get("name") or ""),
            "url": str(data.get("html_url") or f"https://github.com/{REPO}/releases"),
            "published": str(data.get("published_at") or "")}


def maybe_check(store: Any, now: float | None = None, *, wait: bool = False) -> None:
    now = now or time.time()
    try:
        last = float(store.kv_get("update:checked", "0") or 0)
    except ValueError:
        last = 0.0
    if now - last < EVERY or not _running.acquire(blocking=False):
        return

    def run() -> None:
        try:
            store.kv_set("update:checked", str(now))
            info = fetch()
            store.kv_set("update:latest", json.dumps(info))
            if is_newer(info.get("tag", ""), current()):
                LOG.info("Update available: %s (%s)", info["tag"], info["url"])
        except Exception as err:  # noqa: BLE001 - only a hint
            LOG.debug("Update check failed: %s", err)
        finally:
            _running.release()

    if wait:
        run()
    else:
        threading.Thread(target=run, daemon=True, name="update-check").start()


def is_newer(latest: str, installed: str) -> bool:
    a, b = parse_version(latest), parse_version(installed)
    return bool(a and b and a > b)


def info(store: Any, enabled: bool) -> dict | None:
    if not enabled:
        return None
    try:
        latest = json.loads(store.kv_get("update:latest", "") or "{}")
    except ValueError:
        latest = {}
    tag = latest.get("tag", "")
    return {"current": current(), "latest": tag, "url": latest.get("url", ""),
            "available": is_newer(tag, current()), "checked": float(store.kv_get("update:checked", "0") or 0) or None}
