"""Home Assistant integration over MQTT (discovery, state, commands).

With ``mqtt.enabled`` every server shows up in Home Assistant as a device with
sensors (awake, waking, last wake, boot time, idle time, next scheduled wake, …),
buttons (wake, sleep), switches (auto-sleep, scheduled wake, quiet hours),
a "keep awake" number and an event entity. Every service gets an "up" sensor.

Topics (``base_topic`` defaults to ``wake-on-demand``)::

    <base>/status                     online | offline (retained, last will)
    <base>/<server>/state             JSON with everything below (retained)
    <base>/<server>/event             JSON {"event_type": "wake", ...}
    <base>/<server>/wake/set          any payload → wake
    <base>/<server>/sleep/set         any payload → sleep (needs a sleep method)
    <base>/<server>/keep_awake/set    hours (0 = off)
    <base>/<server>/<switch>/set      ON | OFF  (auto_sleep, wake_schedule, quiet_hours)
    <base>/hub/state                  totals for the whole instance
    <base>/job/<job>/state            JSON with status, step, current step, message (retained)
    <base>/job/<job>/run/set          any payload → run the job (cancel/set cancels it)
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from automation import Automation

LOG = logging.getLogger("wake-on-demand")
SWITCHES = {"auto_sleep": "Auto-sleep", "wake_schedule": "Scheduled wake", "quiet_hours": "Quiet hours"}
EVENT_TYPES = ["wake", "ready", "timeout", "sleep", "sleep_failed", "awake_long", "power_up", "power_down",
               "slow_boot", "busy", "power_cycle"]
HUB_EVENT_TYPES = ["report", "someone_home", "nobody_home", "on_battery", "power_back"]
FOREVER_HOURS = 24 * 365 * 10


class MQTTError(ValueError):
    pass


@dataclass(frozen=True)
class MQTTConfig:
    enabled: bool = False
    host: str = ""
    port: int = 1883
    username: str = ""
    password: str = ""
    tls: bool = False
    discovery_prefix: str = "homeassistant"
    base_topic: str = "wake-on-demand"


def parse_mqtt(raw: Any, env_password: str | None = None) -> MQTTConfig | None:
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise MQTTError("mqtt must be a mapping (host, port, username, password)")
    enabled = bool(raw.get("enabled", True))
    host = str(raw.get("host") or "").strip()
    if enabled and not host:
        raise MQTTError("mqtt.host is required (the address of your MQTT broker, e.g. Mosquitto)")
    try:
        port = int(raw.get("port") or (8883 if raw.get("tls") else 1883))
    except (TypeError, ValueError):
        raise MQTTError("mqtt.port must be a number") from None
    base = str(raw.get("base_topic") or "wake-on-demand").strip().strip("/")
    prefix = str(raw.get("discovery_prefix") or "homeassistant").strip().strip("/")
    if not base or "#" in base or "+" in base:
        raise MQTTError("mqtt.base_topic must be a plain topic like wake-on-demand")
    return MQTTConfig(enabled, host, port, str(raw.get("username") or ""),
                      str(env_password or raw.get("password") or ""), bool(raw.get("tls", False)), prefix, base)


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


def _disk_problem(result: dict | None) -> bool | None:
    if not result:
        return None
    return bool(result.get("warnings")) or (bool(result.get("error")) and not result.get("disks"))


def _prediction(state: Any, key: str, server: Any) -> dict:
    if not server.predict:
        return {}
    p = state.prediction(key) or {}
    return {"predicted_use": _iso(p.get("next_use")), "predicted_share": p.get("next_share"),
            "usual_times": ", ".join(p.get("usual") or []) or None}


def server_state(auto: "Automation", key: str) -> dict:
    """Everything Home Assistant shows for one server."""
    state = auto.state
    cfg, wakers = state.snapshot()
    server = cfg.servers[key]
    w = wakers[key]
    info = auto.server_info(key)
    awake = auto.up.get(key, False)
    waking = bool(w.waiting or w._background)
    quiet = state.quiet_now(server)
    if waking:
        status = "waking"
    elif info["sleeping"] and awake:
        status = "going_to_sleep"
    elif awake:
        status = "awake"
    elif quiet:
        status = "quiet"
    else:
        status = "asleep"
    last = state.events.last_wake(key) or {}
    stats = state.events.stats()["servers"].get(key, {})
    keep_left = state.keep_awake_left(key)
    since = info["awake_since"] if awake else None
    return {
        "status": status,
        "awake": awake,
        "waking": waking,
        "quiet_hours_active": quiet,
        "awake_too_long": bool(info.get("awake_too_long")),
        "awake_since": _iso(since),
        "awake_hours": round((time.time() - since) / 3600, 2) if since else 0,
        "idle_minutes": round(info["idle_seconds"] / 60) if awake else None,
        "sleep_in_minutes": round(info["sleep_in"] / 60) if awake and "sleep_in" in info else None,
        "last_wake": _iso(last.get("ts")),
        "last_wake_result": last.get("status"),
        "last_wake_trigger": (f"{last.get('host') or ''}{last.get('path') or ''}" if last.get("source") == "request"
                              else last.get("source")) if last else None,
        "last_wake_wh": last.get("wh"),
        "last_wake_cost": last.get("cost"),
        "last_wake_verdict": last.get("verdict") or None,
        "disk_problem": _disk_problem(state.smart_result(key)) if server.smart else None,
        "disk_warnings": "; ".join((state.smart_result(key) or {}).get("warnings") or []) if server.smart else None,
        **_prediction(state, key, server),
        "last_boot_seconds": w.last_boot_seconds if w.last_boot_seconds is not None else last.get("wait_seconds"),
        "wakes_24h": stats.get("wakes_24h") or 0,
        "wakes_7d": stats.get("wakes_7d") or 0,
        "avg_boot_7d": stats.get("avg_boot_7d"),
        "waiting_requests": w.waiting,
        "next_scheduled_wake": _iso(info.get("next_wake")),
        "keep_awake_hours": 0 if not keep_left else (FOREVER_HOURS if keep_left > 86400 * 365
                                                     else round(keep_left / 3600, 1)),
        "keep_awake_until": _iso(info.get("keep_awake_until")) if keep_left < 86400 * 365 else None,
        "power_w": info.get("watts"),
        "energy_today_kwh": info.get("energy_today_kwh"),
        "cost_today": info.get("cost_today"),
        "held_by": ", ".join(h["reason"] for h in info.get("holds") or []) or None,
        "busy_reason": info.get("busy_reason"),
        "auto_sleep": "ON" if info["switches"]["auto_sleep"] else "OFF",
        "wake_schedule": "ON" if info["switches"]["wake_schedule"] else "OFF",
        "quiet_hours": "ON" if info["switches"]["quiet_hours"] else "OFF",
        "services": {s.key: auto.service_up.get(s.key, False) for s in cfg.services_of(key)},
    }


class MQTTBridge:
    """One connection to the broker; rebuilt when the mqtt settings change."""

    def __init__(self, auto: "Automation", cfg: MQTTConfig) -> None:
        import paho.mqtt.client as mqtt  # imported lazily: only needed when enabled

        self.auto = auto
        self.cfg = cfg
        self.base = cfg.base_topic
        self._published: set[str] = set()
        self._last_discovery = ""
        self._lock = threading.Lock()
        self.connected = False
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{cfg.base_topic}-{int(time.time())}")
        if cfg.username:
            self.client.username_pw_set(cfg.username, cfg.password or None)
        if cfg.tls:
            self.client.tls_set()
        self.client.will_set(f"{self.base}/status", "offline", retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(2, 60)
        self.client.connect_async(cfg.host, cfg.port, keepalive=60)
        self.client.loop_start()
        auto.state.listeners.append(self._on_state_event)
        LOG.info("MQTT: connecting to %s:%d", cfg.host, cfg.port)

    # -- lifecycle ------------------------------------------------------------ #
    @classmethod
    def sync(cls, auto: "Automation") -> None:
        """Start, stop or rebuild the bridge to match the current config."""
        cfg = auto.state.cfg.mqtt
        current = auto.mqtt
        if current and (not cfg or not cfg.enabled or cfg != current.cfg):
            current.stop()
            auto.mqtt = None
            current = None
        if not current and cfg and cfg.enabled:
            try:
                auto.mqtt = cls(auto, cfg)
            except Exception as err:  # noqa: BLE001
                LOG.warning("MQTT could not start: %s", err)

    def stop(self) -> None:
        try:
            self.auto.state.listeners.remove(self._on_state_event)
        except ValueError:
            pass
        try:
            self.client.publish(f"{self.base}/status", "offline", retain=True).wait_for_publish(2)
        except Exception:  # noqa: BLE001
            pass
        self.client.disconnect()
        self.client.loop_stop()

    def _on_connect(self, client, _userdata, _flags, reason_code, _props=None) -> None:
        if reason_code.is_failure:
            LOG.warning("MQTT connection refused: %s", reason_code)
            return
        self.connected = True
        LOG.info("MQTT connected to %s:%d", self.cfg.host, self.cfg.port)
        client.subscribe(f"{self.base}/+/+/set")
        client.subscribe(f"{self.base}/job/+/+/set")
        client.subscribe(f"{self.cfg.discovery_prefix}/status")
        client.publish(f"{self.base}/status", "online", retain=True)
        self.publish_discovery()
        self.publish_all()

    def _on_disconnect(self, _client, _userdata, _flags, reason_code, _props=None) -> None:
        self.connected = False
        if reason_code and not reason_code.is_failure:
            return
        LOG.warning("MQTT disconnected (%s) – reconnecting", reason_code)

    # -- commands from Home Assistant ----------------------------------------- #
    def _on_message(self, _client, _userdata, msg) -> None:
        topic, payload = msg.topic, msg.payload.decode("utf-8", "replace").strip()
        if topic == f"{self.cfg.discovery_prefix}/status":
            if payload == "online":  # Home Assistant restarted: send everything again
                self._last_discovery = ""
                self.publish_discovery()
                self.publish_all()
            return
        try:
            self.handle_command(topic, payload)
        except Exception:  # noqa: BLE001
            LOG.exception("MQTT command %s failed", topic)

    def handle_command(self, topic: str, payload: str) -> None:
        parts = topic[len(self.base) + 1:].split("/")
        if len(parts) == 4 and parts[0] == "job" and parts[3] == "set":
            self.handle_job(parts[1], parts[2])
            return
        if len(parts) != 3 or parts[2] != "set":
            return
        key, cmd = parts[0], parts[1]
        state = self.auto.state
        if key not in state.cfg.servers:
            return
        name = state.cfg.servers[key].name
        if cmd == "wake":
            LOG.info("Home Assistant: wake %s", name)
            state.note_activity(key)
            state.wake_server(key, source="homeassistant")
        elif cmd == "sleep":
            LOG.info("Home Assistant: sleep %s", name)
            threading.Thread(target=state.sleep_server, args=(key,), kwargs={"source": "homeassistant"},
                             daemon=True).start()
        elif cmd == "keep_awake":
            try:
                hours = float(payload or 0)
            except ValueError:
                hours = 0
            if payload.upper() == "ON":
                hours = FOREVER_HOURS
            state.runtime.set_keep_awake(key, time.time() + hours * 3600 if hours > 0 else 0)
            LOG.info("Home Assistant: keep %s awake for %s h", name, hours)
        elif cmd in SWITCHES:
            state.runtime.set_enabled(key, cmd, payload.upper() in ("ON", "1", "TRUE"))
            LOG.info("Home Assistant: %s for %s %s", SWITCHES[cmd], name, payload.upper())
        else:
            return
        state.audit("Home Assistant", cmd, key, payload[:40] if cmd not in ("wake", "sleep") else "")
        self.publish_server(key)

    def handle_job(self, key: str, cmd: str) -> None:
        state = self.auto.state
        job = state.cfg.jobs.get(key)
        if not job or state.cfg.primary:
            return
        if cmd == "run":
            ok, msg = state.jobs.start(key, "homeassistant")
            LOG.info("Home Assistant: run job %s%s", job.name, "" if ok else f" ({msg})")
            if ok:
                state.audit("Home Assistant", "job", job.server, key)
        elif cmd == "cancel" and state.jobs.cancel(key):
            LOG.info("Home Assistant: cancel job %s", job.name)
            state.audit("Home Assistant", "job_cancel", job.server, key)
        self.publish_job(key)

    def publish_job(self, key: str) -> None:
        if not self.connected or key not in self.auto.state.cfg.jobs:
            return
        last = self.auto.state.jobs.last(key) or {}
        self.client.publish(f"{self.base}/job/{key}/state", json.dumps({
            "status": last.get("status") or "never", "step": last.get("step"), "steps": last.get("steps"),
            "current": last.get("current") or None, "message": last.get("message") or None,
            "started": _iso(last.get("started")), "finished": _iso(last.get("finished"))}), retain=True)

    # -- state ------------------------------------------------------------------ #
    def _on_state_event(self, event: str, server: str, data: dict) -> None:
        if event == "power":
            event = "power_up" if data.get("up") else "power_down"
        if not server:   # hub-wide: reports, presence
            if event == "presence":
                event = "someone_home" if data.get("home") else "nobody_home"
            elif event == "ups":
                event = "on_battery" if data.get("on_battery") else "power_back"
            if self.connected and event in HUB_EVENT_TYPES:
                self.client.publish(f"{self.base}/hub/event", json.dumps({"event_type": event, **data}))
            return
        if event == "job" and data.get("job"):
            self.publish_job(data["job"])
        if self.connected and event in EVENT_TYPES:
            self.client.publish(f"{self.base}/{server}/event", json.dumps({"event_type": event, **data}))
        threading.Timer(1.0, self.publish_server, args=(server,)).start()

    def publish_server(self, key: str) -> None:
        if not self.connected or key not in self.auto.state.cfg.servers:
            return
        self.client.publish(f"{self.base}/{key}/state", json.dumps(server_state(self.auto, key)), retain=True)

    def publish_all(self) -> None:
        if not self.connected:
            return
        if json.dumps(self.discovery(), sort_keys=True) != self._last_discovery:
            self.publish_discovery()   # servers, services or options changed
        for key in self.auto.state.cfg.servers:
            self.publish_server(key)
        for key in self.auto.state.cfg.jobs:
            self.publish_job(key)
        events = self.auto.state.events
        stats = events.stats()
        info = events.info()
        self.client.publish(f"{self.base}/hub/state", json.dumps({
            "wakes_24h": sum(s.get("wakes_24h") or 0 for s in stats["servers"].values()),
            "suppressed_24h": stats["suppressed_24h"],
            "rejected_24h": stats["rejected_24h"],
            "history_mb": round(info["size_bytes"] / 1048576, 2),
            "servers_awake": sum(1 for v in self.auto.up.values() if v),
            "someone_home": self.auto.home,
            "on_battery": self.auto.state.on_battery,
            "price_now": self.auto.price,
        }), retain=True)

    # -- discovery -------------------------------------------------------------- #
    def discovery(self) -> dict[str, dict]:
        """topic -> config payload for every entity."""
        cfg = self.auto.state.cfg
        base, avail = self.base, [{"topic": f"{self.base}/status"}]
        hub_dev = {"identifiers": ["wake_on_demand_hub"], "name": "wake-on-demand",
                   "manufacturer": "wake-on-demand", "model": "Wake-on-LAN gateway"}
        out: dict[str, dict] = {}

        def add(component: str, node: str, obj: str, payload: dict) -> None:
            payload.setdefault("availability", avail)
            payload.setdefault("unique_id", f"wod_{node}_{obj}")
            payload.setdefault("object_id", f"wod_{node}_{obj}")
            out[f"{self.cfg.discovery_prefix}/{component}/wod_{node}/{obj}/config"] = payload

        hub_state = f"{base}/hub/state"
        for obj, name, unit, icon in (
            ("wakes_24h", "Wakes (24 h)", None, "mdi:alarm"),
            ("suppressed_24h", "Suppressed requests (24 h)", None, "mdi:filter-remove"),
            ("rejected_24h", "Unknown hosts (24 h)", None, "mdi:shield-alert"),
            ("history_mb", "History size", "MB", "mdi:database"),
            ("servers_awake", "Servers awake", None, "mdi:server"),
        ):
            p = {"name": name, "state_topic": hub_state, "value_template": f"{{{{ value_json.{obj} }}}}",
                 "device": hub_dev, "icon": icon, "state_class": "measurement"}
            if unit:
                p["unit_of_measurement"] = unit
            add("sensor", "hub", obj, p)
        add("event", "hub", "event", {"name": "Events", "state_topic": f"{base}/hub/event",
                                      "event_types": HUB_EVENT_TYPES, "device": hub_dev})
        if cfg.presence:
            add("binary_sensor", "hub", "someone_home", {
                "name": "Someone home (as seen by wake-on-demand)", "state_topic": hub_state, "device": hub_dev,
                "value_template": "{{ 'ON' if value_json.someone_home else 'OFF' }}", "device_class": "presence"})
        if cfg.ups:
            add("binary_sensor", "hub", "on_battery", {
                "name": "UPS on battery (as seen by wake-on-demand)", "state_topic": hub_state, "device": hub_dev,
                "value_template": "{{ 'ON' if value_json.on_battery else 'OFF' }}", "device_class": "problem",
                "icon": "mdi:battery-alert"})

        for key, server in cfg.servers.items():
            st = f"{base}/{key}/state"
            dev = {"identifiers": [f"wake_on_demand_{key}"], "name": server.name,
                   "manufacturer": "wake-on-demand", "model": "Sleeping server",
                   "via_device": "wake_on_demand_hub"}

            def v(field: str) -> str:
                return f"{{{{ value_json.{field} }}}}"

            def b(field: str) -> str:
                return f"{{{{ 'ON' if value_json.{field} else 'OFF' }}}}"

            common = {"state_topic": st, "device": dev}
            add("binary_sensor", key, "awake", {**common, "name": "Awake", "value_template": b("awake"),
                                                "device_class": "running"})
            add("binary_sensor", key, "waking", {**common, "name": "Waking up", "value_template": b("waking"),
                                                 "icon": "mdi:alarm"})
            add("binary_sensor", key, "quiet_active", {**common, "name": "Quiet hours active",
                                                       "value_template": b("quiet_hours_active"),
                                                       "icon": "mdi:sleep"})
            add("sensor", key, "status", {**common, "name": "Status", "value_template": v("status"),
                                          "device_class": "enum", "icon": "mdi:power-sleep",
                                          "options": ["asleep", "waking", "awake", "quiet", "going_to_sleep"]})
            for obj, name, extra in (
                ("last_wake", "Last wake", {"device_class": "timestamp"}),
                ("awake_since", "Awake since", {"device_class": "timestamp"}),
                ("next_scheduled_wake", "Next scheduled wake", {"device_class": "timestamp"}),
                ("keep_awake_until", "Kept awake until", {"device_class": "timestamp"}),
                ("last_boot_seconds", "Last boot time", {"device_class": "duration", "unit_of_measurement": "s",
                                                         "state_class": "measurement"}),
                ("avg_boot_7d", "Average boot time (7 days)", {"device_class": "duration",
                                                                "unit_of_measurement": "s"}),
                ("awake_hours", "Awake for", {"device_class": "duration", "unit_of_measurement": "h"}),
                ("idle_minutes", "Idle for", {"device_class": "duration", "unit_of_measurement": "min"}),
                ("wakes_24h", "Wakes (24 h)", {"state_class": "measurement", "icon": "mdi:alarm"}),
                ("wakes_7d", "Wakes (7 days)", {"icon": "mdi:alarm"}),
                ("waiting_requests", "Waiting requests", {"state_class": "measurement", "icon": "mdi:timer-sand"}),
                ("last_wake_trigger", "Last wake trigger", {"icon": "mdi:gesture-tap"}),
                ("last_wake_verdict", "Last wake used", {"icon": "mdi:account-question"}),
            ):
                add("sensor", key, obj, {**common, "name": name, "value_template": v(obj), **extra})
            if server.power_sensor:
                add("sensor", key, "last_wake_energy", {**common, "name": "Energy of the last wake",
                                                        "value_template": v("last_wake_wh"),
                                                        "device_class": "energy", "unit_of_measurement": "Wh"})
                add("sensor", key, "energy_today", {**common, "name": "Energy today", "value_template":
                                                    v("energy_today_kwh"), "device_class": "energy",
                                                    "unit_of_measurement": "kWh", "state_class": "total_increasing"})
                if cfg.price_per_kwh or cfg.price_sensor:
                    add("sensor", key, "cost_today", {**common, "name": "Cost today", "value_template":
                                                      v("cost_today"), "device_class": "monetary",
                                                      "unit_of_measurement": {"€": "EUR", "$": "USD", "£": "GBP"}.get(
                                                          cfg.currency, cfg.currency), "icon": "mdi:cash"})
            if server.calendar or server.backup_windows or server.busy_checks:
                add("sensor", key, "held_by", {**common, "name": "Kept awake by", "value_template":
                                               "{{ value_json.held_by or value_json.busy_reason or 'nothing' }}",
                                               "icon": "mdi:lock-clock"})
            if server.auto_sleep_minutes:
                add("sensor", key, "sleep_in_minutes", {**common, "name": "Auto-sleep in",
                                                        "value_template": v("sleep_in_minutes"),
                                                        "device_class": "duration", "unit_of_measurement": "min"})
            if server.predict:
                add("sensor", key, "predicted_use", {**common, "name": "Predicted use",
                                                     "value_template": v("predicted_use"),
                                                     "device_class": "timestamp", "icon": "mdi:crystal-ball",
                                                     "json_attributes_topic": st,
                                                     "json_attributes_template":
                                                         "{{ {'share': value_json.predicted_share, "
                                                         "'usual': value_json.usual_times} | tojson }}"})
            if server.smart:
                add("binary_sensor", key, "disk_problem", {**common, "name": "Disk problem",
                                                           "value_template": b("disk_problem"),
                                                           "json_attributes_topic": st,
                                                           "json_attributes_template":
                                                               "{{ {'warnings': value_json.disk_warnings} | tojson }}",
                                                           "device_class": "problem", "entity_category": "diagnostic"})
            if server.awake_warning_hours:
                add("binary_sensor", key, "awake_too_long", {**common, "name": "Not sleeping",
                                                             "value_template": b("awake_too_long"),
                                                             "device_class": "problem"})
            add("button", key, "wake", {"name": "Wake", "command_topic": f"{base}/{key}/wake/set",
                                        "device": dev, "icon": "mdi:power"})
            if server.sleep:
                add("button", key, "sleep", {"name": "Sleep", "command_topic": f"{base}/{key}/sleep/set",
                                             "device": dev, "icon": "mdi:power-sleep"})
            add("number", key, "keep_awake", {
                **common, "name": "Keep awake (hours)", "command_topic": f"{base}/{key}/keep_awake/set",
                "value_template": "{{ [value_json.keep_awake_hours, 48] | min }}", "min": 0, "max": 48,
                "step": 0.5, "mode": "box", "unit_of_measurement": "h", "icon": "mdi:coffee"})
            for flag, name in SWITCHES.items():
                if flag == "auto_sleep" and not server.auto_sleep_minutes:
                    continue
                if flag == "wake_schedule" and not server.wake_schedule:
                    continue
                if flag == "quiet_hours" and not server.quiet_hours:
                    continue
                add("switch", key, flag, {**common, "name": name, "command_topic": f"{base}/{key}/{flag}/set",
                                          "value_template": v(flag), "icon": "mdi:toggle-switch"})
            add("event", key, "event", {"name": "Events", "state_topic": f"{base}/{key}/event",
                                        "event_types": EVENT_TYPES, "device": dev})
            for jkey, job in cfg.jobs.items():
                if job.server != key:
                    continue
                jst = f"{base}/job/{jkey}/state"
                add("sensor", key, f"job_{jkey}", {
                    "name": f"{job.name} status", "state_topic": jst, "device": dev,
                    "value_template": "{{ value_json.status }}", "device_class": "enum",
                    "options": ["never", "running", "ok", "error", "cancelled"], "icon": "mdi:playlist-play",
                    "json_attributes_topic": jst})
                add("button", key, f"job_{jkey}_run", {"name": f"{job.name}: run now", "device": dev,
                                                       "command_topic": f"{base}/job/{jkey}/run/set",
                                                       "icon": "mdi:play"})
                add("button", key, f"job_{jkey}_cancel", {"name": f"{job.name}: cancel", "device": dev,
                                                          "command_topic": f"{base}/job/{jkey}/cancel/set",
                                                          "icon": "mdi:stop"})
            for svc in cfg.services_of(key):
                add("binary_sensor", key, f"svc_{svc.key}", {
                    **common, "name": f"{svc.name} reachable", "device_class": "connectivity",
                    "value_template": f"{{{{ 'ON' if value_json.services.get('{svc.key}') else 'OFF' }}}}"})
        return out

    def publish_discovery(self) -> None:
        if not self.connected:
            return
        with self._lock:
            entries = self.discovery()
            for topic, payload in entries.items():
                self.client.publish(topic, json.dumps(payload), retain=True)
            for topic in self._published - entries.keys():
                self.client.publish(topic, "", retain=True)   # entity removed from the config
            self._published = set(entries)
            self._last_discovery = json.dumps(entries, sort_keys=True)


def test_connection(cfg: MQTTConfig, timeout: float = 6.0) -> tuple[bool, str]:
    """Connect once and report the result (for the dashboard's Test button)."""
    import paho.mqtt.client as mqtt

    done = threading.Event()
    result: dict[str, Any] = {}

    def on_connect(_c, _u, _f, reason_code, _p=None) -> None:
        result["rc"] = reason_code
        done.set()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{cfg.base_topic}-test-{int(time.time())}")
    if cfg.username:
        client.username_pw_set(cfg.username, cfg.password or None)
    if cfg.tls:
        client.tls_set()
    client.on_connect = on_connect
    try:
        client.connect(cfg.host, cfg.port, keepalive=10)
    except (OSError, ValueError) as err:
        return False, f"Not reachable: {err}"
    client.loop_start()
    try:
        if not done.wait(timeout):
            return False, "No answer from the broker"
        rc = result["rc"]
        if rc.is_failure:
            return False, f"Broker refused the connection: {rc}"
        return True, "Connected"
    finally:
        client.disconnect()
        client.loop_stop()
