"""UniFi Protect alarm automation API."""

import logging
from threading import Lock
from typing import TYPE_CHECKING, Dict

from .constants import (
        UIProtectApi
)

from .pyuiprotectbaseobject import PyUIProtectBaseObject
from .exceptions import NvrError
from .helpers import ProtectErrorResponse

_LOGGER = logging.getLogger(__name__)

if TYPE_CHECKING:
    from pyuiprotectalarms import PyUIProtectAlarms


class PyUIProtectAutomation(PyUIProtectBaseObject):
    """Class to represent a Unifi Protect Alarm Automation."""

    def __init__(
        self, details: Dict[str, list], PyUIProtectAlarms: "PyUIProtectAlarms",
        *, global_automation: bool = False,
    ):
        super().__init__(details, PyUIProtectAlarms)

        self.is_global = global_automation
        self.local_update_lock = Lock()
        self._name : str = None
        self._enabled : bool = None
        self._id : str = None
        self._raw_details : dict = None

        self.update_state(details)

    def __repr__(self):
        # Representation string of object.
        return f"<{self.__class__.__name__}:{self._id}:{self._name}>"
    
    @property
    def name(self) -> str:
        return self._name

    @property
    def enabled(self) -> bool:
        return self._enabled
    
    @enabled.setter
    def enabled(self, value: bool):
        """Enable or disable the automation."""
        if self.is_global:
            self._set_global_enabled(value)
            return

        with self.local_update_lock:
            self._set_local_enabled(value)

    def _set_local_enabled(self, value: bool) -> None:
        details = dict(self.read_local_details())
        name = details.get("name", self._name) or ""

        # If the automation is disabled, add (Disabled) to the name, and remove it if enabled.
        if value is True:
            if name.endswith(" (Disabled)"):
                name = name[:-11]
        elif not name.endswith(" (Disabled)"):
            name = name + " (Disabled)"
        details["name"] = name
        details["enable"] = value

        response, status_code = self._uiProtectAlarms.call_uiprotect_api(
            UIProtectApi.UPDATE_AUTOMATION, self._id, details
        )
        if status_code != 200:
            raise NvrError(
                f"Unable to update alarm {self._id} (status {status_code})"
                f"{ProtectErrorResponse.suffix(response)}"
            )

        # Only change local state once Protect accepted the change
        self.handle_server_update_base(response if response else details)

    def read_local_details(self) -> dict:
        """Fetch the current Local Automation before editing it."""
        # Refresh from the server before updating to avoid overwriting concurrent changes
        # made directly in UniFi Protect since the integration was last loaded.
        refresh_response, refresh_status = self._uiProtectAlarms.call_uiprotect_api(
            UIProtectApi.GET_AUTOMATIONS, self._id
        )
        if refresh_status != 200 or not isinstance(refresh_response, dict):
            # Some Protect versions have no single-alarm endpoint (404):
            # read the full list and pick this alarm from it
            _LOGGER.debug("Single alarm read failed (status %s), reading full list", refresh_status)
            list_response, list_status = self._uiProtectAlarms.call_uiprotect_api(
                UIProtectApi.GET_AUTOMATIONS
            )
            if list_status != 200 or not isinstance(list_response, list):
                raise NvrError(
                    f"Unable to read alarm {self._id} before update (status {list_status})"
                    f"{ProtectErrorResponse.suffix(list_response) or ProtectErrorResponse.suffix(refresh_response)}"
                )
            refresh_response = next((a for a in list_response if isinstance(a, dict) and a.get("id") == self._id), None)
            if refresh_response is None:
                raise NvrError(f"Alarm {self._id} no longer exists in UniFi Protect")

        _LOGGER.debug("Refreshed automation %s before update", self._id)
        return refresh_response

    def _read_global_rule(self) -> dict:
        """Read the current rule from the Global Automations list."""
        rules, status = self._uiProtectAlarms.call_uiprotect_api(UIProtectApi.GET_GLOBAL_AUTOMATIONS)
        if status != 200 or not isinstance(rules, list):
            hint = " Check the account's UniFi OS Alarm Manager permissions." if status in (401, 403) else ""
            raise NvrError(
                f"Unable to read Global Automation {self._id} (status {status})"
                f"{ProtectErrorResponse.suffix(rules)}.{hint}"
            )
        for rule in rules:
            if isinstance(rule, dict) and rule.get("id") == self._id:
                return rule
        raise NvrError(f"Global Automation {self._id} no longer exists in UniFi Protect")

    def _set_global_enabled(self, value: bool) -> None:
        """Pause or resume the Global Automation."""
        paused = not value
        response, status = self._uiProtectAlarms.call_uiprotect_api(
            UIProtectApi.SET_GLOBAL_AUTOMATION_PAUSED, f"{self._id}/paused", {"paused": paused}
        )
        if status not in (200, 204):
            hint = " Check the account's UniFi OS Alarm Manager permissions." if status in (401, 403) else ""
            raise NvrError(
                f"Unable to update Global Automation {self._id} (status {status})"
                f"{ProtectErrorResponse.suffix(response)}.{hint}"
            )
        rule = self._read_global_rule()
        # Protect's rule schema treats null or an omitted pause flag as active.
        confirmed = rule.get("is_paused")
        if confirmed is not paused and (paused or confirmed is not None):
            raise NvrError(f"UniFi Protect did not confirm the new state of Global Automation {self._id}")
        self.handle_server_update_base(rule)

    @property
    def id(self):
        """Return the id of the device."""
        return self._id

    @property
    def raw_details(self):
        """Return the raw details of the device."""
        return self._raw_details

    def update_state(self, state: dict):
        _LOGGER.debug("PyUIProtectAutomation:update_state: %s", state.get("id"))
        super().update_state(state)

        self._raw_details = state
        self._id = state.get("id")
        self._enabled = not state.get("is_paused") if self.is_global else state.get("enable")
        self._name = state.get("title" if self.is_global else "name")
