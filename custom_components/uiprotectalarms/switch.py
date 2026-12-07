"""Support additional switches for some Uiprotectalarms devices"""
# Suppress warnings about DataClass constructors
# pylint: disable=E1123

# Suppress warnings about unused function arguments
# pylint: disable=W0613
from __future__ import annotations

from typing import Any, Callable
from dataclasses import dataclass
import logging

from .haimports import (
    AddEntitiesCallback,
    ConfigEntry,
    HomeAssistant,
    SwitchEntity,
    SwitchEntityDescription,
    async_dispatcher_connect,
    callback,
)
from .pyuiprotectalarms import PyUIProtectAlarms
from .pyuiprotectalarms.pyuiprotectautomation import PyUIProtectAutomation
from .baseentity import UIProtectAlarmsBaseEntityHA
from .notification_switch import get_notification_entries
from .pyuiprotectalarms.exceptions import UnifiProtectError
from homeassistant.exceptions import HomeAssistantError

from .const import (
    LOGGER,
    DOMAIN,
    PYUIPROTECTALARMS_MANAGER,
    CONF_NOTIFICATION_SWITCHES,
    DEFAULT_NOTIFICATION_SWITCHES,
    SIGNAL_ALARMS_UPDATED,
)

_LOGGER = logging.getLogger(LOGGER)


@dataclass
class UIProtectAlarmsSwitchHAEntityDescription(SwitchEntityDescription):
    """Describe UIProtectAlarms Switch entity."""

    attr_name: str = None
    icon: str = None
    alarm_name_fn: Callable[[str], str] = None

SWITCHES: list[UIProtectAlarmsSwitchHAEntityDescription] = [
    UIProtectAlarmsSwitchHAEntityDescription(
        key="Enabled",
        translation_key="alarm_enabled",
        attr_name="enabled",
        alarm_name_fn=lambda alarm_name : alarm_name if not alarm_name.endswith(" (Disabled)") else alarm_name[:-11] 
    )
]

def get_entries(pyuiprotectalarms_automations : dict[PyUIProtectAutomation]) -> list[UIProtectAlarmsSwitchHA]:
    """Get the Uiprotectalarms Switches for the devices."""
    switch_ha_collection : UIProtectAlarmsSwitchHA = []

    for pyuiprotectalarms_automation in pyuiprotectalarms_automations.values():

        _LOGGER.debug("Switch:get_entries: Adding switches for %s", pyuiprotectalarms_automation.name)
        switch_keys : list[str] = []

        for switch_definition in SWITCHES:
            _LOGGER.debug("Switch:get_entries: checking attribute: %s on %s", switch_definition.attr_name, pyuiprotectalarms_automation.name)

            if (switch_definition.key in switch_keys):
                _LOGGER.error("Switch:get_entries: Duplicate switch key %s", switch_definition.key)
                continue
            
            _LOGGER.debug("Switch:get_entries: Adding switch %s", switch_definition.key)
            switch_keys.append(switch_definition.key)
            switch_ha_collection.append(UIProtectAlarmsSwitchHA(pyuiprotectalarms_automation, switch_definition))

    return switch_ha_collection


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Uiprotectalarms Switch platform."""
    _LOGGER.info("Starting Uiprotectalarms Switch Platform")

    pyuiprotectalarms_manager: PyUIProtectAlarms = hass.data[DOMAIN][PYUIPROTECTALARMS_MANAGER]

    notification_switches = config_entry.options.get(
        CONF_NOTIFICATION_SWITCHES, DEFAULT_NOTIFICATION_SWITCHES
    )
    known_automation_ids: set[str] = set()
    known_notification_ids: set[str] = set()

    @callback
    def _async_add_new_switches() -> None:
        """Add switches for alarms and notifications newly found in Protect."""
        nonlocal known_automation_ids, known_notification_ids
        # Snapshot the alarm dict since a load runs in an executor thread.
        automations = pyuiprotectalarms_manager.automations.copy()
        entities = get_entries({
            alarm_id: alarm for alarm_id, alarm in automations.items()
            if alarm_id not in known_automation_ids
        })
        known_automation_ids = set(automations)

        if notification_switches:
            notifications = pyuiprotectalarms_manager.notifications
            entities.extend(get_notification_entries({
                notification_id: notification
                for notification_id, notification in notifications.items()
                if notification_id not in known_notification_ids
            }))
            known_notification_ids = set(notifications)

        if entities:
            async_add_entities(entities)

    _async_add_new_switches()
    config_entry.async_on_unload(
        async_dispatcher_connect(
            hass,
            SIGNAL_ALARMS_UPDATED.format(config_entry.entry_id),
            _async_add_new_switches,
        )
    )

class UIProtectAlarmsSwitchHA(UIProtectAlarmsBaseEntityHA, SwitchEntity):

    def __init__(
        self, 
        pyuiprotectalarms_automation: PyUIProtectAutomation, 
        description: UIProtectAlarmsSwitchHAEntityDescription
    ) -> None:
        super().__init__(pyuiprotectalarms_automation)

        self.pyuiprotectalarms_automation = pyuiprotectalarms_automation

        # Note this is a "magic" HA property.  Don't rename
        self.entity_description = description
        automation_name = pyuiprotectalarms_automation.name
        if (description.alarm_name_fn is not None):
            automation_name = description.alarm_name_fn(automation_name)

        self._attr_name = automation_name + " " + description.key
        self._attr_unique_id = f"{pyuiprotectalarms_automation.id}-{description.key}"
        self._attr_should_poll = False

    @property
    def is_on(self) -> bool:
        """Return True if device is on."""
        _LOGGER.debug(
            "UiprotectalarmsSwitchHA:is_on for %s %s is %s",
            self.pyuiprotectalarms_automation.name,
            self.entity_description.key,
            getattr(self.pyuiprotectalarms_automation, self.entity_description.attr_name),
        )
        
        return getattr(self.pyuiprotectalarms_automation, self.entity_description.attr_name)

    def _set(self, value: bool) -> None:
        try:
            setattr(self.pyuiprotectalarms_automation, self.entity_description.attr_name, value)
        except UnifiProtectError as err:
            raise HomeAssistantError(
                f"UniFi Protect: could not switch {self.pyuiprotectalarms_automation.name}: {err}"
            ) from err

    def turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Turn the device on."""
        _LOGGER.debug("Turning on %s %s", self.pyuiprotectalarms_automation.name, self.entity_description.key)
        self._set(True)

    def turn_off(self, **kwargs: Any) -> None:
        """Turn the device off."""
        _LOGGER.debug(
            "Turning off %s %s", self.pyuiprotectalarms_automation.name, self.entity_description.key
        )
        self._set(False)
