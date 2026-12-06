"""Regression tests for notification switches backed by Local Automations."""

import asyncio
from copy import deepcopy
from unittest.mock import call, Mock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.uiprotectalarms.notification_switch import get_notification_entries
from custom_components.uiprotectalarms.pyuiprotectalarms.constants import UIProtectApi
from custom_components.uiprotectalarms.pyuiprotectalarms.exceptions import NvrError

from .integrationtestbase import IntegrationTestBase


class TestNotificationSwitch(IntegrationTestBase):
    """Exercise notification discovery and entity control against mocked Protect."""

    @pytest.fixture
    def alarm(self):
        """Load an alarm with different notification channels for each receiver."""
        details = {
            "id": "alarm",
            "name": "Driveway",
            "enable": True,
            "actions": [
                {"type": "SEND_NOTIFICATION", "metadata": {"receivers": [
                    {"user": "first", "channels": ["push", "custom"]},
                    {"user": "second", "channels": ["email"]},
                ]}},
                {"type": "SEND_NOTIFICATION", "metadata": {"receivers": [
                    {"user": "third", "channels": ["email", "push"]},
                ]}},
                {"type": "OTHER_ACTION", "metadata": {"receivers": [
                    {"user": "fourth", "channels": ["push"]},
                ]}},
            ],
        }
        self.mock_api.side_effect = [
            (None, 404), ([details], 200), ([], 200), (None, 404),
        ]
        self.manager.load_automations()
        self.manager.load_notifications()
        self.mock_api.reset_mock()
        return self.manager.automations["alarm"]

    def toggle(self, switch, enabled):
        """Invoke the asynchronous HA switch entry point."""
        async def executor_job(func, *args):
            return func(*args)

        switch.hass = Mock(async_add_executor_job=executor_job)
        with patch.object(switch, "async_write_ha_state") as write_state:
            asyncio.run(switch.async_turn_on() if enabled else switch.async_turn_off())
        write_state.assert_called_once()

    @pytest.mark.parametrize(
        ("channel", "enabled", "fallback", "channels"),
        [
            ("push", False, False, [["custom", "new"], ["email"], ["email"]]),
            ("email", True, True, [["push", "custom", "new", "email"], ["email"], ["email", "push"]]),
        ],
    )
    def test_toggle_preserves_fresh_per_receiver_channels(self, alarm, channel, enabled, fallback, channels):
        """Start from Protect's fresh alarm and change only one channel per receiver."""
        original = deepcopy(alarm.raw_details)
        fresh = {**deepcopy(original), "enable": False, "name": "Renamed in Protect"}
        fresh["actions"][0]["metadata"]["receivers"][0]["channels"].append("new")
        expected = deepcopy(fresh)
        receivers = [
            *expected["actions"][0]["metadata"]["receivers"],
            *expected["actions"][1]["metadata"]["receivers"],
        ]
        for receiver, expected_channels in zip(receivers, channels, strict=True):
            receiver["channels"] = expected_channels.copy()
        fresh_snapshot = deepcopy(fresh)

        reads = [call(UIProtectApi.GET_AUTOMATIONS, alarm.id)]
        if fallback:
            self.mock_api.side_effect = [(None, 404), ([fresh], 200), (expected, 200)]
            reads.append(call(UIProtectApi.GET_AUTOMATIONS))
        else:
            self.mock_api.side_effect = [(fresh, 200), (None, 200)]

        push, email = get_notification_entries(self.manager.notifications)
        self.toggle(push if channel == "push" else email, enabled)

        assert self.mock_api.call_args_list == [
            *reads, call(UIProtectApi.UPDATE_AUTOMATION, alarm.id, expected),
        ]
        assert fresh == fresh_snapshot
        assert alarm.raw_details == expected
        assert push.is_on is (channel != "push")
        assert email.is_on is True

    @pytest.mark.parametrize("read_fails", [False, True])
    def test_failed_toggle_surfaces_error_and_keeps_state(self, alarm, read_fails):
        """Surface refresh and write failures without changing local objects."""
        original = deepcopy(alarm.raw_details)
        fresh = {**deepcopy(original), "enable": False}
        self.mock_api.side_effect = (
            [(None, 404), ([], 200)] if read_fails else [(fresh, 200), (None, 500)]
        )
        push, email = get_notification_entries(self.manager.notifications)
        notification = push.pyuiprotectalarms_notification
        notification_state = deepcopy(notification.raw_details)

        async def executor_job(func, *args):
            return func(*args)

        push.hass = Mock(async_add_executor_job=executor_job)
        with (
            patch.object(push, "async_write_ha_state") as write_state,
            pytest.raises(HomeAssistantError, match="no longer exists" if read_fails else "status 500") as error,
        ):
            asyncio.run(push.async_turn_off())

        assert isinstance(error.value.__cause__, NvrError)
        write_state.assert_not_called()
        assert alarm.raw_details == original
        assert notification.raw_details == notification_state
        assert push.is_on is True
        assert email.is_on is True
        if read_fails:
            assert all(request.args[0] == UIProtectApi.GET_AUTOMATIONS for request in self.mock_api.call_args_list)

    @pytest.mark.parametrize("invalid_channels", ["email", None, ["email", 42]])
    def test_toggle_rejects_invalid_receiver_channels(self, alarm, invalid_channels):
        """Reject malformed channels in the fresh alarm before sending any write."""
        original = deepcopy(alarm.raw_details)
        fresh = deepcopy(original)
        fresh["actions"][0]["metadata"]["receivers"][1]["channels"] = invalid_channels
        self.mock_api.side_effect = [(fresh, 200), (None, 200)]
        push, email = get_notification_entries(self.manager.notifications)
        notification = push.pyuiprotectalarms_notification
        notification_state = deepcopy(notification.raw_details)

        async def executor_job(func, *args):
            return func(*args)

        push.hass = Mock(async_add_executor_job=executor_job)
        with (
            patch.object(push, "async_write_ha_state") as write_state,
            pytest.raises(HomeAssistantError, match="invalid notification receiver channels"),
        ):
            asyncio.run(push.async_turn_off())

        assert self.mock_api.call_args_list == [call(UIProtectApi.GET_AUTOMATIONS, alarm.id)]
        write_state.assert_not_called()
        assert alarm.raw_details == original
        assert notification.raw_details == notification_state
        assert push.is_on is True
        assert email.is_on is True
