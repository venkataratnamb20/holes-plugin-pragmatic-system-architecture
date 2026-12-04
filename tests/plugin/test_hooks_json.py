"""``hooks/hooks.json`` shape (SPEC-v1.1 §C.1): launcher, timeouts, fail-open everywhere."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shlex
from collections.abc import Iterator, Mapping

from pa_plugin_helpers import PLUGIN

from pragmatic_arch.cli import HOOK_MODULE, build_parser
from pragmatic_arch.hooks.runtime import EVENTS

HOOKS = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
COMMAND = re.compile(r'^sh "\$\{CLAUDE_PLUGIN_ROOT\}/scripts/pa" hook ([a-z-]+)( [a-z0-9-]+)?$')
KNOWN_EVENTS = {
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "SubagentStop",
    "SessionEnd",
    "Notification",
    "PreCompact",
}
EXPECTED_HANDLERS = {
    "SessionStart": {"session-start"},
    "UserPromptSubmit": {"user-prompt"},
    "PreToolUse": {"pre-write", "pre-bash"},
    "PostToolUse": {"post-write"},
    "Stop": {"stop"},
}


def handlers() -> Iterator[tuple[str, Mapping[str, object], Mapping[str, object]]]:
    for event, groups in HOOKS["hooks"].items():
        for group in groups:
            for handler in group["hooks"]:
                yield event, group, handler


def test_top_level_shape() -> None:
    assert set(HOOKS) <= {"description", "hooks"}
    assert isinstance(HOOKS["hooks"], dict)
    assert set(HOOKS["hooks"]) <= KNOWN_EVENTS


def test_every_handler_fails_open_with_a_timeout() -> None:
    for event, _group, handler in handlers():
        assert handler.get("type") == "command"
        assert handler.get("onFailure") == "continue", (event, handler)
        expected = 10 if event == "SessionStart" else 5
        assert handler.get("timeout") == expected, (event, handler)


def test_commands_use_the_quoted_launcher_and_parse() -> None:
    parser = build_parser((HOOK_MODULE,))
    seen: dict[str, set[str]] = {}
    for event, _group, handler in handlers():
        command = str(handler["command"])
        found = COMMAND.match(command)
        assert found, command
        assert found.group(1) in EVENTS
        seen.setdefault(event, set()).add(found.group(1))
        argv = shlex.split(command)[2:]
        with contextlib.redirect_stderr(io.StringIO()):
            args = parser.parse_args(argv)
        assert args.event == found.group(1)
    assert seen == EXPECTED_HANDLERS


def test_matchers() -> None:
    assert HOOKS["hooks"]["SessionStart"][0]["matcher"] == "startup|clear|compact"
    writes = [g for g in HOOKS["hooks"]["PreToolUse"] if g.get("matcher") == "Write|Edit|MultiEdit"]
    assert len(writes) == 1
    post = HOOKS["hooks"]["PostToolUse"]
    assert [g["matcher"] for g in post] == ["Write|Edit|MultiEdit"]


def test_pre_bash_sees_every_bash_command() -> None:
    # `if` filters only match command prefixes, so `cd x && git add .env`, `sudo git add`,
    # `bash -c ...` or `python -m pip` slipped past them; the guard pre-filters instead.
    bash = [g for g in HOOKS["hooks"]["PreToolUse"] if g.get("matcher") == "Bash"]
    assert len(bash) == 1
    (handler,) = bash[0]["hooks"]
    assert "if" not in handler
    assert handler["command"].endswith("hook pre-bash")
