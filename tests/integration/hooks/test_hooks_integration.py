"""Integration: hooks.json contract, the real CLI entry point and Claude Code's validator."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import cli
from pragmatic_arch.hooks import runtime, state

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "pragmatic-arch"
HOOKS_JSON = PLUGIN / "hooks" / "hooks.json"
COMMAND = re.compile(r'^sh "\$\{CLAUDE_PLUGIN_ROOT\}/scripts/pa" hook ([a-z-]+)(?: ([a-z-]+))?$')
MakeRepo = Callable[..., Path]


@pytest.fixture(scope="module")
def hooks() -> dict:
    return json.loads(HOOKS_JSON.read_text(encoding="utf-8"))


def _handlers(hooks: dict) -> list[tuple[str, str | None, dict]]:
    return [
        (event, group.get("matcher"), handler)
        for event, groups in hooks["hooks"].items()
        for group in groups
        for handler in group["hooks"]
    ]


def test_hooks_json_registers_exactly_the_spec_events(hooks: dict) -> None:
    assert set(hooks) == {"description", "hooks"}
    assert set(hooks["hooks"]) == {
        "SessionStart",
        "UserPromptSubmit",
        "PreToolUse",
        "PostToolUse",
        "Stop",
    }
    matchers = {(e, m) for e, m, _ in _handlers(hooks)}
    assert matchers == {
        ("SessionStart", "startup|clear|compact"),
        ("UserPromptSubmit", None),
        ("PreToolUse", "Write|Edit|MultiEdit"),
        ("PreToolUse", "Bash"),
        ("PostToolUse", "Write|Edit|MultiEdit"),
        ("Stop", None),
    }


def test_every_handler_is_a_fail_open_shell_command_to_a_known_event(hooks: dict) -> None:
    expected_event = {
        ("SessionStart", "startup|clear|compact"): "session-start",
        ("UserPromptSubmit", None): "user-prompt",
        ("PreToolUse", "Write|Edit|MultiEdit"): "pre-write",
        ("PreToolUse", "Bash"): "pre-bash",
        ("PostToolUse", "Write|Edit|MultiEdit"): "post-write",
        ("Stop", None): "stop",
    }
    for event, matcher, handler in _handlers(hooks):
        assert handler["type"] == "command"
        assert handler["onFailure"] == "continue"
        assert "args" not in handler
        assert "user_config" not in handler["command"]
        match = COMMAND.match(handler["command"])
        assert match, handler["command"]
        assert match.group(1) == expected_event[(event, matcher)]
        assert match.group(1) in runtime.EVENTS
        assert handler["timeout"] == (10 if event == "SessionStart" else 5)


def test_pre_bash_starts_python_only_for_the_guarded_commands(hooks: dict) -> None:
    bash = [h for e, m, h in _handlers(hooks) if m == "Bash"]
    assert [h["if"] for h in bash] == [
        "Bash(git add *)",
        "Bash(curl *)",
        "Bash(wget *)",
        "Bash(terraform *)",
        "Bash(pip *)",
    ]
    commands = [h["command"] for h in bash]
    assert len(set(commands)) == len(commands), "identical handlers could be deduplicated"
    assert all("if" not in h for e, m, h in _handlers(hooks) if m != "Bash")


def _main(argv: list[str], payload: dict, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode())))
    out = io.StringIO()
    assert cli.main(argv, stdout=out) == 0
    return out.getvalue()


def test_cli_main_runs_hooks_end_to_end_with_real_config_and_state(
    make_repo: MakeRepo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PRAGMATIC_ARCH_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("PRAGMATIC_ARCH_NOW", "2026-01-15T12:00:00Z")
    root = make_repo({".pragmatic-arch.json": json.dumps({"hooks": {"reminders": True}})})
    base = {"session_id": "cli-1", "cwd": str(root)}
    start = _main(
        ["hook", "session-start"],
        {**base, "hook_event_name": "SessionStart", "source": "startup"},
        monkeypatch,
    )
    assert json.loads(start)["hookSpecificOutput"]["additionalContext"].startswith(
        "pragmatic-arch project facts (from local files):\n- No cached review yet"
    )
    nudge = _main(
        ["hook", "user-prompt"],
        {**base, "hook_event_name": "UserPromptSubmit", "prompt": "should we adopt CQRS?"},
        monkeypatch,
    )
    assert "event sourcing / CQRS" in nudge
    environ = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "data")}
    state.record(environ, "cli-1", [(state.CHANGE, "boundary:src/a.py")], 1_768_478_400.0)
    reminder = _main(
        ["--format", "json", "hook", "stop"],
        {**base, "hook_event_name": "Stop", "stop_hook_active": False},
        monkeypatch,
    )
    assert json.loads(reminder)["systemMessage"].startswith(
        "pragmatic-arch: this session made architecture-relevant changes (module boundaries: "
        "1 file)"
    )


def test_cli_hook_help_documents_the_contract() -> None:
    parser = cli.build_parser((cli.HOOK_MODULE,))
    sub = next(a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction")
    help_text = sub.choices["hook"].format_help()
    for event in runtime.EVENTS:
        assert event in help_text
    assert "Always exits 0" in help_text


@pytest.mark.slow
def test_claude_plugin_validate_accepts_the_plugin() -> None:
    claude = shutil.which("claude")
    if claude is None or not (PLUGIN / ".claude-plugin" / "plugin.json").exists():
        pytest.skip("claude CLI or plugin manifest not available")
    done = subprocess.run(
        [claude, "plugin", "validate", str(PLUGIN)],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    for event in runtime.EVENTS:
        assert f"hook {event}" in done.stdout
