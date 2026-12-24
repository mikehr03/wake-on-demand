"""Push notifications (ntfy, Gotify, Discord, generic webhook e.g. Home Assistant)."""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

LOG = logging.getLogger("wake-on-demand")

TARGET_TYPES = ("ntfy", "gotify", "discord", "webhook")
EVENTS = ("wake", "ready", "timeout", "rejected", "sleep", "sleep_failed", "awake_long", "slow_boot", "report",
          "power_cycle", "ups", "job_started", "job_done", "job_failed", "quarantine", "disk_warning")
DEFAULT_ON = ("wake", "timeout", "sleep_failed", "awake_long", "slow_boot", "power_cycle", "ups", "job_failed",
              "quarantine", "disk_warning")
REJECTED_REPEAT_SECONDS = 3600

TEXTS = {
    "en": {
        "wake": ("Waking {server}", "{service} was requested ({trigger}) – magic packet sent."),
        "ready": ("{server} is up", "{service} answered after {seconds}s."),
        "timeout": ("{server} did not wake", "{service} was not reachable within {seconds}s."),
        "rejected": ("Unknown host", "Request for {host} was rejected (proxy {proxy})."),
        "sleep": ("{server} goes to sleep", "Sleep command sent ({reason})."),
        "sleep_failed": ("{server} could not be put to sleep", "{error}"),
        "awake_long": ("{server} is not sleeping", "{server} has been awake for {hours} h. {hint}"),
        "slow_boot": ("{server} booted slowly", "{service} took {seconds}s – usually {median}s. Disk or update?"),
        "report": ("wake-on-demand: your {period}", "{summary}"),
        "power_cycle": ("{server}: power cycle", "{server} did not wake – switching {entity} off and on again."),
        "ups": ("UPS on battery", "Servers go to sleep shortly; no wakes until power is back ({state})."),
        "job_started": ("{job} started", "{job} runs on {server} ({source})."),
        "job_done": ("{job} done", "{job} on {server} finished after {seconds} s."),
        "job_failed": ("{job} failed", "{job} on {server}: {error}"),
        "quarantine": ("{client} may not wake {server}", "{count} false wakes – blocked for {hours} h. Release it in the dashboard."),
        "disk_warning": ("{server}: disk problem", "{warnings}"),
        "test": ("wake-on-demand test", "Notifications work."),
    },
    "de": {
        "wake": ("{server} wird geweckt", "{service} wurde aufgerufen ({trigger}) – Magic Packet gesendet."),
        "ready": ("{server} ist wach", "{service} antwortet nach {seconds} s."),
        "timeout": ("{server} ist nicht aufgewacht", "{service} war nach {seconds} s nicht erreichbar."),
        "rejected": ("Unbekannter Host", "Anfrage für {host} wurde abgelehnt (Proxy {proxy})."),
        "sleep": ("{server} geht schlafen", "Schlafbefehl gesendet ({reason})."),
        "sleep_failed": ("{server} konnte nicht schlafen gelegt werden", "{error}"),
        "awake_long": ("{server} schläft nicht", "{server} ist seit {hours} Std. wach. {hint}"),
        "slow_boot": ("{server} bootet langsam", "{service} brauchte {seconds} s – sonst {median} s. Platte oder Update?"),
        "report": ("wake-on-demand: deine {period}", "{summary}"),
        "power_cycle": ("{server}: Strom aus und an", "{server} ist nicht aufgewacht – {entity} wird kurz aus- und wieder eingeschaltet."),
        "ups": ("USV im Batteriebetrieb", "Die Server werden gleich schlafen gelegt; kein Wecken, bis der Strom zurück ist ({state})."),
        "job_started": ("{job} gestartet", "{job} läuft auf {server} ({source})."),
        "job_done": ("{job} fertig", "{job} auf {server} ist nach {seconds} s fertig."),
        "job_failed": ("{job} fehlgeschlagen", "{job} auf {server}: {error}"),
        "quarantine": ("{client} darf {server} nicht mehr wecken", "{count} Fehlwecker – für {hours} Std. gesperrt. Freigeben im Dashboard."),
        "disk_warning": ("{server}: Problem mit einer Platte", "{warnings}"),
        "test": ("wake-on-demand Test", "Benachrichtigungen funktionieren."),
    },
}
PRIORITY = {"wake": 3, "ready": 3, "timeout": 4, "rejected": 3, "sleep": 2, "sleep_failed": 4,
            "awake_long": 4, "slow_boot": 4, "report": 2, "power_cycle": 4, "ups": 5, "test": 3,
            "job_started": 2, "job_done": 2, "job_failed": 4, "quarantine": 3, "disk_warning": 4}
