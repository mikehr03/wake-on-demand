import copy

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wake_on_demand.const import DOMAIN
from custom_components.wake_on_demand.diagnostics import async_get_config_entry_diagnostics

from conftest import TOKEN, URL


def mock_state(aioclient_mock, state, status=200):
    aioclient_mock.get(f"{URL}/v1/state", json=state, status=status)


async def setup(hass, aioclient_mock, state):
    mock_state(aioclient_mock, state)
    entry = MockConfigEntry(domain=DOMAIN, title="Wake on Demand", unique_id=URL,
                            data={"url": URL, "token": TOKEN})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


# -- config flow --------------------------------------------------------------------- #
async def test_flow_creates_entry(hass, aioclient_mock, state):
    mock_state(aioclient_mock, state)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["description_placeholders"]["install_url"].endswith("docs/installation.md")
    result = await hass.config_entries.flow.async_configure(result["flow_id"],
                                                            {"url": "wod.local:8080/", "token": TOKEN})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"url": URL, "token": TOKEN}
    assert aioclient_mock.mock_calls[0][3] == {"X-Wake-Token": TOKEN}

    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    again = await hass.config_entries.flow.async_configure(again["flow_id"], {"url": URL, "token": TOKEN})
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_configured"


async def test_flow_errors(hass, aioclient_mock):
    aioclient_mock.get(f"{URL}/v1/state", status=401, json={"status": "unauthorized"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"url": URL, "token": "bad"})
    assert result["errors"] == {"base": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{URL}/v1/state", text="<html>not the app</html>")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"url": URL, "token": ""})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_options_flow(hass, aioclient_mock, state):
    entry = await setup(hass, aioclient_mock, state)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"scan_interval": 30})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval.total_seconds() == 30


# -- card ---------------------------------------------------------------------------- #
async def test_card_is_loaded_by_itself(hass, aioclient_mock, state):
    import hashlib
    from unittest.mock import AsyncMock, patch

    from custom_components.wake_on_demand import CARD_FILE, CARD_URL

    with (patch("homeassistant.components.frontend.add_extra_js_url") as add,
          patch("homeassistant.components.http.HomeAssistantHTTP.async_register_static_paths",
                new_callable=AsyncMock) as serve):
        await setup(hass, aioclient_mock, state)
    paths = [p for call in serve.await_args_list for p in call.args[0]]
    assert str(CARD_FILE) in [p.path for p in paths if p.url_path == CARD_URL]
    version = hashlib.sha256(CARD_FILE.read_bytes()).hexdigest()[:10]
    assert add.call_args.args[1] == f"{CARD_URL}?v={version}"     # a changed file gets a new address


# -- entities ------------------------------------------------------------------------ #
async def test_entities_follow_the_state(hass, aioclient_mock, state):
    entry = await setup(hass, aioclient_mock, state)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("binary_sensor.big_awake").state == STATE_ON
    assert hass.states.get("binary_sensor.big_awake").attributes["services"] == {"jf": True}
    assert hass.states.get("binary_sensor.nas_awake").state == STATE_OFF
    assert hass.states.get("sensor.big_status").state == "awake"
    assert hass.states.get("sensor.nas_status").state == "asleep"
    assert hass.states.get("sensor.big_power").state == "32.5"
    assert hass.states.get("sensor.big_cost_today").attributes["unit_of_measurement"] == "EUR"
    assert hass.states.get("sensor.big_kept_awake_by").state == "Jellyfin: 1 stream"
    assert hass.states.get("sensor.big_last_wake").state.startswith("2025-12-20T16:00:00")
    assert hass.states.get("sensor.nas_power") is None            # no power sensor for the NAS
    assert hass.states.get("button.big_sleep") is not None
    assert hass.states.get("button.nas_sleep") is None            # no sleep method
    assert hass.states.get("switch.big_auto_sleep").state == STATE_ON
    assert hass.states.get("number.big_keep_awake").state == "0"
    assert hass.states.get("binary_sensor.wake_on_demand_on_battery") is None   # no UPS configured

    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, f"{entry.entry_id}_big")})
    assert device.name == "big" and device.via_device_id is not None


