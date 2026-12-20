"""Polls /v1/state for all servers of one Wake on Demand instance."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import WodAuthError, WodClient, WodError
from .const import CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN

LOGGER = logging.getLogger(__package__)


class WodCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: WodClient) -> None:
        seconds = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(hass, LOGGER, config_entry=entry, name=DOMAIN,
                         update_interval=timedelta(seconds=seconds))
        self.client = client

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.client.state()
        except WodAuthError as err:
            raise ConfigEntryAuthFailed("The token was refused") from err
        except WodError as err:
            raise UpdateFailed(str(err)) from err

    def server(self, key: str) -> dict[str, Any]:
        return (self.data or {}).get("servers", {}).get(key) or {}

    async def act(self, coro) -> None:
        """Run an action, map auth errors, then refresh soon so the UI follows."""
        from homeassistant.exceptions import HomeAssistantError

        try:
            await coro
        except WodAuthError as err:
            raise HomeAssistantError("The token needs the scope 'control' for this action") from err
        except WodError as err:
            raise HomeAssistantError(str(err)) from err
        await self.async_request_refresh()
