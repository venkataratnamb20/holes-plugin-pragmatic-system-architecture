"""One version everywhere (SPEC-v1.1 §F): plugin.json is the source of truth."""

from __future__ import annotations

import json
import re

from pa_plugin_helpers import PLUGIN, REPO

from pragmatic_arch import __version__

PLUGIN_JSON = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
MARKETPLACE = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def changelog_top() -> str:
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    for heading in re.findall(r"^## \[([^\]]+)\]", text, re.M):
        if heading.lower() != "unreleased":
            return heading
    raise AssertionError("CHANGELOG.md has no released version heading")


def test_plugin_json_version_is_semver() -> None:
    assert SEMVER.match(PLUGIN_JSON["version"])


def test_versions_agree() -> None:
    # tomllib is 3.11+; the [project] version line is enough (CI also runs 3.10).
    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    project = pyproject.split("[project]", 1)[1].split("\n[", 1)[0]
    found = re.search(r'^version\s*=\s*"([^"]+)"', project, re.M)
    assert found, "pyproject.toml [project] has no version"
    versions = {
        "plugin.json": PLUGIN_JSON["version"],
        "pyproject.toml": found.group(1),
        "__version__": __version__,
        "CHANGELOG.md": changelog_top(),
    }
    assert len(set(versions.values())) == 1, versions


def test_marketplace_entry_has_no_version_and_matching_name() -> None:
    entries = [p for p in MARKETPLACE["plugins"] if p.get("name") == PLUGIN_JSON["name"]]
    assert len(entries) == 1
    assert "version" not in entries[0], "version lives in plugin.json only"