async def test_actions_call_the_api(hass, aioclient_mock, state):
    await setup(hass, aioclient_mock, state)
    for path in ("wake", "sleep", "keep-awake", "switch"):
        aioclient_mock.post(f"{URL}/v1/server/big/{path}", json={"status": "ok"})
    await hass.services.async_call("button", "press", {"entity_id": "button.big_wake"}, blocking=True)
    await hass.services.async_call("button", "press", {"entity_id": "button.big_sleep"}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.big_auto_sleep"}, blocking=True)
    await hass.services.async_call("number", "set_value", {"entity_id": "number.big_keep_awake", "value": 2},
                                   blocking=True)
    posts = [(str(c[1]), c[2]) for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert posts == [
        (f"{URL}/v1/server/big/wake", None),
        (f"{URL}/v1/server/big/sleep", None),
        (f"{URL}/v1/server/big/switch", {"flag": "auto_sleep", "enabled": False}),
        (f"{URL}/v1/server/big/keep-awake", {"hours": 2.0}),
    ]


async def test_services_by_device(hass, aioclient_mock, state):
    entry = await setup(hass, aioclient_mock, state)
    aioclient_mock.post(f"{URL}/v1/server/nas/keep-awake", json={"status": "ok"})
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, f"{entry.entry_id}_nas")})
    await hass.services.async_call(DOMAIN, "keep_awake", {"device_id": device.id, "hours": -1}, blocking=True)
    assert aioclient_mock.mock_calls[-2][2] == {"hours": -1.0}     # last call is the refresh


async def test_action_error_is_shown(hass, aioclient_mock, state):
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    await setup(hass, aioclient_mock, state)
    aioclient_mock.post(f"{URL}/v1/server/big/sleep", status=502, json={"status": "error", "error": "ssh failed"})
    with pytest.raises(HomeAssistantError, match="ssh failed"):
        await hass.services.async_call("button", "press", {"entity_id": "button.big_sleep"}, blocking=True)


async def test_refused_token_starts_reauth(hass, aioclient_mock, state):
    aioclient_mock.get(f"{URL}/v1/state", status=401, json={"status": "unauthorized"})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=URL, data={"url": URL, "token": "old"})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert flows and flows[0]["context"]["source"] == "reauth"

    aioclient_mock.clear_requests()
    mock_state(aioclient_mock, state)
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {"token": TOKEN})
    assert result["reason"] == "reauth_successful" and entry.data["token"] == TOKEN


async def test_keep_awake_until_stopped_and_diagnostics(hass, aioclient_mock, state):
    import time

    st = copy.deepcopy(state)
    st["servers"]["big"]["keep_awake_until"] = time.time() + 10 * 365 * 24 * 3600
    entry = await setup(hass, aioclient_mock, st)
    sensor = hass.states.get("sensor.big_kept_awake_until")
    assert sensor.state == "unknown" and sensor.attributes["until_stopped"] is True
    assert hass.states.get("number.big_keep_awake").state == "24"

    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry"]["token"] == "**REDACTED**" and diag["entry"]["url"] == "**REDACTED**"
    assert diag["state"]["servers"]["big"]["mac"] == "**REDACTED**"


async def test_job_entities(hass, aioclient_mock, state):
    st = copy.deepcopy(state)
    await setup(hass, aioclient_mock, st)
    sensor = hass.states.get("sensor.big_night_import")
    assert sensor.state == "ok" and sensor.attributes["plan"] == ["wake", "wait 60 s", "sleep"]
    assert hass.states.get("sensor.big_last_wake_used").state == "false"
    assert hass.states.get("sensor.big_energy_of_the_last_wake").state == "58.4"
    aioclient_mock.post(f"{URL}/v1/job/import/run", json={"status": "running"}, status=202)
    await hass.services.async_call("button", "press", {"entity_id": "button.big_night_import_run_now"},
                                   blocking=True)
    assert any(str(c[1]).endswith("/v1/job/import/run") for c in aioclient_mock.mock_calls)
    assert hass.states.get("button.big_night_import_cancel") is not None


async def test_disk_problem(hass, aioclient_mock, state):
    st = copy.deepcopy(state)
    await setup(hass, aioclient_mock, st)
    problem = hass.states.get("binary_sensor.big_disk_problem")
    assert problem.state == "on"
    assert problem.attributes["warnings"] == ["/dev/sda: pending sectors 0 → 8"]
    assert problem.attributes["max_temperature"] == 41
