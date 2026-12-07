"""Constants for Uiprotectalarms Integration for HomeAssistant."""

LOGGER = "uiprotectalarms"
DOMAIN = "uiprotectalarms"
PYUIPROTECTALARMS_MANAGER = "pyuiprotectalarms_manager"
UIPROTECTALARMS_PLATFORMS = "platforms"

CONF_RULE_PREFIX = "rule_prefix"
CONF_NOTIFICATION_SWITCHES = "notification_switches"
DEFAULT_NOTIFICATION_SWITCHES = True

SERVICE_REFRESH_ALARMS = "refresh_alarms"

# Dispatcher signal sent after the alarm list was re-read from Protect.
# Formatted with the config entry id.
SIGNAL_ALARMS_UPDATED = "uiprotectalarms_alarms_updated_{}"
