"""Diagnostics download with token, addresses and MACs removed."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import WodConfigEntry
from .const import CONF_TOKEN, CONF_URL

REDACT = {CONF_TOKEN, CONF_URL, "ip", "mac"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: WodConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), REDACT),
        "options": dict(entry.options),
        "last_update_success": coordinator.last_update_success,
        "state": async_redact_data(coordinator.data or {}, REDACT),
    }
