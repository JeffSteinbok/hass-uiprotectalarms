# HomeAssistant Plugin for Enabling/Disabling UniFi Protect Alarms

[![CI Validation](https://github.com/JeffSteinbok/hass-uiprotectalarms/actions/workflows/ci.yaml/badge.svg)](https://github.com/JeffSteinbok/hass-uiprotectalarms/actions/workflows/ci.yaml)
[![Release Automation](https://github.com/JeffSteinbok/hass-uiprotectalarms/actions/workflows/release.yaml/badge.svg)](https://github.com/JeffSteinbok/hass-uiprotectalarms/actions/workflows/release.yaml)

[![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=JeffSteinbok&repository=hass-uiprotectalarms&category=integration)

This integration is heavily based on the work done on the official (unofficial) UniFi Protect Python library here:  https://github.com/uilibs/uiprotect.

I wanted a quick solution for enabling and disabling alarms from HomeAssistant, and I didn't have the time at the moment to
integrate it properly into the official library so I put this together.

The integration exposes UniFi Protect alarms as Home Assistant switches. It syncs the alarm list and state, along with available notification switches, every five minutes. To sync immediately, run the **Refresh alarms** action (`uiprotectalarms.refresh_alarms`).

## Table of Contents
- [Installation](#installation)
- [Setup](#setup)
- [Troubleshooting](#troubleshooting)
- [Debugging](#debugging)
- [To Do](#todo)

<a name="installation"></a>
## Installation

### Marketplace (Recommended)

On Home Assistant 2026.11 and later, add this integration as a custom repository in Marketplace.

1. Use the **Open in Marketplace** button above, or go to **Settings → Marketplace → Add from link** and enter `https://github.com/JeffSteinbok/hass-uiprotectalarms`.
1. Connect GitHub if prompted. If Marketplace asks for a **Type**, choose **Integration**. Confirm the addition.
1. Open the repository in Marketplace and select **Install** to open the **Add Integration** flow immediately. Configure the integration from that flow. Restart Home Assistant after updates.

#### Home Assistant 2026.10 and older (HACS)

[![Open in HACS](https://img.shields.io/badge/HACS-Open%20repository-41BDF5.svg?style=for-the-badge)](https://my.home-assistant.io/redirect/hacs_repository/?owner=JeffSteinbok&repository=hass-uiprotectalarms&category=integration)

1. Use the **HACS Open repository** button to open the repository in HACS on Home Assistant 2026.10 or older. You can also add `https://github.com/JeffSteinbok/hass-uiprotectalarms` as a custom repository in HACS with the category **Integration**.
1. Search for `jeffsteinbok/hass-uiprotectalarms` in HACS and install it.
1. Restart Home Assistant and configure the integration from the **Add Integration** flow.

### Manually
Copy the `uiprotectalarms` directory into your `/config/custom_components` directory, then restart your HomeAssistant Core.

## Setup

1. Create a local user on the UniFi console and give it permission to manage Protect alarms. **Global Automations** also requires access to the UniFi OS alarm API, which may require the console's **Super Admin** role.
2. In Home Assistant, open the **Add Integration** flow for **UniFi Protect Alarm Integration**. Enter the console's hostname or IP address and the local user's username and password. The connection uses HTTPS on port 443 by default.
3. Open the integration's options to adjust which switches are created:
   - **Alarm name prefix** imports only alarms whose names start with the prefix you enter. Leave it blank to import all alarms.
   - **Create push and email notification switches** is enabled by default. Switches appear for the notification settings the integration can load. Changes made with these switches affect all Protect users.

## Troubleshooting

- **Login fails**. Check that Home Assistant can reach the console at the configured address and that the local username and password work. If Home Assistant prompts you to reauthenticate after a password change, enter the new password in that flow.
- **No alarms found**. Check that the console has alarm rules and that their names match the configured prefix. Clear the prefix to include all alarms, then run **Refresh alarms**. If rules are in **Global Automations**, check the local user's access to the UniFi OS alarm API.
- **Global vs. Local Automations**. UniFi Protect 7.4 with UniFi OS 6.1 migrates alarm rules to **Global Automations**. UniFi OS assigns the migrated rules new IDs, so check Home Assistant automations and dashboards for references to the old switches. Per-alarm notification switches derived from Local rules are available only in **Local Automations**, where the integration also appends *(Disabled)* to the rule name when it disables an alarm.

<a name="debugging"></a>
## Debugging

Start with **Download diagnostics** from the integration's menu in Home Assistant. Diagnostics redact the console host and login credentials. They also redact sensitive fields such as URLs, user IDs, and device IDs in Local alarm details, and omit raw Global alarm details. Alarm and notification names and IDs can still appear, so review the file before sharing it.

To capture debug logs, add these logger levels to `configuration.yaml`, restart Home Assistant, and reproduce the issue.

```yaml
logger:
  logs:
    uiprotectalarms: debug
    pyuiprotectalarms: debug
    custom_components.uiprotectalarms: debug
```

<a name="todo"></a>
## Future Ideas
* Figure out how to have the integration image work. I don't want to put it in the same domain as the real UniFi Protect integration.
