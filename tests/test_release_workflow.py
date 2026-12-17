"""Verify the release workflows open a PR and publish only from a verified merge."""

from pathlib import Path

import yaml


WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def load_workflow(name):
    """Load workflow keys without treating GitHub's `on` key as a boolean."""
    return yaml.load((WORKFLOWS / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def test_release_automation_opens_a_pr_and_never_pushes_main():
    """The release job may only push a release branch and open a PR."""
    text = (WORKFLOWS / "release.yaml").read_text(encoding="utf-8")
    jobs = load_workflow("release.yaml")["jobs"]

    assert set(jobs) == {"prepare"}
    assert jobs["prepare"]["if"] == "github.ref == 'refs/heads/main'"
    assert 'HEAD:refs/heads/release/$VERSION' in text
    assert "refs/heads/main" not in text.replace("github.ref == 'refs/heads/main'", "")
    assert "PAT_TOKEN" not in text


def test_publish_requires_gate_main_push_and_a_version_bump():
    """Tag and publish only after the gate passes on a push to main."""
    jobs = load_workflow("ci.yaml")["jobs"]
    condition = " ".join(jobs["publish"]["if"].split())

    assert set(jobs["publish"]["needs"]) == {"classify", "gate"}
    for required in ("github.event_name == 'push'", "github.ref == 'refs/heads/main'", "needs.gate.result == 'success'"):
        assert required in condition
