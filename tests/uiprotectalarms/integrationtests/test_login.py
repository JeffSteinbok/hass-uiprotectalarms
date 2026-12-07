"""Test login handling through the Home Assistant entry points."""
import asyncio
from types import MappingProxyType
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, HomeAssistantError
from requests import Response
from requests.exceptions import ConnectionError, Timeout

import custom_components.uiprotectalarms as integration
from custom_components.uiprotectalarms.config_flow import UiprotectalarmsFlowHandler
from custom_components.uiprotectalarms.const import CONF_NOTIFICATION_SWITCHES, DOMAIN
from custom_components.uiprotectalarms.pyuiprotectalarms import Helpers, PyUIProtectAlarms

LOGIN_DATA = {"host": "192.0.2.1", "username": "test-user", "password": "test-password"}


@pytest.fixture
def hass():
    """Run executor jobs inline and mock Home Assistant registration."""
    async def run_job(func, *args):
        return func(*args)

    instance = MagicMock()
    instance.async_add_executor_job = AsyncMock(side_effect=run_job)
    instance.config_entries.async_forward_entry_setups = AsyncMock()
    instance.config_entries.async_entries.return_value = []
    return instance


def login_response(status):
    """Return a mocked console's HTTP response."""
    response = Response()
    response.status_code = status
    response._content = b"{}"  # pylint: disable=protected-access
    return response


@pytest.mark.parametrize(
    ("status", "failure", "expected_error"),
    [
        (200, None, None),
        (401, None, "invalid_auth"),
        (403, None, "invalid_auth"),
        (503, None, "cannot_connect"),
        (None, ConnectionError("offline"), "cannot_connect"),
    ],
)
def test_config_flow_login(hass, status, failure, expected_error):
    """Successful login creates an entry and failures show the appropriate form error."""
    flow = UiprotectalarmsFlowHandler()
    flow.hass = hass
    flow.context = {}

    with patch("requests.post", return_value=login_response(status), side_effect=failure):
        result = asyncio.run(flow.async_step_user(LOGIN_DATA))

    if expected_error is None:
        assert result["type"] == FlowResultType.CREATE_ENTRY
        assert result["data"] == LOGIN_DATA
    else:
        assert result["type"] == FlowResultType.FORM
        assert result["step_id"] == "user"
        assert result["errors"] == {"base": expected_error}


def test_setup_retries_unreachable_console(hass):
    """Home Assistant can retry a setup when the login request times out."""
    entry = MagicMock(spec=ConfigEntry)
    entry.data = LOGIN_DATA
    entry.options = {}

    with patch("requests.post", side_effect=Timeout("offline")):
        with pytest.raises(ConfigEntryNotReady, match="UniFi Protect not reachable"):
            asyncio.run(integration.async_setup_entry(hass, entry))

    hass.config_entries.async_forward_entry_setups.assert_not_awaited()


@pytest.mark.parametrize("status", [401, 403])
def test_setup_requires_reauthentication_for_rejected_login(hass, status):
    """Home Assistant starts reauthentication when setup cannot log in."""
    entry = MagicMock(spec=ConfigEntry)
    entry.data = LOGIN_DATA
    entry.options = {}

    with patch("requests.post", return_value=login_response(status)):
        with pytest.raises(ConfigEntryAuthFailed, match="rejected"):
            asyncio.run(integration.async_setup_entry(hass, entry))

    hass.config_entries.async_forward_entry_setups.assert_not_awaited()


@pytest.mark.parametrize("source", ["reauth", "reconfigure"])
def test_update_credentials(hass, source):
    """Both flows validate credentials and update and reload the original entry."""
    entry = ConfigEntry(
        data=LOGIN_DATA | {"legacy": "preserved"},
        discovery_keys=MappingProxyType({}),
        domain=DOMAIN,
        entry_id="test-entry",
        minor_version=1,
        options={},
        pref_disable_new_entities=False,
        pref_disable_polling=False,
        source="user",
        subentries_data=None,
        title="Protect",
        unique_id=None,
        version=1,
    )
    hass.config_entries.async_get_known_entry.return_value = entry
    flow = UiprotectalarmsFlowHandler()
    flow.hass = hass
    flow.context = {"source": source, "entry_id": entry.entry_id}

    user_input = {"password": "new-password"}
    if source == "reauth":
        form = asyncio.run(flow.async_step_reauth(entry.data))
        submit = flow.async_step_reauth_confirm
    else:
        form = asyncio.run(flow.async_step_reconfigure())
        user_input.update(host="192.0.2.2", username="new-user")
        submit = flow.async_step_reconfigure

    assert form["type"] == FlowResultType.FORM
    assert set(form["data_schema"].schema) == set(user_input)
    schema = {str(field): field for field in form["data_schema"].schema}
    assert not schema["password"].description
    if source == "reconfigure":
        assert schema["host"].description["suggested_value"] == LOGIN_DATA["host"]
        assert schema["username"].description["suggested_value"] == LOGIN_DATA["username"]

    with patch("requests.post", return_value=login_response(403)):
        result = asyncio.run(submit(user_input))
    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    with patch("requests.post", side_effect=Timeout("offline")):
        result = asyncio.run(submit(user_input))
    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    hass.config_entries.async_update_entry.assert_not_called()
    hass.config_entries.async_schedule_reload.assert_not_called()

    updated_data = entry.data | user_input
    with patch("requests.post", return_value=login_response(200)) as login:
        result = asyncio.run(submit(user_input))
    assert login.call_args.args[0].startswith(f"https://{updated_data['host']}/")
    assert login.call_args.kwargs["json"]["username"] == updated_data["username"]
    assert login.call_args.kwargs["json"]["password"] == updated_data["password"]
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == f"{source}_successful"
    assert hass.config_entries.async_update_entry.call_args.kwargs["entry"] is entry
    assert hass.config_entries.async_update_entry.call_args.kwargs["data"] == updated_data
    hass.config_entries.async_schedule_reload.assert_called_once_with(entry.entry_id)


