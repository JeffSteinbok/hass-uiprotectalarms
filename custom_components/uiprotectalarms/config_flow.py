"""Config (and Options) flow for Uiprotectalarms integration."""
import logging
from typing import Any

import voluptuous as vol

from .haimports import * # pylint: disable=W0401,W0614
from .const import (
    DOMAIN,
    CONF_AUTO_RECONNECT,
    CONF_RULE_PREFIX,
    CONF_NOTIFICATION_SWITCHES,
    DEFAULT_NOTIFICATION_SWITCHES
)
from .pyuiprotectalarms import PyUIProtectAlarms
from .pyuiprotectalarms.exceptions import NotAuthorized, UnifiProtectError

_LOGGER = logging.getLogger("uiprotectalarms")

DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Required(CONF_HOST): str,
    }
)

class UiprotectalarmsFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Uiprotectalarms Custom config flow."""

    # The schema version of the entries that it creates
    # Home Assistant will call your migrate method if the version changes
    VERSION = 1

    def __init__(self) -> None:
        """Instantiate config flow."""
        self._username = None
        self._password = None
        self._host = None
        self._port = 443

    @callback
    def _show_form(self, errors=None):
        """Show form to the user."""
        return self.async_show_form(
            step_id="user",
            data_schema=DATA_SCHEMA,
            errors=errors if errors else {},
        )

    async def async_step_user(self, user_input=None):
        """Handle a flow start."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        if user_input is None:
            return self._show_form()

        self._username = user_input[CONF_USERNAME]
        self._password = user_input[CONF_PASSWORD]
        self._host = user_input[CONF_HOST]

        pyuiprotectalarms_manager = PyUIProtectAlarms(self._host,
                                                      self._username, 
                                                      self._password)
        try:
            authenticate = await self.hass.async_add_executor_job(pyuiprotectalarms_manager.authenticate)
        except NotAuthorized:
            return self._show_form(errors={"base": "invalid_auth"})
        except UnifiProtectError:
            return self._show_form(errors={"base": "cannot_connect"})
        if not authenticate:
            return self._show_form(errors={"base": "invalid_auth"})

        return self.async_create_entry(
            title=self._host,
            data={CONF_USERNAME: self._username, 
                  CONF_PASSWORD: self._password,
                  CONF_HOST: self._host
                  }
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return OptionsFlowHandler()

class OptionsFlowHandler(config_entries.OptionsFlow):
    """Handles options flow for the component."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> dict[str, Any]:
        """Manage the options for the custom component."""
        errors: dict[str, str] = {}

        _LOGGER.debug("Options Flow Step Init")
        if user_input is not None:
            _LOGGER.debug("UserInput is not none")
            return self.async_create_entry(title="", data=user_input)

        rule_prefix = self.config_entry.options.get(CONF_RULE_PREFIX)
        if rule_prefix is None:
            rule_prefix = ""

        notification_switches = self.config_entry.options.get(
            CONF_NOTIFICATION_SWITCHES, DEFAULT_NOTIFICATION_SWITCHES
        )

        options_schema = vol.Schema(
            {
                vol.Optional(CONF_RULE_PREFIX, default=rule_prefix): str,
                vol.Optional(CONF_NOTIFICATION_SWITCHES, default=notification_switches): bool,
            }
        )
        return self.async_show_form(
            step_id="init", data_schema=options_schema, errors=errors
        )
