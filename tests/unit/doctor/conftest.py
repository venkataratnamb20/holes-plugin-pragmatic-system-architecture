"""Fixtures for the doctor tests: a valid fixture plugin tree and deterministic probes."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch import doctor

PLUGIN = "plugins/pragmatic-arch"
HOOK = 'sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" hook'

SKILL = """---
name: alpha
description: "Use when testing the doctor. Runs `pa journey`."
user-invocable: false
---

# Alpha

Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" journey --path .` first.
"""

KATA = """---
name: kata
description: Practise with a kata.
disable-model-invocation: true
---

# Kata
"""

COMMAND = """---
description: "Start the journey."
argument-hint: "[x]"
disable-model-invocation: true
allowed-tools: Read, Grep, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

1. `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Use a modular monolith" --supersedes 2`
"""

REVIEW = """---
description: Review the architecture.
---

Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan all|security --path . --fail-on high`.
"""

AGENT = """---
name: boundary-reviewer
description: Use when reviewing module boundaries. Read-only.
tools: Read, Grep, Glob, Bash
model: inherit
skills:
  - alpha
color: blue
---

Body.
"""


def hooks_json(**overrides: object) -> dict[str, object]:
    """Return a valid hooks.json document, optionally replacing handler fields."""
    handler: dict[str, object] = {
        "type": "command",
        "command": f"{HOOK} session-start",
        "timeout": 10,
        "onFailure": "continue",
    }
    handler.update(overrides)
    return {
        "hooks": {
            "SessionStart": [{"matcher": "startup", "hooks": [handler]}],
            "PreToolUse": [
                {
                    "matcher": "Write",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"{HOOK} pre-write",
                            "timeout": 5,
                            "onFailure": "continue",
                        }
                    ],
                }
            ],
        }
    }


def _files(version: str = "0.1.0") -> dict[str, str]:
    marketplace = {
        "name": "pa-market",
        "owner": {"name": "Owner"},
        "plugins": [{"name": "pragmatic-arch", "source": f"./{PLUGIN}"}],
    }
    manifest = {
        "name": "pragmatic-arch",
        "version": version,
        "description": "Architecture plugin",
        "author": {"name": "Owner"},
    }
    return {
        ".claude-plugin/marketplace.json": json.dumps(marketplace),
        "pyproject.toml": (
            f'[tool.x]\nversion = "9"\n\n[project]\nname = "x"\nversion = "{version}"\n'
        ),
        "CHANGELOG.md": f"# Changelog\n\n## [Unreleased]\n\n## [{version}] - 2026-12-04\n",
        f"{PLUGIN}/.claude-plugin/plugin.json": json.dumps(manifest),
        f"{PLUGIN}/scripts/pragmatic_arch/core/version.py": f'__version__ = "{version}"\n',
        f"{PLUGIN}/skills/alpha/SKILL.md": SKILL,
        f"{PLUGIN}/skills/kata/SKILL.md": KATA,
        f"{PLUGIN}/commands/start.md": COMMAND,
        f"{PLUGIN}/commands/review.md": REVIEW,
        f"{PLUGIN}/agents/boundary-reviewer.md": AGENT,
        f"{PLUGIN}/hooks/hooks.json": json.dumps(hooks_json()),
        f"{PLUGIN}/README.md": 'Install, then `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" <args>`.\n',
    }


@pytest.fixture
def make_plugin(tmp_path: Path) -> Callable[..., Path]:
    """Return a factory writing a valid marketplace + plugin tree; returns the plugin root.

    ``make_plugin({"relative/path": "text" | None})`` overrides (``None`` deletes) files
    relative to the marketplace root.
    """

    def _make(overrides: Mapping[str, str | None] | None = None) -> Path:
        repo = tmp_path / "market"
        files = {**_files(), **(overrides or {})}
        for rel, text in files.items():
            target = repo / rel
            if text is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return repo / PLUGIN

    return _make


def build_fake_parser(warn: Callable[[str], None]) -> argparse.ArgumentParser:
    """Build a small ``pa`` parser that registers every expected top-level command."""
    del warn
    root = argparse.ArgumentParser(prog="pa")
    root.add_argument("--format", choices=("text", "md", "json"))
    root.add_argument("--version", action="version", version="0")
    sub = root.add_subparsers(dest="command")
    for name in doctor.EXPECTED_COMMANDS:
        if name in {"adr", "scan", "hook", "journey", "sla"}:
            continue
        sub.add_parser(name).set_defaults(func=print)
    journey = sub.add_parser("journey")
    journey.add_argument("--path")
    journey.add_argument("--format")
    journey.set_defaults(func=print)
    adr = sub.add_parser("adr")
    adr_sub = adr.add_subparsers()
    new = adr_sub.add_parser("new")
    new.add_argument("title")
    new.add_argument("--supersedes", type=int)
    new.set_defaults(func=print)
    lint = adr_sub.add_parser("lint")
    lint.add_argument("--strict-book", action="store_true")
    lint.add_argument("--pair", nargs=2)
    lint.add_argument("--many", nargs="+")
    lint.set_defaults(func=print)
    scan = sub.add_parser("scan")
    scan.add_argument("analyzers", nargs="*")
    scan.add_argument("--path")
    scan.add_argument("--fail-on", choices=("high", "low"))
    scan.set_defaults(func=print)
    hook = sub.add_parser("hook")
    hook.add_argument("event", choices=("session-start", "pre-write", "stop"))
    hook.add_argument("label", nargs="?")
    hook.set_defaults(func=print)
    sla = sub.add_parser("sla")
    sla_sub = sla.add_subparsers()
    down = sla_sub.add_parser("downtime")
    down.add_argument("--availability", type=float)
    down.add_argument("--convention", choices=("book", "365"))
    down.set_defaults(func=print)
    return root


@pytest.fixture
def fake_parser() -> argparse.ArgumentParser:
    """Return the fake ``pa`` parser."""
    return build_fake_parser(lambda _message: None)


@pytest.fixture
def probes() -> doctor.Probes:
    """Return deterministic probes: python3 3.12 on PATH, sh present, no hook problems."""
    return doctor.Probes(
        which=lambda name: f"/usr/bin/{name}" if name in {"python3", "sh"} else None,
        python_version=lambda _command: (3, 12),
        running_version=(3, 12),
        is_windows=False,
        build_parser=build_fake_parser,
        hook_dry_run=lambda _project, _env: (doctor.HookRun("stop", 0.01),),
        now=lambda: datetime(2026, 12, 4, tzinfo=timezone.utc),
        self_checks=lambda _parser: (),
    )
