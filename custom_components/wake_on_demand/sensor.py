"""Sensors per server: status, boot times, energy, timers and reasons."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import (SensorDeviceClass, SensorEntity, SensorEntityDescription,
                                             SensorStateClass)
from homeassistant.const import UnitOfEnergy, UnitOfPower, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WodConfigEntry
from .entity import WodJobEntity, WodServerEntity

FOREVER = 5 * 365 * 24 * 3600


def _ts(value: Any) -> datetime | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return datetime.fromtimestamp(value, timezone.utc)


def _until(value: Any) -> datetime | None:
    # "Keep awake until stopped" is stored as a time years ahead; show it as unknown + attribute.
    stamp = _ts(value)
    if stamp and stamp.timestamp() - datetime.now(timezone.utc).timestamp() > FOREVER:
        return None
    return stamp


SYMBOLS = {"€": "EUR", "$": "USD", "£": "GBP", "fr.": "CHF", "kr": "SEK", "zł": "PLN"}


def currency(value: Any) -> str:
    """The app stores a symbol such as €; Home Assistant wants an ISO code."""
    value = str(value or "").strip()
    if len(value) == 3 and value.isalpha():
        return value.upper()
    return SYMBOLS.get(value, "EUR")


def _status(s: dict) -> str:
    if s.get("waking"):
        return "waking"
    if s.get("awake"):
        return "busy" if s.get("busy_reason") else "awake"
    return "asleep"


@dataclass(frozen=True, kw_only=True)
class WodSensorDescription(SensorEntityDescription):
    value: Callable[[dict], Any]
    present: Callable[[dict], bool] = lambda s: True


SENSORS = (
    WodSensorDescription(key="status", device_class=SensorDeviceClass.ENUM,
                         options=["asleep", "waking", "awake", "busy"], value=_status),
    WodSensorDescription(key="last_wake", device_class=SensorDeviceClass.TIMESTAMP,
                         value=lambda s: _ts(s.get("last_wake"))),
    WodSensorDescription(key="last_boot", device_class=SensorDeviceClass.DURATION,
                         native_unit_of_measurement=UnitOfTime.SECONDS, entity_category=EntityCategory.DIAGNOSTIC,
                         value=lambda s: s.get("last_boot_seconds")),
    WodSensorDescription(key="typical_boot", device_class=SensorDeviceClass.DURATION,
                         native_unit_of_measurement=UnitOfTime.SECONDS, entity_category=EntityCategory.DIAGNOSTIC,
                         value=lambda s: s.get("typical_boot_seconds")),
    WodSensorDescription(key="sleep_in", device_class=SensorDeviceClass.DURATION,
                         native_unit_of_measurement=UnitOfTime.SECONDS, value=lambda s: s.get("sleep_in")),
    WodSensorDescription(key="idle", device_class=SensorDeviceClass.DURATION,
                         native_unit_of_measurement=UnitOfTime.SECONDS, entity_category=EntityCategory.DIAGNOSTIC,
                         value=lambda s: s.get("idle_seconds")),
    WodSensorDescription(key="next_wake", device_class=SensorDeviceClass.TIMESTAMP,
                         value=lambda s: _ts(s.get("next_wake"))),
    WodSensorDescription(key="keep_awake_until", device_class=SensorDeviceClass.TIMESTAMP,
                         value=lambda s: _until(s.get("keep_awake_until"))),
    WodSensorDescription(key="kept_awake_by", value=lambda s: s.get("kept_awake_by") or s.get("busy_reason")),
    WodSensorDescription(key="last_wake_used", device_class=SensorDeviceClass.ENUM, options=["used", "false"],
                         value=lambda s: s.get("last_wake_verdict") or None),
    WodSensorDescription(key="last_wake_energy", device_class=SensorDeviceClass.ENERGY,
                         native_unit_of_measurement=UnitOfEnergy.WATT_HOUR, suggested_display_precision=0,
                         value=lambda s: s.get("last_wake_wh"), present=lambda s: s.get("watts") is not None),
    WodSensorDescription(key="power", device_class=SensorDeviceClass.POWER,
                         native_unit_of_measurement=UnitOfPower.WATT, state_class=SensorStateClass.MEASUREMENT,
                         value=lambda s: s.get("watts"), present=lambda s: s.get("watts") is not None),
    WodSensorDescription(key="energy_today", device_class=SensorDeviceClass.ENERGY,
                         native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                         state_class=SensorStateClass.TOTAL_INCREASING, suggested_display_precision=2,
                         value=lambda s: s.get("energy_today_kwh"),
                         present=lambda s: s.get("energy_today_kwh") is not None),
    WodSensorDescription(key="predicted_use", device_class=SensorDeviceClass.TIMESTAMP,
                         value=lambda s: _ts((s.get("prediction") or {}).get("next_use")),
                         present=lambda s: s.get("prediction") is not None),
    WodSensorDescription(key="cost_today", device_class=SensorDeviceClass.MONETARY, suggested_display_precision=2,
                         value=lambda s: s.get("cost_today"), present=lambda s: s.get("cost_today") is not None),
)


async def async_setup_entry(hass: HomeAssistant, entry: WodConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [ServerSensor(coordinator, key, d)
                                    for key, server in coordinator.data["servers"].items()
                                    for d in SENSORS if d.present(server)]
    entities += [JobSensor(coordinator, job) for job in (coordinator.data.get("jobs") or {})]
    add(entities)


class ServerSensor(WodServerEntity, SensorEntity):
    entity_description: WodSensorDescription

    def __init__(self, coordinator, key, description: WodSensorDescription) -> None:
        super().__init__(coordinator, key, description.key)
        self.entity_description = description
        if description.key == "cost_today":
            self._attr_native_unit_of_measurement = currency(coordinator.data.get("currency"))

    @property
    def native_value(self):
        return self.entity_description.value(self.server)

    @property
    def extra_state_attributes(self):
        if self.entity_description.key == "keep_awake_until":
            stamp = _ts(self.server.get("keep_awake_until"))
            return {"until_stopped": bool(stamp) and _until(self.server.get("keep_awake_until")) is None}
        if self.entity_description.key == "predicted_use":
            p = self.server.get("prediction") or {}
            return {"share": p.get("next_share"), "usual": p.get("usual"), "weeks": p.get("weeks"),
                    "usually_idle_now": p.get("quiet_ahead")}
        if self.entity_description.key == "last_wake":
            return {"result": self.server.get("last_wake_status")}
        if self.entity_description.key == "last_wake_energy":
            return {"cost": self.server.get("last_wake_cost")}
        return None


class JobSensor(WodJobEntity, SensorEntity):
    """Status of a job (e.g. the night import), with the current step as attributes."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["never", "running", "ok", "error", "cancelled"]

    def __init__(self, coordinator, job: str) -> None:
        super().__init__(coordinator, job, "job_status")

    @property
    def native_value(self) -> str:
        if self.job.get("running"):
            return "running"
        return (self.job.get("last") or {}).get("status") or "never"

    @property
    def extra_state_attributes(self):
        last = self.job.get("last") or {}
        return {"step": last.get("step"), "steps": last.get("steps"), "current": last.get("current") or None,
                "message": last.get("message") or None, "started": _ts(last.get("started")),
                "finished": _ts(last.get("finished")), "next_run": _ts(self.job.get("next_run")),
                "plan": self.job.get("steps"), "job": self.job_key}
