"""Exercise the custom integration through a running Home Assistant test instance."""

from copy import deepcopy
from pathlib import Path
from unittest.mock import call, patch

import pytest
from homeassistant import bootstrap, config_entries, loader
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_HOST,
    CONF_PASSWORD,
    CONF_USERNAME,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, translation
from requests.exceptions import ConnectionError as ProtectConnectionError

from custom_components.uiprotectalarms.const import (
    CONF_NOTIFICATION_SWITCHES,
    CONF_RULE_PREFIX,
    DOMAIN,
    SERVICE_REFRESH_ALARMS,
)
from custom_components.uiprotectalarms.pyuiprotectalarms import PyUIProtectAlarms
from custom_components.uiprotectalarms.pyuiprotectalarms.constants import UIProtectApi

ENTRY_DATA = {
    CONF_HOST: "protect.example",
    CONF_USERNAME: "test-user",
    CONF_PASSWORD: "test-password",
}
ALARM_ID = "driveway"
ALARM_UNIQUE_ID = f"{ALARM_ID}-Enabled"
PUSH_UNIQUE_ID = f"{ALARM_ID}-push"
EMAIL_UNIQUE_ID = f"{ALARM_ID}-email"


@pytest.fixture
async def hass(tmp_path):
    """Boot a real Home Assistant Core with an isolated config directory."""
    source = Path(__file__).resolve().parents[3] / "custom_components"
    (tmp_path / "custom_components").symlink_to(source, target_is_directory=True)
    instance = HomeAssistant(str(tmp_path))
    instance.config.skip_pip = True
    loader.async_setup(instance)
    instance.config_entries = config_entries.ConfigEntries(instance, {})
    try:
        await bootstrap.async_load_base_functionality(instance)
        await instance.async_start()
        yield instance
    finally:
        try:
            for entry in instance.config_entries.async_entries(DOMAIN):
                if entry.state is config_entries.ConfigEntryState.LOADED:
                    assert await instance.config_entries.async_unload(entry.entry_id)
        finally:
            await instance.async_stop(force=True)


@pytest.fixture
async def entity_registry(hass):
    """Return the registry loaded by Home Assistant."""
    return er.async_get(hass)


@pytest.fixture
def alarm():
    """Represent the current state of a Local Automation in Protect."""
    return {
        "id": ALARM_ID,
        "name": "Driveway",
        "enable": False,
        "conditions": [{"type": "motion"}],
        "actions": [
            {
                "type": "SEND_NOTIFICATION",
                "metadata": {"receivers": [
                    {"user": "first", "channels": ["custom"]},
                    {"user": "second", "channels": ["email"]},
                ]},
            },
        ],
    }


@pytest.fixture
def protect_api(alarm):
    """Replace Protect I/O while exercising the real manager and integration."""
    def respond(api, path=None, json_object=None):
        if api == UIProtectApi.LOGIN:
            if json_object["password"] == "wrong-password":
                return None, 401
            return {}, 200
        if api in (UIProtectApi.GET_GLOBAL_AUTOMATIONS, UIProtectApi.GET_NOTIFICATIONS):
            return None, 404
        if api == UIProtectApi.GET_USERS:
            return [{"id": "first"}, {"id": "second"}], 200
        if api == UIProtectApi.GET_AUTOMATIONS:
            assert path in (None, ALARM_ID)
            return deepcopy(alarm if path else [alarm]), 200
        if api == UIProtectApi.UPDATE_AUTOMATION:
            assert path == ALARM_ID
            alarm.update(deepcopy(json_object))
            return deepcopy(alarm), 200
        pytest.fail(f"Unexpected Protect API call: {api}")

    with patch.object(PyUIProtectAlarms, "call_uiprotect_api", side_effect=respond) as api:
        yield api


async def start_user_flow(hass):
    """Start the integration's user config flow."""
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


@pytest.fixture
async def loaded_entry(hass, protect_api):
    """Create and load a real entry through the config flow."""
    form = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(form["flow_id"], ENTRY_DATA)
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    return entry