TAGS = {"wake": "alarm_clock", "ready": "white_check_mark", "timeout": "warning", "rejected": "no_entry",
        "sleep": "zzz", "sleep_failed": "warning", "awake_long": "electric_plug",
        "slow_boot": "turtle", "report": "bar_chart",
        "power_cycle": "electric_plug", "ups": "battery", "test": "bell",
        "job_started": "gear", "job_done": "white_check_mark", "job_failed": "warning",
        "quarantine": "no_entry", "disk_warning": "floppy_disk"}
# ntfy action buttons: labels per language
ACTION_LABELS = {
    "en": {"keep": "Keep awake 2 h", "sleep": "Sleep now", "cancel": "Cancel job", "rerun": "Run again"},
    "de": {"keep": "2 Std. wach halten", "sleep": "Jetzt schlafen", "cancel": "Job abbrechen", "rerun": "Nochmal starten"},
}


class NotifyError(ValueError):
    pass


@dataclass(frozen=True)
class Target:
    type: str
    url: str
    token: str = ""


@dataclass(frozen=True)
class ActionsConfig:
    """Buttons in ntfy notifications: they call the /v1 API of this instance."""
    url: str            # how the phone reaches wake-on-demand, e.g. https://wake.example.com
    token: str          # an API token with the "control" scope


@dataclass(frozen=True)
class NotifyConfig:
    targets: tuple[Target, ...] = ()
    events: frozenset[str] = field(default_factory=lambda: frozenset({"wake", "timeout"}))
    language: str = "en"
    actions: ActionsConfig | None = None


def parse_notifications(raw: Any) -> NotifyConfig:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise NotifyError("notifications must be a mapping")
    targets = []
    for i, t in enumerate(raw.get("targets") or []):
        if not isinstance(t, dict):
            raise NotifyError(f"notifications.targets[{i}] must be a mapping")
        kind = str(t.get("type", "")).strip().lower()
        url = str(t.get("url", "")).strip()
        if kind not in TARGET_TYPES:
            raise NotifyError(f"notifications.targets[{i}].type must be one of {', '.join(TARGET_TYPES)}")
        if not url.startswith(("http://", "https://")):
            raise NotifyError(f"notifications.targets[{i}].url must start with http:// or https://")
        if kind == "gotify" and not t.get("token"):
            raise NotifyError(f"notifications.targets[{i}]: Gotify needs an app token")
        targets.append(Target(kind, url, str(t.get("token") or "")))
    events = {e for e in EVENTS if raw.get(f"on_{e}", e in DEFAULT_ON)}
    lang = str(raw.get("language") or "en").lower()
    actions = None
    act = raw.get("actions") or {}
    if not isinstance(act, dict):
        raise NotifyError("notifications.actions must be a mapping with url and token")
    if str(act.get("url") or "").strip():
        url = str(act["url"]).strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise NotifyError("notifications.actions.url must start with http:// or https://")
        if not str(act.get("token") or "").strip():
            raise NotifyError("notifications.actions.token is required (an API token with the control scope)")
        actions = ActionsConfig(url, str(act["token"]).strip())
    return NotifyConfig(tuple(targets), frozenset(events), lang if lang in TEXTS else "en", actions)


def _quote(value: str) -> str:
    return "'" + value.replace("'", "") + "'"