def test_periodic_sync_requests_reauth_and_stops_retrying(hass):
    """One rejected renewal starts reauth and suppresses subsequent logins."""
    entry = MagicMock(spec=ConfigEntry)
    entry.data = LOGIN_DATA
    entry.options = {CONF_NOTIFICATION_SWITCHES: False}
    entry.entry_id = "test-entry"
    with (
        patch("requests.post", return_value=login_response(200)),
        patch.object(PyUIProtectAlarms, "is_authenticated", return_value=True),
        patch.object(Helpers, "call_json_api", return_value=([], 200)),
        patch.object(integration.er, "async_get"),
        patch.object(integration.er, "async_entries_for_config_entry", return_value=[]),
        patch.object(integration, "async_track_time_interval") as track_interval,
    ):
        assert asyncio.run(integration.async_setup_entry(hass, entry))

    sync = track_interval.call_args.args[1]
    with patch("requests.post", return_value=login_response(401)) as login:
        asyncio.run(sync(None))
        asyncio.run(sync(None))

    login.assert_called_once()
    entry.async_start_reauth.assert_called_once_with(hass)


def test_sync_and_refresh_handle_unreachable_console_on_renewal(hass, caplog):
    """A failed login renewal reaches the existing sync and refresh error handlers."""
    entry = MagicMock(spec=ConfigEntry)
    entry.data = LOGIN_DATA
    entry.options = {CONF_NOTIFICATION_SWITCHES: False}
    entry.entry_id = "test-entry"

    with (
        patch("requests.post", return_value=login_response(200)),
        patch.object(PyUIProtectAlarms, "is_authenticated", return_value=True),
        patch.object(Helpers, "call_json_api", return_value=([], 200)),
        patch.object(integration.er, "async_get"),
        patch.object(integration.er, "async_entries_for_config_entry", return_value=[]),
        patch.object(integration, "async_track_time_interval") as track_interval,
    ):
        assert asyncio.run(integration.async_setup_entry(hass, entry))

    refresh = hass.services.async_register.call_args.args[2]
    sync = track_interval.call_args.args[1]
    with patch("requests.post", side_effect=ConnectionError("offline")) as login:
        asyncio.run(sync(None))
        assert "UniFi Protect alarm sync failed" in caplog.text
        with pytest.raises(HomeAssistantError, match="UniFi Protect refresh failed"):
            asyncio.run(refresh(MagicMock()))
    assert login.call_count == 2


@pytest.mark.parametrize(
    "optional_responses",
    [[(None, 401)], [([{"id": "user"}], 200), (None, 403)]],
    ids=["users", "notifications"],
)
def test_setup_retries_failed_login_renewal_during_notification_load(hass, optional_responses):
    """A login failure while loading users or notifications triggers a setup retry."""
    entry = MagicMock(spec=ConfigEntry)
    entry.data = LOGIN_DATA
    entry.options = {CONF_NOTIFICATION_SWITCHES: True}

    with (
        patch("requests.post", side_effect=[login_response(200), Timeout("offline")]) as login,
        patch.object(PyUIProtectAlarms, "is_authenticated", return_value=True),
        patch.object(Helpers, "call_json_api", side_effect=[([], 200), ([], 200), *optional_responses]),
    ):
        with pytest.raises(ConfigEntryNotReady, match="UniFi Protect not reachable"):
            asyncio.run(integration.async_setup_entry(hass, entry))

    assert login.call_count == 2
    hass.config_entries.async_forward_entry_setups.assert_not_awaited()
