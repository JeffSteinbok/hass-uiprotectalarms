"""Exercise the strings exposed by Home Assistant for the integration."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from custom_components.uiprotectalarms.config_flow import DATA_SCHEMA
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


def test_refresh_action_translation(translations):
    """The action registered in Home Assistant has display text in each locale."""
    service_definitions = yaml.safe_load((INTEGRATION / "services.yaml").read_text(encoding="utf-8"))
    assert SERVICE_REFRESH_ALARMS in service_definitions
    action = translations["services"][SERVICE_REFRESH_ALARMS]
    assert action["name"].strip()
    assert action["description"].strip()


def test_config_and_options_translations(translations):
    """Setup and reconfiguration labels match their shared schema."""
    schema_fields = {field.schema for field in DATA_SCHEMA.schema}
    for step in ("user", "reconfigure"):
        form = translations["config"]["step"][step]
        assert set(form["data"]) == schema_fields
        assert form["data_description"]["host"].strip()
    assert translations["config"]["error"]["cannot_connect"].strip()
    options = translations["options"]["step"]["init"]
    assert set(options["data_description"]) == set(options["data"])
    assert all(description.strip() for description in options["data_description"].values())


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
