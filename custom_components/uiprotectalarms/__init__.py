"""UIprotectalarms HomeAssistant Integration."""

import asyncio
import logging
import time
from datetime import timedelta

from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval

from .haimports import *  # pylint: disable=W0401,W0614
from .const import (
    LOGGER,
    DOMAIN,
    PYUIPROTECTALARMS_MANAGER,
    UIPROTECTALARMS_PLATFORMS,
    CONF_RULE_PREFIX,
    CONF_NOTIFICATION_SWITCHES,
    DEFAULT_NOTIFICATION_SWITCHES,
    SERVICE_REFRESH_ALARMS,
    SIGNAL_ALARMS_UPDATED,
)
from homeassistant.helpers import entity_registry as er

_LOGGER = logging.getLogger(LOGGER)

# How often alarm states are re-read from Protect
SYNC_INTERVAL = timedelta(minutes=5)


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    "HomeAssistant EntryPoint"
    _LOGGER.debug("async_setup_entry")

    _LOGGER.debug(config_entry.data.get(CONF_USERNAME))
    host = config_entry.data.get(CONF_HOST)
    username = config_entry.data.get(CONF_USERNAME)
    password = config_entry.data.get(CONF_PASSWORD)
    rule_prefix = config_entry.options.get(CONF_RULE_PREFIX)

    from .pyuiprotectalarms import PyUIProtectAlarms  # pylint: disable=C0415

    pyuiprotectalarms_manager = PyUIProtectAlarms(host, username, password)
    pyuiprotectalarms_manager.automation_rule_prefix = rule_prefix

    from .pyuiprotectalarms.exceptions import NotAuthorized, UnifiProtectError  # pylint: disable=C0415

    notification_switches = config_entry.options.get(
        CONF_NOTIFICATION_SWITCHES, DEFAULT_NOTIFICATION_SWITCHES
    )

    notifications_loaded = False
    try:
        await hass.async_add_executor_job(pyuiprotectalarms_manager.authenticate)
        await hass.async_add_executor_job(pyuiprotectalarms_manager.load_automations)
        if notification_switches:
            notifications_loaded = await hass.async_add_executor_job(
                pyuiprotectalarms_manager.load_notifications
            )
    except NotAuthorized as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except UnifiProtectError as err:
        # HA retries the setup later instead of leaving the integration dead
        raise ConfigEntryNotReady(f"UniFi Protect not reachable: {err}") from err

    _LOGGER.info("%d UIProtect automations found", len(pyuiprotectalarms_manager.automations))

    if notification_switches:
        _LOGGER.info("%d UIProtect notifications found", len(pyuiprotectalarms_manager.notifications))
        if pyuiprotectalarms_manager.uses_global_automations:
            _LOGGER.info("Notification switches are unavailable on Global Automations consoles")
    else:
        _LOGGER.info("Push/email notification switches disabled in options")
    if not notification_switches or notifications_loaded:
        _async_prune_notification_entities(
            hass, config_entry, pyuiprotectalarms_manager, enabled=notification_switches
        )

    # load_automations() raises on any error, so the alarm list is complete here:
    # remove switches of alarms that were deleted in UniFi Protect
    _async_remove_stale_alarm_entities(hass, config_entry, pyuiprotectalarms_manager)

    platforms = set()
    platforms.add(Platform.SWITCH)

    hass.data[DOMAIN] = {}
    hass.data[DOMAIN][PYUIPROTECTALARMS_MANAGER] = pyuiprotectalarms_manager
    hass.data[DOMAIN][UIPROTECTALARMS_PLATFORMS] = platforms

    _LOGGER.debug("Platforms are: %s", platforms)

    await hass.config_entries.async_forward_entry_setups(config_entry, platforms)

    sync_lock = asyncio.Lock()

    async def _async_sync_alarms() -> None:
        async with sync_lock:
            try:
                await hass.async_add_executor_job(pyuiprotectalarms_manager.load_automations)
                try:
                    if notification_switches:
                        notifications_loaded = await hass.async_add_executor_job(
                            pyuiprotectalarms_manager.load_notifications
                        )
                        if notifications_loaded:
                            _async_prune_notification_entities(
                                hass, config_entry, pyuiprotectalarms_manager, enabled=True
                            )
                finally:
                    _async_alarms_updated(hass, config_entry, pyuiprotectalarms_manager)
            except UnifiProtectError as err:
                if pyuiprotectalarms_manager.set_sync_result(False):
                    _LOGGER.warning("UniFi Protect alarm sync failed: %s", err)
                raise
            if pyuiprotectalarms_manager.set_sync_result(True):
                _LOGGER.info("UniFi Protect alarm sync recovered")

    async def async_refresh_automations(service: ServiceCall) -> None:
        """Refresh the automations and notifications."""
        _LOGGER.debug("Refreshing automations and notifications")
        try:
            await _async_sync_alarms()
        except UnifiProtectError as err:
            raise HomeAssistantError(f"UniFi Protect refresh failed: {err}") from err

    hass.services.async_register(
        DOMAIN, SERVICE_REFRESH_ALARMS, async_refresh_automations
    )

    auth_failed = False

    async def _async_periodic_sync(_now) -> None:
        """Keep HA in sync with changes made directly in Protect."""
        nonlocal auth_failed
        if auth_failed:
            return
        try:
            await _async_sync_alarms()
        except NotAuthorized:
            auth_failed = True
            config_entry.async_start_reauth(hass)
            return
        except UnifiProtectError:
            return

    config_entry.async_on_unload(
        async_track_time_interval(hass, _async_periodic_sync, SYNC_INTERVAL)
    )

    original_options = config_entry.options

    async def _async_options_updated(hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        """Reload for an options change. Credential flows schedule their own reload."""
        if config_entry.options != original_options:
            await hass.config_entries.async_reload(config_entry.entry_id)

    config_entry.async_on_unload(config_entry.add_update_listener(_async_options_updated))

    return True


def _async_remove_stale_alarm_entities(
    hass: HomeAssistant, config_entry: ConfigEntry, pyuiprotectalarms_manager
) -> None:
    """Remove alarm switches whose alarm is no longer in the loaded alarm list."""
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, config_entry.entry_id)
    stale_alarm_ids = {
        entry.unique_id.removesuffix("-Enabled")
        for entry in entries
        if entry.domain == "switch"
        and entry.unique_id.endswith("-Enabled")
        and entry.unique_id.removesuffix("-Enabled") not in pyuiprotectalarms_manager.automations
    }
    stale_unique_ids = {f"{alarm_id}-Enabled" for alarm_id in stale_alarm_ids}
    if not pyuiprotectalarms_manager.uses_global_automations:
        stale_unique_ids.update(
            f"{alarm_id}-{channel}" for alarm_id in stale_alarm_ids for channel in ("push", "email")
        )

    for entry in entries:
        if entry.domain == "switch" and entry.unique_id in stale_unique_ids:
            _LOGGER.info("Removing %s, it no longer exists in UniFi Protect", entry.entity_id)
            registry.async_remove(entry.entity_id)


