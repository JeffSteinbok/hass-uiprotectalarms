"""Check the HACS workflow and the bundled integration icon."""

from pathlib import Path

import yaml
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]


def test_hacs_validation_workflow():
    """Validate integration changes and run a weekly check with read access."""
    workflow_path = ROOT / ".github" / "workflows" / "hacs_validate.yaml"
    # BaseLoader keeps "on" as a string and empty event mappings as empty strings.
    workflow = yaml.load(workflow_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    events = workflow["on"]

    assert "workflow_dispatch" in events
    assert events["pull_request"]["branches"] == ["main"]
    assert events["push"]["branches"] == ["main"]
    schedule, = events["schedule"]
    _, _, day, month, weekday = schedule["cron"].split()
    assert (day, month, weekday) == ("*", "*", "1")
    assert workflow["permissions"] == {"contents": "read"}

    validation, = workflow["jobs"]["hacs"]["steps"]
    assert validation["uses"].startswith("hacs/action@")
    assert validation["with"] == {"category": "integration", "comment": "false"}


def test_hacs_brand_icon():
    """Check that the integration ships a usable PNG at the HACS asset path."""
    icon_path = ROOT / "custom_components" / "uiprotectalarms" / "brand" / "icon.png"

    with Image.open(icon_path) as icon:
        assert icon.format == "PNG"
        assert icon.size == (256, 256)
        icon.verify()