def entity_id(registry, unique_id):
    """Look up a registered integration switch by its stable unique ID."""
    result = registry.async_get_entity_id(SWITCH_DOMAIN, DOMAIN, unique_id)
    assert result is not None
    return result


async def switch(hass, service, target):
    """Call a switch action and wait for state writes from the executor."""
    await hass.services.async_call(
        SWITCH_DOMAIN, service, {ATTR_ENTITY_ID: target}, blocking=True
    )
    await hass.async_block_till_done()


async def test_user_flow_creates_and_sets_up_entry(hass, protect_api):
    """Accept valid credentials and load the new config entry."""
    form = await start_user_flow(hass)
    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == "user"
    assert form["data_schema"](ENTRY_DATA) == ENTRY_DATA

    result = await hass.config_entries.flow.async_configure(form["flow_id"], ENTRY_DATA)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == ENTRY_DATA[CONF_HOST]
    assert result["result"].data == ENTRY_DATA
    assert result["result"].state is config_entries.ConfigEntryState.LOADED
    assert protect_api.call_args_list[0] == call(
        UIProtectApi.LOGIN,
        json_object={"username": "test-user", "password": "test-password", "rememberMe": True},
    )


@pytest.mark.parametrize(
    ("login_failure", "expected_error", "message"),
    [
        (None, "invalid_auth", "Authentication failed."),
        (ProtectConnectionError("console offline"), "cannot_connect",
         "Failed to connect to the UniFi Protect console."),
    ],
)
async def test_user_flow_rejects_failed_login(hass, protect_api, login_failure, expected_error, message):
    """Return the translated error on the user form without creating an entry."""
    if login_failure:
        protect_api.side_effect = login_failure

    form = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {**ENTRY_DATA, CONF_PASSWORD: "wrong-password"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": expected_error}
    assert hass.config_entries.async_entries(DOMAIN) == []
    strings = await translation.async_get_translations(hass, "en", "config", {DOMAIN})
    assert strings[f"component.{DOMAIN}.config.error.{expected_error}"] == message


async def test_user_flow_aborts_when_configured(hass, loaded_entry, protect_api):
    """Reject a second instance before attempting to contact Protect."""
    protect_api.reset_mock()
    result = await start_user_flow(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"
    assert hass.config_entries.async_entries(DOMAIN) == [loaded_entry]
    protect_api.assert_not_called()


async def test_options_flow_reloads_and_removes_notification_switches(hass, entity_registry, loaded_entry):
    """Persist options and apply them to the loaded entry and registry."""
    alarm_entity = entity_id(entity_registry, ALARM_UNIQUE_ID)
    notification_entities = [
        entity_id(entity_registry, unique_id)
        for unique_id in (PUSH_UNIQUE_ID, EMAIL_UNIQUE_ID)
    ]
    flow = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    assert flow["type"] is FlowResultType.FORM
    assert flow["step_id"] == "init"
    assert flow["data_schema"]({}) == {CONF_RULE_PREFIX: "", CONF_NOTIFICATION_SWITCHES: True}

    options = {CONF_RULE_PREFIX: "Drive", CONF_NOTIFICATION_SWITCHES: False}
    result = await hass.config_entries.options.async_configure(flow["flow_id"], options)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded_entry.options == options
    assert loaded_entry.state is config_entries.ConfigEntryState.LOADED
    assert hass.states.get(alarm_entity).state == STATE_OFF
    for target in notification_entities:
        assert entity_registry.async_get(target) is None
        assert hass.states.get(target) is None


async def test_entry_unload_and_reload(hass, entity_registry, loaded_entry, alarm):
    """Remove live services and restore switches with fresh state on reload."""
    targets = {
        unique_id: entity_id(entity_registry, unique_id)
        for unique_id in (ALARM_UNIQUE_ID, PUSH_UNIQUE_ID, EMAIL_UNIQUE_ID)
    }
    assert hass.services.has_service(DOMAIN, SERVICE_REFRESH_ALARMS)
    assert hass.states.get(targets[ALARM_UNIQUE_ID]).state == STATE_OFF
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_entry.state is config_entries.ConfigEntryState.NOT_LOADED
    assert not hass.services.has_service(DOMAIN, SERVICE_REFRESH_ALARMS)
    for target in targets.values():
        assert entity_registry.async_get(target).config_entry_id == loaded_entry.entry_id
        state = hass.states.get(target)
        assert state is None or state.state == STATE_UNAVAILABLE

    alarm["enable"] = True
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_entry.state is config_entries.ConfigEntryState.LOADED
    assert hass.services.has_service(DOMAIN, SERVICE_REFRESH_ALARMS)
    assert {key: entity_id(entity_registry, key) for key in targets} == targets
    assert hass.states.get(targets[ALARM_UNIQUE_ID]).state == STATE_ON
    assert hass.states.get(targets[PUSH_UNIQUE_ID]).state == STATE_OFF
    assert hass.states.get(targets[EMAIL_UNIQUE_ID]).state == STATE_ON


async def test_alarm_switch_actions(hass, entity_registry, loaded_entry, alarm, protect_api):
    """Send both alarm switch actions through Home Assistant's switch service."""
    target = entity_id(entity_registry, ALARM_UNIQUE_ID)
    for service, enabled, name, state in (
        (SERVICE_TURN_ON, True, "Driveway", STATE_ON),
        (SERVICE_TURN_OFF, False, "Driveway (Disabled)", STATE_OFF),
    ):
        expected = {**deepcopy(alarm), "enable": enabled, "name": name}
        protect_api.reset_mock()
        await switch(hass, service, target)

        assert protect_api.call_args_list == [
            call(UIProtectApi.GET_AUTOMATIONS, ALARM_ID),
            call(UIProtectApi.UPDATE_AUTOMATION, ALARM_ID, expected),
        ]
        assert hass.states.get(target).state == state


@pytest.mark.parametrize(
    ("unique_id", "service", "channels", "changed_state", "other_id", "other_state"),
    [
        (PUSH_UNIQUE_ID, SERVICE_TURN_ON, [["custom", "push"], ["email", "push"]],
         STATE_ON, EMAIL_UNIQUE_ID, STATE_ON),
        (EMAIL_UNIQUE_ID, SERVICE_TURN_OFF, [["custom"], []],
         STATE_OFF, PUSH_UNIQUE_ID, STATE_OFF),
    ],
)
async def test_notification_switch_actions(
    hass, entity_registry, loaded_entry, alarm, protect_api,
    unique_id, service, channels, changed_state, other_id, other_state,
):
    """Update just the selected channel and publish its state in Home Assistant."""
    target = entity_id(entity_registry, unique_id)
    other = entity_id(entity_registry, other_id)
    assert hass.states.get(target).state != changed_state
    assert hass.states.get(other).state == other_state
    expected = deepcopy(alarm)
    receivers = expected["actions"][0]["metadata"]["receivers"]
    for receiver, expected_channels in zip(receivers, channels, strict=True):
        receiver["channels"] = expected_channels

    protect_api.reset_mock()
    await switch(hass, service, target)

    assert protect_api.call_args_list == [
        call(UIProtectApi.GET_AUTOMATIONS, ALARM_ID),
        call(UIProtectApi.UPDATE_AUTOMATION, ALARM_ID, expected),
    ]
    assert hass.states.get(target).state == changed_state
    assert hass.states.get(other).state == other_state


async def test_notification_switch_surfaces_write_failure(
    hass, entity_registry, loaded_entry, alarm, protect_api,
):
    """Expose Protect errors to service callers and retain the old state."""
    target = entity_id(entity_registry, PUSH_UNIQUE_ID)
    protect_api.reset_mock()
    protect_api.side_effect = [(deepcopy(alarm), 200), (None, 500)]

    with pytest.raises(HomeAssistantError, match="could not switch .*status 500"):
        await switch(hass, SERVICE_TURN_ON, target)
    await hass.async_block_till_done()

    assert hass.states.get(target).state == STATE_OFF
    assert [request.args[0] for request in protect_api.call_args_list] == [
        UIProtectApi.GET_AUTOMATIONS, UIProtectApi.UPDATE_AUTOMATION
    ]
