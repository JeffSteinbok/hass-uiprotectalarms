"""Global Automations discovery and Home Assistant switch behavior."""
from unittest.mock import call, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.uiprotectalarms.pyuiprotectalarms import PyUIProtectAlarms
from custom_components.uiprotectalarms.pyuiprotectalarms.exceptions import NvrError
from custom_components.uiprotectalarms.switch import get_entries

GLOBAL_PATH = "/api/v2/alarms/protect"
LEGACY_PATH = "/proxy/protect/api/automations"
RULE_ID = "019e9fb7-4d7e-7b00-ba9f-16afc2d6edd5"
GLOBAL_RULE = {
    "id": RULE_ID,
    "title": "Driveway",
    "is_paused": False,
    "triggers_data": [[{"id": "protect:motion", "data": {}}]],
    "actions_data": [[{"id": "protect:notify", "data": {}}]],
    "scope": {"mode": "all"},
    "suppression": {"type": "cooldown", "duration": 60},
    "restriction": {"type": "when_armed", "profile_ids": ["profile-id"]},
    "stats": {"executions_24h": 10},
}


@pytest.fixture
def console():
    """Mock transport while exercising the real endpoint mapping and switch."""
    manager = PyUIProtectAlarms("console.example", "test-user", "test-password")
    with (
        patch.object(manager, "is_authenticated", return_value=True),
        patch("custom_components.uiprotectalarms.pyuiprotectalarms.Helpers.call_json_api") as api,
    ):
        yield manager, api


@pytest.mark.parametrize("enabled", [False, True])
def test_global_switch_updates_fresh_rule(console, enabled):
    """Use the Global rule ID and preserve the current rule configuration."""
    manager, api = console
    initial = {**GLOBAL_RULE, "is_paused": enabled}
    fresh = {**initial, "title": "Renamed in Protect", "scope": {"mode": "selected"}}
    api.side_effect = [([initial], 200), ([fresh], 200), ({"is_paused": not enabled}, 200)]

    manager.load_automations()
    entity, = get_entries(manager.automations)
    assert entity.unique_id == f"{RULE_ID}-Enabled"
    assert entity.is_on is not enabled
    if enabled:
        entity.turn_on()
    else:
        entity.turn_off()

    assert entity.is_on is enabled
    assert entity.pyuiprotectalarms_automation.name == fresh["title"]
    headers = api.call_args.args[-1]
    assert api.call_args_list == [
        call(manager.base_url, GLOBAL_PATH, "get", {}, headers),
        call(manager.base_url, GLOBAL_PATH, "get", {}, headers),
        call(manager.base_url, f"{GLOBAL_PATH}/{RULE_ID}", "patch", {
            "title": fresh["title"],
            "is_paused": not enabled,
            "triggers_data": fresh["triggers_data"],
            "actions_data": fresh["actions_data"],
            "scope": fresh["scope"],
            "suppression": fresh["suppression"],
            "restriction": fresh["restriction"],
        }, headers),
    ]


@pytest.mark.parametrize(
    "replies",
    [
        [([], 200)],
        [([GLOBAL_RULE], 200), (None, 400)],
        [([GLOBAL_RULE], 200), (None, 204), ([GLOBAL_RULE], 200)],
    ],
)
def test_failed_global_toggle_keeps_state(console, replies):
    """Surface a missing rule, rejected write or unconfirmed change to HA."""
    manager, api = console
    api.side_effect = [([GLOBAL_RULE], 200), *replies]
    manager.load_automations()
    entity, = get_entries(manager.automations)

    with pytest.raises(HomeAssistantError):
        entity.turn_off()

    assert entity.is_on is True
    assert all(request.args[1].startswith(GLOBAL_PATH) for request in api.call_args_list)


def test_global_resume_confirms_no_content_with_readback(console):
    """An omitted pause flag in the refreshed rule represents an active rule."""
    manager, api = console
    paused = {**GLOBAL_RULE, "is_paused": True}
    resumed = {key: value for key, value in GLOBAL_RULE.items() if key != "is_paused"}
    api.side_effect = [([paused], 200), ([paused], 200), (None, 204), ([resumed], 200)]

    manager.load_automations()
    entity, = get_entries(manager.automations)
    entity.turn_on()

    assert entity.is_on is True
    assert api.call_args.args[1:3] == (GLOBAL_PATH, "get")


@pytest.mark.parametrize("global_response", [(None, 404), ([], 200)])
def test_local_fallback(console, global_response):
    """Older consoles and Local mode still discover and update legacy rules."""
    manager, api = console
    rule = {"id": "legacy", "name": "Driveway", "enable": True, "cooldown": 60}
    api.side_effect = [global_response, ([rule], 200), (None, 404), ([rule], 200), (None, 200)]

    manager.load_automations()
    entity, = get_entries(manager.automations)
    entity.turn_off()

    assert entity.is_on is False
    assert api.call_args.args[1:4] == (
        f"{LEGACY_PATH}/legacy", "patch",
        {**rule, "enable": False, "name": "Driveway (Disabled)"},
    )


def test_global_read_outage_preserves_switches(console):
    """Avoid replacing known Global rules with legacy data during an outage."""
    manager, api = console
    api.side_effect = [([GLOBAL_RULE], 200), (None, 503)]
    manager.load_automations()
    original = manager.automations[RULE_ID]

    with pytest.raises(NvrError, match="status 503"):
        manager.load_automations()

    assert manager.automations == {RULE_ID: original}