def ntfy_actions(cfg: NotifyConfig, event: str, data: dict) -> str:
    """The ntfy "Actions" header for this event, or "" (max. 3 buttons)."""
    act = cfg.actions
    server = str(data.get("server_key") or "")
    if not act or not server:
        return ""
    labels = ACTION_LABELS.get(cfg.language, ACTION_LABELS["en"])
    auth = f"headers.Authorization=Bearer {act.token}"

    def button(label: str, path: str, body: str = "") -> str:
        parts = ["http", label, f"{act.url}{path}", "method=POST", auth]
        if body:
            parts += ["headers.Content-Type=application/json", f"body={_quote(body)}"]
        return ", ".join(parts + ["clear=true"])

    quoted = urllib.parse.quote(server, safe="")
    buttons = []
    if event in ("wake", "ready", "awake_long"):
        buttons.append(button(labels["keep"], f"/v1/server/{quoted}/keep-awake", '{"hours": 2}'))
        if data.get("can_sleep"):
            buttons.append(button(labels["sleep"], f"/v1/server/{quoted}/sleep"))
    job = urllib.parse.quote(str(data.get("job_key") or ""), safe="")
    if job and event == "job_started":
        buttons.append(button(labels["cancel"], f"/v1/job/{job}/cancel"))
    if job and event == "job_failed":
        buttons.append(button(labels["rerun"], f"/v1/job/{job}/run"))
    return "; ".join(buttons[:3])


def _post(url: str, body: bytes, headers: dict[str, str]) -> None:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310 - user-configured URL
        resp.read(256)


def _latin1(text: str) -> str:
    return text.encode("latin-1", "replace").decode("latin-1")


def send_to(target: Target, event: str, title: str, message: str, data: dict, actions: str = "") -> None:
    if target.type == "ntfy":
        headers = {"Title": title.encode("utf-8").decode("latin-1", "replace"),
                   "Tags": TAGS.get(event, ""), "Priority": str(PRIORITY.get(event, 3))}
        if target.token:
            headers["Authorization"] = f"Bearer {target.token}"
        if actions:
            headers["Actions"] = _latin1(actions)
        _post(target.url, message.encode(), headers)
    elif target.type == "gotify":
        url = target.url.rstrip("/")
        if not url.endswith("/message"):
            url += "/message"
        url += "?" + urllib.parse.urlencode({"token": target.token})
        _post(url, json.dumps({"title": title, "message": message, "priority": PRIORITY.get(event, 3) + 2}).encode(),
              {"Content-Type": "application/json"})
    elif target.type == "discord":
        _post(target.url, json.dumps({"content": f"**{title}**\n{message}"}).encode(),
              {"Content-Type": "application/json"})
    else:  # webhook (Home Assistant, n8n, …)
        headers = {"Content-Type": "application/json"}
        if target.token:
            headers["Authorization"] = f"Bearer {target.token}"
        public = {k: v for k, v in data.items() if k not in ("can_sleep",)}
        _post(target.url, json.dumps({"event": event, "title": title, "message": message, **public}).encode(), headers)


class Notifier:
    def __init__(self, get_config) -> None:
        self._get = get_config
        self._rejected_seen: dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def render(cfg: NotifyConfig, event: str, **data: Any) -> tuple[str, str]:
        title, msg = TEXTS[cfg.language][event]
        fmt = {k: ("–" if v in (None, "") else v) for k, v in data.items()}
        return title.format_map(_Default(fmt)), msg.format_map(_Default(fmt))

    def notify(self, event: str, **data: Any) -> None:
        cfg: NotifyConfig = self._get()
        if not cfg.targets or event not in cfg.events:
            return
        if event == "rejected":
            host = str(data.get("host", ""))
            now = time.time()
            with self._lock:
                if now - self._rejected_seen.get(host, 0) < REJECTED_REPEAT_SECONDS:
                    return
                self._rejected_seen[host] = now
        title, message = self.render(cfg, event, **data)
        threading.Thread(target=self._send_all, args=(cfg, event, title, message, data),
                         daemon=True, name="notify").start()

    @staticmethod
    def _send_all(cfg: NotifyConfig, event: str, title: str, message: str, data: dict) -> list[dict]:
        results = []
        actions = ntfy_actions(cfg, event, data)
        for t in cfg.targets:
            try:
                send_to(t, event, title, message, data, actions if t.type == "ntfy" else "")
                results.append({"type": t.type, "ok": True})
            except Exception as err:  # network errors must never break waking
                LOG.warning("Notification via %s failed: %s", t.type, err)
                results.append({"type": t.type, "ok": False, "error": str(err)})
        return results

    @classmethod
    def test(cls, cfg: NotifyConfig) -> list[dict]:
        title, message = cls.render(cfg, "test")
        return cls._send_all(cfg, "test", title, message, {})


class _Default(dict):
    def __missing__(self, key: str) -> str:
        return "–"
