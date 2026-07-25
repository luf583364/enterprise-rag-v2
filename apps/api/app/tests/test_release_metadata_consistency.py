from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
SEMVER_PATTERN = r"\d+\.\d+\.\d+"


def test_release_metadata_versions_stay_in_lockstep() -> None:
    api_metadata = tomllib.loads(
        (REPOSITORY_ROOT / "apps/api/pyproject.toml").read_text(encoding="utf-8")
    )
    web_metadata = json.loads(
        (REPOSITORY_ROOT / "apps/web/package.json").read_text(encoding="utf-8")
    )
    web_lock = json.loads(
        (REPOSITORY_ROOT / "apps/web/package-lock.json").read_text(encoding="utf-8")
    )
    readme = (REPOSITORY_ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (REPOSITORY_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

    readme_current = re.search(
        rf"\*\*Current release: `v({SEMVER_PATTERN})`\*\*",
        readme,
    )
    changelog_current = re.search(
        rf"^## \[({SEMVER_PATTERN})\]",
        changelog,
        flags=re.MULTILINE,
    )
    assert readme_current is not None
    assert changelog_current is not None

    expected_version = api_metadata["project"]["version"]
    assert {
        expected_version,
        web_metadata["version"],
        web_lock["version"],
        web_lock["packages"][""]["version"],
        readme_current.group(1),
        changelog_current.group(1),
    } == {expected_version}


def test_readme_history_keeps_every_public_changelog_release() -> None:
    readme = (REPOSITORY_ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (REPOSITORY_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

    readme_versions = set(re.findall(rf"^### v({SEMVER_PATTERN})\b", readme, flags=re.MULTILINE))
    changelog_versions = set(
        re.findall(rf"^## \[({SEMVER_PATTERN})\]", changelog, flags=re.MULTILINE)
    )

    assert changelog_versions <= readme_versions
