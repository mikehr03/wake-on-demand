"""Binary sensors: awake, waking, quiet hours, disk problem; on battery and someone home for the instance."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WodConfigEntry
from .entity import WodHubEntity, WodServerEntity

SERVER = {
    "awake": (BinarySensorDeviceClass.RUNNING, None),
    "waking": (None, None),
    "in_quiet_hours": (None, EntityCategory.DIAGNOSTIC),
}
HUB = {"on_battery": BinarySensorDeviceClass.BATTERY, "someone_home": BinarySensorDeviceClass.PRESENCE}


async def async_setup_entry(hass: HomeAssistant, entry: WodConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        ServerBinary(coordinator, key, field, dc, cat)
        for key in coordinator.data["servers"] for field, (dc, cat) in SERVER.items()]
    entities += [HubBinary(coordinator, field, dc) for field, dc in HUB.items()
                 if coordinator.data.get(field) is not None]
    entities += [DiskProblem(coordinator, key) for key, srv in coordinator.data["servers"].items()
                 if srv.get("disks") is not None]
    add(entities)


class DiskProblem(WodServerEntity, BinarySensorEntity):
    """On when the last SMART check after a wake found a problem."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, key) -> None:
        super().__init__(coordinator, key, "disk_problem")

    @property
    def is_on(self) -> bool | None:
        disks = self.server.get("disks") or {}
        if not disks.get("checked"):
            return None
        return bool(disks.get("warnings")) or (bool(disks.get("error")) and not disks.get("disks"))

    @property
    def extra_state_attributes(self):
        disks = self.server.get("disks") or {}
        return {k: disks.get(k) for k in ("checked", "disks", "warnings", "error", "max_temperature")}


class ServerBinary(WodServerEntity, BinarySensorEntity):
    def __init__(self, coordinator, key, field, device_class, category) -> None:
        super().__init__(coordinator, key, field)
        self._field = field
        self._attr_device_class = device_class
        self._attr_entity_category = category

    @property
    def is_on(self) -> bool | None:
        value = self.server.get(self._field)
        return None if value is None else bool(value)

    @property
    def extra_state_attributes(self):
        if self._field != "awake":
            return None
        return {"services": {k: v.get("up") for k, v in (self.server.get("services") or {}).items()}}


class HubBinary(WodHubEntity, BinarySensorEntity):
    def __init__(self, coordinator, field, device_class) -> None:
        super().__init__(coordinator, field)
        self._field = field
        self._attr_device_class = device_class

    @property
    def is_on(self) -> bool | None:
        value = (self.coordinator.data or {}).get(self._field)
        return None if value is None else bool(value)
