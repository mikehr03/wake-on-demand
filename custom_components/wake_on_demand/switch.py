"""Switches per server: auto sleep, wake schedule, quiet hours."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WodConfigEntry
from .const import FLAGS
from .entity import WodServerEntity


async def async_setup_entry(hass: HomeAssistant, entry: WodConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    add(FlagSwitch(coordinator, key, flag) for key, s in coordinator.data["servers"].items()
        for flag in FLAGS if flag in (s.get("switches") or {}))


class FlagSwitch(WodServerEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, key, flag) -> None:
        super().__init__(coordinator, key, flag)
        self._flag = flag

    @property
    def is_on(self) -> bool | None:
        value = (self.server.get("switches") or {}).get(self._flag)
        return None if value is None else bool(value)

    async def _set(self, enabled: bool) -> None:
        await self.coordinator.act(self.coordinator.client.switch(self.server_key, self._flag, enabled))

    async def async_turn_on(self, **kwargs) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set(False)
