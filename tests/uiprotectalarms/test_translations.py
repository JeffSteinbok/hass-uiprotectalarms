"""Exercise the strings exposed by Home Assistant for the integration."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import yaml

from custom_components.uiprotectalarms.config_flow import (
    OptionsFlowHandler,
    UiprotectalarmsFlowHandler,
)
from custom_components.uiprotectalarms.const import DOMAIN, SERVICE_REFRESH_ALARMS
from custom_components.uiprotectalarms.notification_switch import get_notification_entries
from custom_components.uiprotectalarms.switch import get_entries

INTEGRATION = Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN


@pytest.fixture(params=("en", "de"))
def translations(request):
    """Load the locale from the custom integration's runtime translations."""
    return json.loads(
        (INTEGRATION / "translations" / f"{request.param}.json").read_text(encoding="utf-8")
    )


def test_action_translations(translations):
    """Every service definition has a name and description in each shipped locale."""
    service_definitions = yaml.safe_load((INTEGRATION / "services.yaml").read_text(encoding="utf-8"))
    assert SERVICE_REFRESH_ALARMS in service_definitions
    actions = translations["services"]
    assert actions.keys() == service_definitions.keys()
    for service in service_definitions:
        assert actions[service]["name"].strip(), service
        assert actions[service]["description"].strip(), service


@pytest.mark.parametrize(
    ("category", "step"),
    [("config", "user"), ("config", "reconfigure"), ("config", "reauth_confirm"), ("options", "init")],
)
def test_form_translations(translations, category, step):
    """Match labels and help text to the fields returned by each flow."""
    entry = SimpleNamespace(
        data={"host": "protect.example", "username": "test-user"},
        options={},
        title="Protect",
    )
    flow = OptionsFlowHandler() if category == "options" else UiprotectalarmsFlowHandler()
    flow.handler = "test-entry" if category == "options" else DOMAIN
    source = "reauth" if step == "reauth_confirm" else step
    flow.context = {"source": source, "entry_id": "test-entry"}
    flow.hass = MagicMock()
    flow.hass.config_entries.async_entries.return_value = []
    flow.hass.config_entries.async_get_known_entry.return_value = entry
    result = asyncio.run(getattr(flow, f"async_step_{step}")())
    schema_fields = {field.schema for field in result["data_schema"].schema}
    form = translations[category]["step"][result["step_id"]]
    assert set(form["data"]) == schema_fields
    assert all(label.strip() for label in form["data"].values())
    descriptions = form.get("data_description", {})
    assert descriptions.keys() <= schema_fields
    if "host" in schema_fields:
        assert descriptions["host"].strip()
    if category == "options":
        assert descriptions.keys() == schema_fields
        assert all(description.strip() for description in descriptions.values())


def test_cannot_connect_translation(translations):
    """Keep the connection failure message available in each locale."""
    assert translations["config"]["error"]["cannot_connect"].strip()


def test_switch_names_keep_existing_format():
    """Keep the names and naming mode used by existing switch registry entries."""
    alarm = SimpleNamespace(id="alarm", name="Front door (Disabled)")
    notification = SimpleNamespace(id="notification", name="Motion")
    switches = get_entries({alarm.id: alarm}) + get_notification_entries(
        {notification.id: notification}
    )

    assert {switch.unique_id: switch.name for switch in switches} == {
        "alarm-Enabled": "Front door Enabled",
        "notification-push": "Motion Push",
        "notification-email": "Motion Email",
    }
    # Home Assistant prefixes the device name when this flag is enabled.
    assert all(not switch.has_entity_name for switch in switches)
