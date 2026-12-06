"""Test login handling through the Home Assistant entry points."""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from requests import Response
from requests.exceptions import ConnectionError, Timeout

import custom_components.uiprotectalarms as integration
from custom_components.uiprotectalarms.config_flow import UiprotectalarmsFlowHandler
from custom_components.uiprotectalarms.const import CONF_NOTIFICATION_SWITCHES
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
        assert "Periodic UniFi Protect alarm sync failed" in caplog.text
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
