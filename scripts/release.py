"""Validate version bumps and release provenance using committed files only."""

import argparse
import configparser
import json
import re
import subprocess
import sys

MANIFEST = "custom_components/uiprotectalarms/manifest.json"
CONFIG = ".bumpversion.cfg"
NUMBER = r"(?:0|[1-9][0-9]*)"
SEMVER = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}")


def git(*args):
    return subprocess.check_output(["git", *args])


def version_at(ref):
    manifest = json.loads(git("show", f"{ref}:{MANIFEST}"))
    version = manifest.get("version")
    if manifest.get("domain") != "uiprotectalarms" or not isinstance(version, str) or not SEMVER.fullmatch(version):
        raise ValueError("Expected a uiprotectalarms manifest with a major.minor.patch version")
    config = configparser.ConfigParser()
    config.read_string(git("show", f"{ref}:{CONFIG}").decode())
    if config["bumpversion"]["current_version"] != version:
        raise ValueError("Manifest and bumpversion versions disagree")
    return version


def version_only(base):
    """Return the new version for an exact bump, or an empty string for full CI."""
    new = version_at("HEAD")
    if not base:
        return ""
    paths = git("diff", "--no-renames", "--name-only", "-z", base, "HEAD", "--").split(b"\0")
    # --summary catches mode changes, additions and deletions.
    if paths != [CONFIG.encode(), MANIFEST.encode(), b""] or git("diff", "--summary", base, "HEAD", "--"):
        return ""

    old = version_at(base)
    major, minor, patch = map(int, old.split("."))
    if new not in (f"{major + 1}.0.0", f"{major}.{minor + 1}.0", f"{major}.{minor}.{patch + 1}"):
        return ""

    for path, field in ((MANIFEST, '"version": "{}"'), (CONFIG, "current_version = {}")):
        original = git("show", f"{base}:{path}")
        expected = original.replace(field.format(old).encode(), field.format(new).encode(), 1)
        if git("show", f"HEAD:{path}") != expected:
            return ""
    return new


def verify_release(repository, sha, tag, pulls):
    version = version_at("HEAD")
    if git("rev-parse", "HEAD").decode().strip() != sha or tag != f"v{version}":
        raise ValueError("Checkout or tag does not match the release")
    if not any(
        pr["merged_at"]
        and pr["merge_commit_sha"] == sha
        and pr["base"]["ref"] == "main"
        and pr["head"]["repo"]
        and pr["head"]["repo"]["full_name"] == repository
        and pr["head"]["ref"] == f"release/{version}"
        for pr in pulls
    ):
        raise ValueError("Expected the exact merge of a release PR from this repository into main")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    classify = commands.add_parser("classify")
    classify.add_argument("base")
    verify = commands.add_parser("verify")
    verify.add_argument("repository")
    verify.add_argument("sha")
    verify.add_argument("tag")
    args = parser.parse_args()
    if args.command == "classify":
        print(version_only(args.base))
    else:
        verify_release(args.repository, args.sha, args.tag, json.load(sys.stdin))
