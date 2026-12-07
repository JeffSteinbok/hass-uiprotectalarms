"""Check the dependencies installed by Home Assistant and local CI."""

import json
from pathlib import Path

from packaging.requirements import Requirement

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "custom_components" / "uiprotectalarms" / "manifest.json"


def test_runtime_dependencies_are_declared():
    """Declare the third-party packages the integration imports directly."""
    requirements = json.loads(MANIFEST.read_text(encoding="utf-8"))["requirements"]
    package_names = {Requirement(requirement).name.lower() for requirement in requirements}

    assert {"pyjwt", "requests", "urllib3", "voluptuous", "yarl"} <= package_names


def test_local_ci_installs_runtime_requirements():
    """Use the same runtime dependency constraints in local CI."""
    requirements = json.loads(MANIFEST.read_text(encoding="utf-8"))["requirements"]
    local_requirements = (REPO / "requirements.txt").read_text(encoding="utf-8").splitlines()

    assert set(requirements) <= set(local_requirements)
    assert "strenum" not in local_requirements
