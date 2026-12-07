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


@pytest.mark.parametrize(
    ("language", "alarm_suffix", "email_suffix"),
    [("en", "Enabled", "Email"), ("de", "aktiviert", "E-Mail")],
)
def test_switch_names_use_translations(language, alarm_suffix, email_suffix):
    """Home Assistant formats translated switch names using the names from Protect."""
    translations = json.loads(
        (INTEGRATION / "translations" / f"{language}.json").read_text(encoding="utf-8")
    )
    platform_data = SimpleNamespace(
        platform_name=DOMAIN,
        domain="switch",
        component_translations={},
        platform_translations={
            f"component.{DOMAIN}.entity.switch.{key}.name": strings["name"]
            for key, strings in translations["entity"]["switch"].items()
        },
    )
    alarm = SimpleNamespace(id="alarm", name="Front door (Disabled)")
    notification = SimpleNamespace(id="notification", name="Motion")
    switches = get_entries({alarm.id: alarm}) + get_notification_entries(
        {notification.id: notification}
    )
    for switch in switches:
        switch.platform_data = platform_data
    assert {switch.unique_id: switch.name for switch in switches} == {
        "alarm-Enabled": f"Front door {alarm_suffix}",
        "notification-push": "Motion Push",
        "notification-email": f"Motion {email_suffix}",
    }