def _async_prune_notification_entities(
    hass: HomeAssistant, config_entry: ConfigEntry, manager, *, enabled: bool
) -> None:
    """Remove disabled notification switches or stale switches of loaded Local alarms."""
    local_ids = {alarm.id for alarm in manager.automations.values() if not alarm.is_global}
    if enabled and not local_ids:
        return

    registry = er.async_get(hass)
    for entry in er.async_entries_for_config_entry(registry, config_entry.entry_id):
        alarm_id, _, channel = entry.unique_id.rpartition("-")
        # Cleanup always requires a complete <id>-<channel> switch ID, even when disabled.
        if (
            entry.domain == "switch"
            and alarm_id.strip()
            and channel in ("push", "email")
            and (not enabled or (alarm_id in local_ids and alarm_id not in manager.notifications))
        ):
            _LOGGER.info("Removing notification switch %s", entry.entity_id)
            registry.async_remove(entry.entity_id)


def _async_alarms_updated(
    hass: HomeAssistant, config_entry: ConfigEntry, pyuiprotectalarms_manager
) -> None:
    """Sync the alarm switches after the alarm list was re-read from Protect.

    Only call this after load_automations() succeeded, so the list is complete.
    Switches of deleted alarms are removed here; the switch platform listens
    for the signal and adds switches for alarms created since the last load.
    """
    _async_remove_stale_alarm_entities(hass, config_entry, pyuiprotectalarms_manager)
    async_dispatcher_send(hass, SIGNAL_ALARMS_UPDATED.format(config_entry.entry_id))


async def async_unload_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if DOMAIN not in hass.data:
        return True
    
    unload_ok = await hass.config_entries.async_unload_platforms(
        config_entry,
        hass.data[DOMAIN][UIPROTECTALARMS_PLATFORMS],
    )
    
    if unload_ok:
        hass.services.async_remove(DOMAIN, SERVICE_REFRESH_ALARMS)
        hass.data.pop(DOMAIN)

    return unload_ok
