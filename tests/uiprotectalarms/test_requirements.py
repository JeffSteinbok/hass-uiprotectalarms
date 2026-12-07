"""Check the integration's Home Assistant and local CI dependencies."""

import json
from pathlib import Path
import re

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "custom_components" / "uiprotectalarms" / "manifest.json"
CORE_PACKAGES = {"pyjwt", "requests", "urllib3", "voluptuous", "yarl"}


def requirement_names(requirements):
    """Extract package names from requirement declarations."""
    return {
        match.group().lower()
        for requirement in requirements
        if (match := re.match(r"[a-zA-Z0-9_.-]+", requirement.strip()))
    }


def test_manifest_leaves_core_dependencies_to_home_assistant():
    """Hassfest forbids custom integrations from redeclaring core dependencies."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert CORE_PACKAGES.isdisjoint(requirement_names(manifest.get("requirements", [])))


def test_local_ci_declares_direct_dependencies():
    """Declare the third-party packages imported by the integration for local CI."""
    requirements = (REPO / "requirements.txt").read_text(encoding="utf-8").splitlines()
    names = requirement_names(requirements)
    assert CORE_PACKAGES <= names
    assert "strenum" not in names
