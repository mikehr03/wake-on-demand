"""Number per server: keep awake for N hours (0 ends it)."""

from __future__ import annotations

import time

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WodConfigEntry
from .entity import WodServerEntity

MAX_HOURS = 24


async def async_setup_entry(hass: HomeAssistant, entry: WodConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    add(KeepAwake(coordinator, key, "keep_awake") for key in coordinator.data["servers"])


class KeepAwake(WodServerEntity, NumberEntity):
    _attr_native_min_value = 0
    _attr_native_max_value = MAX_HOURS
    _attr_native_step = 0.5
    _attr_mode = NumberMode.SLIDER
    _attr_native_unit_of_measurement = UnitOfTime.HOURS

    @property
    def native_value(self) -> float:
        until = self.server.get("keep_awake_until")
        if not until:
            return 0
        left = (float(until) - time.time()) / 3600
        return round(min(max(left, 0), MAX_HOURS), 1)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.act(self.coordinator.client.keep_awake(self.server_key, value))
