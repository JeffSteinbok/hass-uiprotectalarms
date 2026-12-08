"""Uiprotectalarms API for controlling notifications."""

from copy import deepcopy
import logging
from typing import TYPE_CHECKING

from .constants import (
        LOGGER_NAME,
        UIProtectApi
)

from .exceptions import NvrError
from .helpers import ProtectErrorResponse
from .pyuiprotectbaseobject import PyUIProtectBaseObject

_LOGGER = logging.getLogger(LOGGER_NAME)

if TYPE_CHECKING:
    from pyuiprotectalarms import PyUIProtectAlarms


class PyUIProtectNotification(PyUIProtectBaseObject):
    """Class to represent a Unifi Protect Notification setting.
    
    Note: When updating notifications, the changes are applied to all users
    in the UniFi Protect system, not just the authenticated user.
    """

    def __init__(self, details: dict, PyUIProtectAlarms: "PyUIProtectAlarms"):
        super().__init__(details, PyUIProtectAlarms)

        self._name : str = None
        self._id : str = None
        self._push_enabled : bool = None
        self._email_enabled : bool = None
        self._raw_details : dict = None

        self.update_state(details)

    def __repr__(self):
        # Representation string of object.
        return f"<{self.__class__.__name__}:{self._id}:{self._name}>"
    
    @property
    def name(self) -> str:
        return self._name

    @property
    def id(self) -> str:
        """Return the id of the notification."""
        return self._id

    @property
    def push_enabled(self) -> bool:
        """Return if push notifications are enabled."""
        return self._push_enabled
    
    @push_enabled.setter
    def push_enabled(self, value: bool):
        """Enable or disable push notifications."""
        self._update_notification_channel("push", value)
    
    @property
    def email_enabled(self) -> bool:
        """Return if email notifications are enabled."""
        return self._email_enabled
    
    @email_enabled.setter
    def email_enabled(self, value: bool):
        """Enable or disable email notifications."""
        self._update_notification_channel("email", value)

    def _update_notification_channel(self, channel: str, enabled: bool):
        """Update a specific notification channel (push or email) for all users."""
        if self._raw_details is None or self._id is None:
            return
        
        # If this notification was extracted from an automation, update the automation instead
        if hasattr(self, '_automation_id') and self._automation_id:
            _LOGGER.debug("Updating notification channel %s=%s via automation %s", 
                         channel, enabled, self._automation_id)
            self._update_notification_via_automation(channel, enabled)
            return
        
        setattr(self, f"_{channel}_enabled", enabled)
        # Get list of users
        users = getattr(self._uiProtectAlarms, '_users', [])
        
        if not users:
            _LOGGER.warning("No users found, trying to load users first")
            self._uiProtectAlarms.load_users()
            users = getattr(self._uiProtectAlarms, '_users', [])
        
        if not users:
            _LOGGER.error("Cannot update notifications: no users available")
            # Fallback: update only for current user
            self._update_notification_single()
            return
        
        # Update notification for each user
        success_count = 0
        for user in users:
            user_id = user.get("id")
            if not user_id:
                continue
            
            # Prepare update payload with user-specific path
            update_payload = self._raw_details.copy()
            
            # Try to update notification for this specific user
            _, status_code = self._uiProtectAlarms.call_uiprotect_api(
                UIProtectApi.UPDATE_NOTIFICATION, 
                f"{self._id}?userId={user_id}", 
                update_payload
            )
            
            if status_code == 200:
                success_count += 1
                _LOGGER.debug("Updated notification %s for user %s", self._id, user_id)
            else:
                _LOGGER.debug("Failed to update notification %s for user %s, status: %s", 
                             self._id, user_id, status_code)
        
        if success_count > 0:
            _LOGGER.info("Updated notification %s for %d/%d users", 
                        self._id, success_count, len(users))
            # Update local state
            self._push_enabled = "push" in self._raw_details.get("channels", [])
            self._email_enabled = "email" in self._raw_details.get("channels", [])
        else:
            # If all user-specific updates failed, try single update as fallback
            _LOGGER.warning("All user-specific updates failed, trying single update")
            self._update_notification_single()
    
    def _update_notification_via_automation(self, channel: str, enabled: bool):
        """Update notification channel by updating the automation that contains it."""
        automation = self._uiProtectAlarms.automations.get(self._automation_id)
        if automation is None:
            raise NvrError(f"Alarm {self._automation_id} is unavailable for notification update")

        with automation.local_update_lock:
            details = deepcopy(automation.read_local_details())
            receivers = list(self._notification_receivers(details))
            if not receivers:
                raise NvrError(f"Alarm {self._automation_id} has no notification receivers")

            for receiver in receivers:
                channels = receiver.get("channels", [])
                if not isinstance(channels, list) or any(not isinstance(current, str) for current in channels):
                    raise NvrError(f"Alarm {self._automation_id} has invalid notification receiver channels")
                if enabled:
                    if channel not in channels:
                        receiver["channels"] = [*channels, channel]
                else:
                    receiver["channels"] = [current for current in channels if current != channel]

            response, status = self._uiProtectAlarms.call_uiprotect_api(
                UIProtectApi.UPDATE_AUTOMATION, self._automation_id, details
            )
            if status != 200:
                raise NvrError(
                    f"Unable to update alarm {self._automation_id} notifications (status {status})"
                    f"{ProtectErrorResponse.suffix(response)}"
                )

            updated = {**details, **response} if isinstance(response, dict) else details
            channels = {
                current
                for receiver in self._notification_receivers(updated)
                for current in receiver.get("channels", [])
            }
            automation.handle_server_update_base(updated)
            self.handle_server_update_base({**self._raw_details, "channels": sorted(channels)})

    @staticmethod
    def _notification_receivers(details: dict):
        """Yield receivers from every notification action in an alarm."""
        for action in details.get("actions", []):
            if action.get("type") == "SEND_NOTIFICATION":
                yield from action.get("metadata", {}).get("receivers", [])

    def _update_notification_single(self):
        """Update notification for current user only (fallback method)."""
        if self._raw_details is None or self._id is None:
            return
        
        update_payload = self._raw_details.copy()
        
        response, status_code = self._uiProtectAlarms.call_uiprotect_api(
            UIProtectApi.UPDATE_NOTIFICATION, 
            self._id, 
            update_payload
        )
        if status_code == 200:
            if response:
                self.handle_server_update_base(response)
            else:
                # If response is empty, just update local state
                self._push_enabled = "push" in self._raw_details.get("channels", [])
                self._email_enabled = "email" in self._raw_details.get("channels", [])

    @property
    def raw_details(self):
        """Return the raw details of the notification."""
        return self._raw_details

    def update_state(self, state: dict):
        _LOGGER.debug("PyUIProtectNotification:update_state: %s", state.get("id"))
        super().update_state(state)

        self._raw_details = state
        self._id = state.get("id")
        self._name = state.get("name") or state.get("type", "Unknown")
        
        # Store automation_id if this notification was extracted from an automation
        self._automation_id = state.get("automation_id")
        
        # Parse channels to determine push and email status
        channels = state.get("channels", [])
        self._push_enabled = "push" in channels
        self._email_enabled = "email" in channels
