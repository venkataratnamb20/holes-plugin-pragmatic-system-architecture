"""Shared helpers for the plugin structure and health tests (imported via conftest)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "plugins" / "pragmatic-arch"
PACKAGE = PLUGIN / "scripts" / "pragmatic_arch"
EXAMPLES = REPO / "examples"
GROUND_TRUTH = REPO / "evals" / "ground_truth"
NOW = "2026-07-10T00:00:00Z"
_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def frontmatter(path: Path) -> Mapping[str, object]:
    """Parse the YAML frontmatter of a markdown component.

    Args:
        path: Markdown file.

    Returns:
        The frontmatter mapping (empty when there is none).
    """
    found = _FRONTMATTER.match(path.read_text(encoding="utf-8"))
    if not found:
        return {}
    data = yaml.safe_load(found.group(1))
    return data if isinstance(data, dict) else {}


def skill_files() -> list[Path]:
    return sorted((PLUGIN / "skills").glob("*/SKILL.md"))


def command_files() -> list[Path]:
    return sorted((PLUGIN / "commands").glob("*.md"))


def agent_files() -> list[Path]:
    return sorted((PLUGIN / "agents").glob("*.md"))


def plugin_markdown() -> list[Path]:
    return sorted(p for p in PLUGIN.rglob("*.md") if "__pycache__" not in p.parts)


def secret_values() -> list[str]:
    """Return every planted secret value recorded in the answer keys."""
    values = set()
    for path in sorted(GROUND_TRUTH.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for item in data.get("findings", []) or []:
            if item.get("secret_value"):
                values.add(str(item["secret_value"]))
    return sorted(values)
