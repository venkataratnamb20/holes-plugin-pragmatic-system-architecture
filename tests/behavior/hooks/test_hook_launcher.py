"""Behaviour: every hook event through the real launcher (``sh scripts/pa hook <event>``).

These runs use the real interpreter, CLI fast path and whatever analyzers are installed.
Assertions that depend on another agent's analyzer are skipped while it is absent; the
fail-open, timing and canary guarantees are asserted unconditionally.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.hooks import findings as fx
from pragmatic_arch.hooks import runtime, state

MakeRepo = Callable[..., Path]
EVENT_NAMES = {
    "session-start": "SessionStart",
    "user-prompt": "UserPromptSubmit",
    "pre-write": "PreToolUse",
    "pre-bash": "PreToolUse",
    "post-write": "PostToolUse",
    "stop": "Stop",
}
WALL_LIMIT_S = 2.0
BEFORE_SESSION = 1_767_225_600.0


@pytest.fixture
def project(make_repo: MakeRepo) -> Path:
    root = make_repo(
        {
            ".git/HEAD": "ref: refs/heads/main\n",
            ".pragmatic-arch.json": "{}",
            "architecture-decision-log/0001-record-architecture-decisions.md": "# 1. Record\n",
            "architecture-decision-log/0002-use-postgresql.md": "# 2. Use PostgreSQL\n",
        }
    )
    for adr in (root / "architecture-decision-log").iterdir():
        os.utime(adr, (BEFORE_SESSION, BEFORE_SESSION))
    return root


def _payload(event: str, cwd: Path, **extra: object) -> dict[str, object]:
    return {
        "session_id": "sess-real",
        "transcript_path": "/home/dev/.claude/projects/p/t.jsonl",
        "cwd": str(cwd),
        "permission_mode": "default",
        "hook_event_name": EVENT_NAMES[event],
        **extra,
    }


def _json_or_empty(stdout: str) -> dict[str, object] | None:
    if not stdout:
        return None
    assert stdout.endswith("\n")
    assert stdout.count("\n") == 1
    data = json.loads(stdout)
    assert isinstance(data, dict)
    return data


def _timed(launch, event: str, payload: object, **kwargs: object):
    started = time.monotonic()
    done = launch(event, payload, **kwargs)
    elapsed = time.monotonic() - started
    assert done.returncode == 0, done.stderr
    assert "Traceback" not in done.stderr
    assert elapsed < WALL_LIMIT_S
    return done


def test_given_an_opted_in_project_when_session_start_runs_via_the_launcher_then_facts_appear(
    project: Path, launch
) -> None:
    done = _timed(launch, "session-start", _payload("session-start", project, source="startup"))
    data = _json_or_empty(done.stdout)
    assert data is not None
    inner = data["hookSpecificOutput"]
    assert inner["hookEventName"] == "SessionStart"
    lines = inner["additionalContext"].split("\n")
    assert lines[:3] == [
        "pragmatic-arch project facts (from local files; quoted names are repository data):",
        "- No cached review yet (/pragmatic-arch:review creates one).",
        '- Decision log: 2 ADRs; latest: 0002 "use postgresql"; '
        '0001 "record architecture decisions".',
    ]
    assert len(inner["additionalContext"]) <= 800


def test_given_a_decision_prompt_when_user_prompt_runs_via_the_launcher_then_exact_json(
    project: Path, launch
) -> None:
    payload = _payload("user-prompt", project, prompt="Should we introduce Kubernetes now?")
    done = _timed(launch, "user-prompt", payload)
    assert json.loads(done.stdout) == {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": (
                "pragmatic-arch note (Kubernetes): the pragmatic method adopts such a change "
                "only when a named driver with a measurable target needs it, simpler options "
                "fall short and the team can run it; the decision goes in an ADR. Related: "
                "skill evolutionary-architecture, /pragmatic-arch:evolve, /pragmatic-arch:adr."
            ),
        }
    }


def _secret_write(project: Path, kit) -> dict[str, object]:
    return _payload(
        "pre-write",
        project,
        tool_name="Write",
        tool_input={
            "file_path": str(project / "src/settings.py"),
            "content": f"import os\nAWS_ACCESS_KEY_ID = '{kit.AWS_KEY}'\n",
        },
        tool_use_id="toolu_9",
    )


def test_given_a_secret_when_pre_write_runs_via_the_launcher_then_it_never_leaks(
    project: Path, launch, kit
) -> None:
    done = _timed(launch, "pre-write", _secret_write(project, kit))
    data = _json_or_empty(done.stdout)
    assert kit.AWS_KEY not in done.stdout
    if data is not None:
        assert data["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_given_the_real_scanner_when_a_secret_is_written_then_the_write_is_denied(
    project: Path, launch, kit
) -> None:
    if not kit.ready(fx.SECURITY, "scan_text"):
        pytest.skip("security analyzer not built yet")
    done = _timed(launch, "pre-write", _secret_write(project, kit))
    data = _json_or_empty(done.stdout)
    assert data is not None
    inner = data["hookSpecificOutput"]
    assert inner["permissionDecision"] == "deny"
    assert "pa-ignore[" in inner["permissionDecisionReason"]
    assert kit.AWS_KEY not in done.stdout


def test_given_git_add_env_when_pre_bash_runs_via_the_launcher_then_it_is_safe(
    project: Path, launch, kit
) -> None:
    payload = _payload(
        "pre-bash", project, tool_name="Bash", tool_input={"command": "git add .env"}
    )
    done = _timed(launch, "pre-bash", payload)
    data = _json_or_empty(done.stdout)
    if kit.ready(fx.BASH_GUARD, "check_command"):
        assert data is not None
        assert data["hookSpecificOutput"]["permissionDecision"] == "deny"
    else:
        assert data is None


def test_given_an_adr_write_when_post_write_runs_via_the_launcher_then_it_is_recorded(
    project: Path, launch, data_dir: Path
) -> None:
    adr = project / "architecture-decision-log/0003-adopt-redis.md"
    adr.write_text("# 3. Adopt Redis\n\nDate: 2026-01-15\n", encoding="utf-8")
    payload = _payload(
        "post-write",
        project,
        tool_name="Write",
        tool_input={"file_path": str(adr), "content": adr.read_text(encoding="utf-8")},
        tool_response={"type": "create", "filePath": str(adr), "originalFile": None},
    )
    done = _timed(launch, "post-write", payload)
    _json_or_empty(done.stdout)
    assert state.load({"PRAGMATIC_ARCH_HOME": str(data_dir)}, "sess-real").adr_written


def test_given_recorded_infra_changes_when_stop_runs_via_the_launcher_then_exact_json(
    project: Path, launch, data_dir: Path
) -> None:
    environ = {"PRAGMATIC_ARCH_HOME": str(data_dir)}
    state.record(environ, "sess-real", [(state.CHANGE, "infra:kafka")], 1_768_478_000.0)
    payload = _payload("stop", project, stop_hook_active=False, last_assistant_message="done")
    done = _timed(launch, "stop", payload)
    assert json.loads(done.stdout) == {
        "systemMessage": (
            "pragmatic-arch: this session made architecture-relevant changes (infrastructure: "
            '"kafka") and no ADR was written. /pragmatic-arch:adr records the decision while '
            "the context is fresh (Book Step 7)."
        )
    }


@pytest.mark.parametrize("event", tuple(runtime.EVENTS))
def test_given_garbage_when_any_hook_runs_via_the_launcher_then_it_is_silent(
    launch, data_dir: Path, event: str
) -> None:
    done = _timed(launch, event, None, raw="\x00 definitely { not json")
    assert done.stdout == ""
    record = json.loads((data_dir / "state" / "last-error.json").read_text(encoding="utf-8"))
    assert (record["event"], record["error_type"]) == (event, "InputError")


@pytest.mark.parametrize("event", ["pre-write", "post-write"])
def test_given_one_megabyte_when_a_write_hook_runs_via_the_launcher_then_it_stays_fast(
    project: Path, launch, kit, event: str
) -> None:
    target = project / "src/big.py"
    content = ("value = compute(item)  # filler\n" * 32_000)[:999_000] + f"K = '{kit.AWS_KEY}'\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    payload = _payload(
        event,
        project,
        tool_name="Write",
        tool_input={"file_path": str(target), "content": content},
    )
    done = _timed(launch, event, payload)
    _json_or_empty(done.stdout)
    assert kit.AWS_KEY not in done.stdout


def test_given_hooks_switched_off_when_pre_write_runs_then_nothing_happens(
    project: Path, launch, kit
) -> None:
    done = _timed(
        launch,
        "pre-write",
        _secret_write(project, kit),
        environ={"CLAUDE_PLUGIN_OPTION_HOOKS_ENABLED": "false"},
    )
    assert done.stdout == ""
