"""Frontmatter rules for skills, commands and agents (SPEC-v1.1 §A, R4 §4)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pa_plugin_helpers import agent_files, command_files, frontmatter, skill_files

USER_ONLY_SKILLS = frozenset({"kata"})
MODEL_INVOCABLE_COMMANDS = frozenset({"review"})
SKILL_DESCRIPTION_MAX = 350
AGENT_DESCRIPTION_MAX = 250
DESCRIPTION_BUDGET = 6_000
FORBIDDEN_AGENT_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})


def _tools(value: object) -> set[str]:
    if isinstance(value, str):
        return {t.strip() for t in value.split(",") if t.strip()}
    if isinstance(value, list):
        return {str(t).strip() for t in value}
    return set()


def test_components_exist() -> None:
    assert len(skill_files()) == 18
    assert len(command_files()) == 16
    assert len(agent_files()) == 7


@pytest.mark.parametrize("path", skill_files(), ids=lambda p: p.parent.name)
def test_skill_frontmatter(path: Path) -> None:
    fm = frontmatter(path)
    name = path.parent.name
    assert fm.get("name") == name, "name must equal the directory name"
    desc = str(fm.get("description", ""))
    assert desc, "description is required"
    assert len(desc) <= SKILL_DESCRIPTION_MAX, f"description has {len(desc)} chars"
    if name in USER_ONLY_SKILLS:
        assert fm.get("disable-model-invocation") is True
        assert fm.get("user-invocable", True) is not False
    else:
        assert fm.get("user-invocable") is False
        assert fm.get("disable-model-invocation") is not True
        assert desc.startswith("Use when"), "model-invocable descriptions are trigger-first"


@pytest.mark.parametrize("path", command_files(), ids=lambda p: p.stem)
def test_command_frontmatter(path: Path) -> None:
    fm = frontmatter(path)
    assert fm.get("description"), "description is required"
    if path.stem in MODEL_INVOCABLE_COMMANDS:
        assert fm.get("disable-model-invocation") is not True
    else:
        assert fm.get("disable-model-invocation") is True
    tools = _tools(fm.get("allowed-tools"))
    assert "Bash" not in tools, "pre-approve a Bash(...) prefix, never bare Bash"


@pytest.mark.parametrize("path", agent_files(), ids=lambda p: p.stem)
def test_agent_frontmatter(path: Path) -> None:
    fm = frontmatter(path)
    assert fm.get("name") == path.stem
    desc = str(fm.get("description", ""))
    assert desc
    assert len(desc) <= AGENT_DESCRIPTION_MAX, f"description has {len(desc)} chars"
    tools = _tools(fm.get("tools"))
    assert tools, "agents must list their tools explicitly"
    assert not tools & FORBIDDEN_AGENT_TOOLS, "reviewer agents are read-only"
    assert fm.get("model") == "inherit"


def model_visible_descriptions() -> dict[str, str]:
    out = {}
    for path in skill_files():
        fm = frontmatter(path)
        if fm.get("disable-model-invocation") is not True:
            out[f"skill:{path.parent.name}"] = str(fm.get("description", ""))
    for path in command_files():
        fm = frontmatter(path)
        if fm.get("disable-model-invocation") is not True:
            out[f"command:{path.stem}"] = str(fm.get("description", ""))
    for path in agent_files():
        out[f"agent:{path.stem}"] = str(frontmatter(path).get("description", ""))
    return out


def test_total_model_visible_description_budget() -> None:
    descriptions = model_visible_descriptions()
    total = sum(len(d) for d in descriptions.values())
    largest = sorted(descriptions.items(), key=lambda kv: -len(kv[1]))[:5]
    assert total <= DESCRIPTION_BUDGET, (
        f"{total} chars > {DESCRIPTION_BUDGET}; largest: "
        + ", ".join(f"{k}={len(v)}" for k, v in largest)
    )
