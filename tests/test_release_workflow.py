"""Verify the release workflow's branch, validation, and publishing rules."""

from pathlib import Path

import yaml


WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
MAIN_ONLY = "github.ref == 'refs/heads/main'"


def load_workflow(name):
    """Load workflow keys without treating GitHub's `on` key as a boolean."""
    return yaml.load((WORKFLOWS / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def test_release_requires_main_and_all_validations():
    """Require every validation to pass before a release from main."""
    jobs = load_workflow("release.yaml")["jobs"]
    validations = {
        "test": "common-tests.yaml",
        "hassfest": "hassfest.yaml",
        "hacs": "hacs_validate.yaml",
    }

    assert jobs["release"]["if"] == MAIN_ONLY
    assert set(jobs["release"]["needs"]) == validations.keys()
    for job, workflow in validations.items():
        assert jobs[job]["if"] == MAIN_ONLY
        assert jobs[job]["uses"] == f"./.github/workflows/{workflow}"
        assert "workflow_call" in load_workflow(workflow)["on"]


def test_release_pushes_main_and_tag_atomically_and_generates_notes():
    """Check both push attempts and the release configuration."""
    steps = load_workflow("release.yaml")["jobs"]["release"]["steps"]
    push = next(step for step in steps if step.get("name") == "Push version bump")
    expected_push = 'git push --atomic origin "HEAD:refs/heads/main" "refs/tags/v$VERSION"'
    assert [line.strip() for line in push["run"].splitlines() if "git push" in line] == [
        f"if ! {expected_push}; then",
        expected_push,
    ]

    publish = next(step for step in steps if step.get("name") == "Create GitHub Release")
    assert publish["with"]["generate_release_notes"] == "true"
    assert publish["with"]["tag_name"] == "v${{ steps.bump.outputs.version }}"
