"""Base entity: one device per server."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import WodCoordinator


def server_device(coordinator: WodCoordinator, key: str) -> DeviceInfo:
    entry = coordinator.config_entry
    server = coordinator.server(key)
    info = DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}_{key}")},
        name=server.get("name") or key,
        manufacturer="Wake on Demand",
        model="Server",
        configuration_url=coordinator.client.url,
        via_device=(DOMAIN, entry.entry_id),
    )
    if server.get("mac"):
        info["connections"] = {(CONNECTION_NETWORK_MAC, str(server["mac"]).lower())}
    return info


def hub_device(coordinator: WodCoordinator) -> DeviceInfo:
    entry = coordinator.config_entry
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Wake on Demand",
        model="Instance",
        sw_version=str((coordinator.data or {}).get("version") or ""),
        configuration_url=coordinator.client.url,
    )


class WodServerEntity(CoordinatorEntity[WodCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: WodCoordinator, key: str, name_key: str) -> None:
        super().__init__(coordinator)
        self.server_key = key
        self._attr_translation_key = name_key
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}_{name_key}"
        self._attr_device_info = server_device(coordinator, key)

    @property
    def server(self) -> dict[str, Any]:
        return self.coordinator.server(self.server_key)

    @property
    def available(self) -> bool:
        return super().available and bool(self.server)


class WodJobEntity(CoordinatorEntity[WodCoordinator]):
    """An entity of a job, shown on the device of the job's server."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WodCoordinator, job: str, name_key: str) -> None:
        super().__init__(coordinator)
        self.job_key = job
        info = (coordinator.data or {}).get("jobs", {}).get(job) or {}
        self._attr_translation_key = name_key
        self._attr_translation_placeholders = {"job": info.get("name") or job}
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_job_{job}_{name_key}"
        self._attr_device_info = server_device(coordinator, info.get("server") or "")

    @property
    def job(self) -> dict[str, Any]:
        return ((self.coordinator.data or {}).get("jobs") or {}).get(self.job_key) or {}

    @property
    def available(self) -> bool:
        return super().available and bool(self.job)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"job": self.job_key}   # lets the Lovelace card pair run/cancel buttons with the job


class WodHubEntity(CoordinatorEntity[WodCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: WodCoordinator, name_key: str) -> None:
        super().__init__(coordinator)
        self._attr_translation_key = name_key
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{name_key}"
        self._attr_device_info = hub_device(coordinator)
