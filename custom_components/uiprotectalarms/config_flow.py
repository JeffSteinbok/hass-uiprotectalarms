"""Config (and Options) flow for Uiprotectalarms integration."""
import logging
from typing import Any

import voluptuous as vol

from .haimports import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, callback, config_entries
from .const import (
    DOMAIN,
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

    async def _async_login_errors(self, data):
        """Validate credentials and return the form errors, if any."""
        manager = PyUIProtectAlarms(data[CONF_HOST], data[CONF_USERNAME], data[CONF_PASSWORD])
        try:
            if await self.hass.async_add_executor_job(manager.authenticate):
                return {}
        except NotAuthorized:
            pass
        except UnifiProtectError:
            return {"base": "cannot_connect"}
        return {"base": "invalid_auth"}

    async def async_step_user(self, user_input=None):
        """Handle a flow start."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        errors = {}
        if user_input is not None:
            errors = await self._async_login_errors(user_input)
            if not errors:
                return self.async_create_entry(title=user_input[CONF_HOST], data=user_input)

        return self.async_show_form(step_id="user", data_schema=DATA_SCHEMA, errors=errors)

    async def async_step_reauth(self, entry_data):
        """Start reauthentication for the existing entry."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        """Validate a replacement password using the stored host and username."""
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            password_update = {CONF_PASSWORD: user_input[CONF_PASSWORD]}
            errors = await self._async_login_errors(entry.data | password_update)
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates=password_update)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input=None):
        """Validate new connection details for the existing entry."""
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            errors = await self._async_login_errors(user_input)
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)

        suggestions = user_input if user_input is not None else entry.data
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                DATA_SCHEMA,
                {CONF_HOST: suggestions[CONF_HOST], CONF_USERNAME: suggestions[CONF_USERNAME]},
            ),
            errors=errors,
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
