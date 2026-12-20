"""Wake on Demand: wake, sleep and watch your servers from Home Assistant."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_DEVICE_ID, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import WodClient
from .const import CONF_TOKEN, CONF_URL, DOMAIN, SERVICE_KEEP_AWAKE, SERVICE_SLEEP, SERVICE_WAKE
from .coordinator import WodCoordinator
from .entity import hub_device

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.NUMBER, Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type WodConfigEntry = ConfigEntry[WodCoordinator]

TARGET = vol.Schema({vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string])}, extra=vol.ALLOW_EXTRA)
KEEP_AWAKE = TARGET.extend({vol.Required("hours"): vol.All(vol.Coerce(float), vol.Range(min=-1, max=8760))})


async def async_setup(hass: HomeAssistant, config) -> bool:
    async def resolve(call: ServiceCall) -> list[tuple[WodCoordinator, str]]:
        registry = dr.async_get(hass)
        found = []
        for device_id in call.data[ATTR_DEVICE_ID]:
            device = registry.async_get(device_id)
            ident = next((i for d, i in (device.identifiers if device else ()) if d == DOMAIN), None)
            entry = next((e for e in hass.config_entries.async_entries(DOMAIN)
                          if ident and ident.startswith(e.entry_id + "_")), None)
            if not entry or not hasattr(entry, "runtime_data"):
                raise ServiceValidationError(f"{device_id} is not a Wake on Demand server",
                                             translation_domain=DOMAIN, translation_key="not_a_server")
            found.append((entry.runtime_data, ident[len(entry.entry_id) + 1:]))
        return found

    async def wake(call: ServiceCall) -> None:
        for coordinator, key in await resolve(call):
            await coordinator.act(coordinator.client.wake(key))

    async def sleep(call: ServiceCall) -> None:
        for coordinator, key in await resolve(call):
            await coordinator.act(coordinator.client.sleep(key))

    async def keep_awake(call: ServiceCall) -> None:
        for coordinator, key in await resolve(call):
            await coordinator.act(coordinator.client.keep_awake(key, call.data["hours"]))

    hass.services.async_register(DOMAIN, SERVICE_WAKE, wake, schema=TARGET)
    hass.services.async_register(DOMAIN, SERVICE_SLEEP, sleep, schema=TARGET)
    hass.services.async_register(DOMAIN, SERVICE_KEEP_AWAKE, keep_awake, schema=KEEP_AWAKE)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: WodConfigEntry) -> bool:
    client = WodClient(async_get_clientsession(hass), entry.data[CONF_URL], entry.data.get(CONF_TOKEN))
    coordinator = WodCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    # The instance itself is a device too, so the servers can point to it with via_device.
    dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, **hub_device(coordinator))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: WodConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: WodConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
