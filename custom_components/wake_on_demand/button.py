"""Buttons: wake and sleep a server."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WodConfigEntry
from .entity import WodJobEntity, WodServerEntity


async def async_setup_entry(hass: HomeAssistant, entry: WodConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities = [WakeButton(coordinator, key, "wake") for key in coordinator.data["servers"]]
    entities += [SleepButton(coordinator, key, "sleep") for key, s in coordinator.data["servers"].items()
                 if s.get("can_sleep")]
    for job in coordinator.data.get("jobs") or {}:
        entities += [RunJobButton(coordinator, job, "job_run"), CancelJobButton(coordinator, job, "job_cancel")]
    add(entities)


class WakeButton(WodServerEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.coordinator.act(self.coordinator.client.wake(self.server_key))


class SleepButton(WodServerEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.coordinator.act(self.coordinator.client.sleep(self.server_key))


class RunJobButton(WodJobEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.coordinator.act(self.coordinator.client.run_job(self.job_key))


class CancelJobButton(WodJobEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.coordinator.act(self.coordinator.client.cancel_job(self.job_key))
