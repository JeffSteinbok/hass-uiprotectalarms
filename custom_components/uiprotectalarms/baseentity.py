"""BaseDevice utilities for Protect Component."""

import logging

from .pyuiprotectalarms.pyuiprotectbaseobject import PyUIProtectBaseObject

from .haimports import * # pylint: disable=W0401,W0614

from .const import (
    DOMAIN,
    LOGGER
)

_LOGGER = logging.getLogger(LOGGER)

class UIProtectAlarmsBaseEntityHA(Entity):
    """Base class for all UIProtectAlarms entities."""

    def __init__(self, pyuiprotect_base_obj: PyUIProtectBaseObject) -> None:
        """Initialize the entity."""
        self.pyuiprotect_base_obj = pyuiprotect_base_obj

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device info."""

        return DeviceInfo(
            identifiers={
                # Serial numbers are unique identifiers within a specific domain
                (DOMAIN, self.pyuiprotect_base_obj._uiProtectAlarms._host)
            },
            name="NVR - " + self.pyuiprotect_base_obj._uiProtectAlarms._host,
            manufacturer="Ubiquiti",
            model="NVR"
        )

    @property
    def available(self) -> bool:
        """Return whether the latest console sync succeeded."""
        return self.pyuiprotect_base_obj._uiProtectAlarms.last_sync_succeeded

    async def async_added_to_hass(self):
        """Register callbacks."""

        # Store hass reference for thread-safe updates
        hass_ref = self.hass

        # Create a callback to update state in HA and add it a callback in
        # the PyUIProtectAlarms device. This will cause all handle_server_update responses
        # to update the state in HA.
        def update_state():
            # Schedule the state update in the event loop
            # This ensures we're not calling async_write_ha_state from a thread
            if hass_ref and hass_ref.loop and hass_ref.loop.is_running():
                # Hop onto the event loop thread using call_soon_threadsafe.
                def schedule_update():
                    # This function runs in the event loop thread.
                    # async_write_ha_state() is a synchronous @callback that returns
                    # None - it is NOT a coroutine. Passing it to
                    # hass.async_create_task() raises
                    # "TypeError: a coroutine was expected, got None", so it has to be
                    # called directly from the event loop thread.
                    self.async_write_ha_state()

                # Schedule the function to run in the event loop
                hass_ref.loop.call_soon_threadsafe(schedule_update)
            else:
                # Fallback: try to schedule directly if loop is not available
                _LOGGER.warning("Cannot schedule state update: hass or loop not available")

        self.pyuiprotect_base_obj.add_attr_callback(update_state)
        self.async_on_remove(
            self.pyuiprotect_base_obj._uiProtectAlarms.add_sync_listener(self.async_write_ha_state)
        )
