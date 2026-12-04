"""Unit tests for the Stop hook (one ADR reminder after architecture-relevant changes)."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.hooks import io as hio
from pragmatic_arch.hooks import state, stop

MakeRepo = Callable[..., Path]


def _stop(cwd: Path | str, session: str = "s1", *, active: bool = False) -> hio.HookInput:
    return hio.HookInput.from_payload(
        {
            "hook_event_name": "Stop",
            "session_id": session,
            "cwd": str(cwd),
            "stop_hook_active": active,
        }
    )


@pytest.fixture
def project(make_repo: MakeRepo) -> Path:
    return make_repo({".pragmatic-arch.json": "{}", "architecture-decision-log/0001-record.md": ""})


def _changes(env: hio.HookEnv, *values: str, session: str = "s1", at: float = 100.0) -> None:
    state.record(dict(env.environ), session, [(state.CHANGE, v) for v in values], at)


def test_reminds_once_with_a_summary_of_the_changes(project: Path, make_env) -> None:
    env = make_env()
    os.utime(project / "architecture-decision-log/0001-record.md", (50.0, 50.0))
    _changes(
        env,
        "infra:redis",
        "infra:kafka",
        "boundary:src/a.py",
        "boundary:src/b.py",
        "migration:db/1.sql",
        "mystery",
    )
    output = stop.handle(_stop(project), env)
    assert json.loads(hio.serialise(output)) == {
        "systemMessage": (
            "pragmatic-arch: this session made architecture-relevant changes (infrastructure: "
            '"redis", "kafka"; module boundaries: 2 files; breaking migrations: 1 file; other: 1) '
            "and no ADR was written. /pragmatic-arch:adr records the decision while the "
            "context is fresh (Book Step 7)."
        )
    }
    assert state.load(dict(env.environ), "s1").stop_reminded
    assert stop.handle(_stop(project), env) is None


def test_no_reminder_when_an_adr_was_written(project: Path, make_env) -> None:
    env = make_env()
    _changes(env, "infra:redis")
    state.record(dict(env.environ), "s1", [(state.ADR, "x")], 101.0)
    assert stop.handle(_stop(project), env) is None


def test_no_reminder_when_an_adr_file_changed_during_the_session(project: Path, make_env) -> None:
    env = make_env()
    _changes(env, "infra:redis", at=100.0)
    os.utime(project / "architecture-decision-log/0001-record.md", (200.0, 200.0))
    assert stop.handle(_stop(project), env) is None


def test_no_reminder_without_changes_or_when_active(project: Path, make_env) -> None:
    env = make_env()
    assert stop.handle(_stop(project), env) is None
    _changes(env, "infra:redis")
    assert stop.handle(_stop(project, active=True), env) is None
    assert stop.handle(hio.HookInput("SessionStart", cwd=str(project)), env) is None


@pytest.mark.parametrize(
    ("config", "environ"),
    [
        ({"hooks": {"reminders": False}}, {}),
        ({}, {"CLAUDE_PLUGIN_OPTION_HOOK_PROFILE": "minimal"}),
    ],
)
def test_switches_silence_the_reminder(
    make_repo: MakeRepo, make_env, config: dict, environ: dict
) -> None:
    root = make_repo({".pragmatic-arch.json": json.dumps(config)})
    env = make_env(environ=environ)
    _changes(env, "infra:redis")
    assert stop.handle(_stop(root), env) is None


def test_not_opted_in(make_repo: MakeRepo, make_env) -> None:
    env = make_env()
    _changes(env, "infra:redis")
    assert stop.handle(_stop(make_repo({"a.py": ""})), env) is None


def test_summary_parts() -> None:
    assert stop.summary(("boundary:a",)) == "module boundaries: 1 file"
    assert stop.summary(("infra:\x1b[31mredis", "infra:redis")) == 'infrastructure: "redis"'
    assert stop.summary(("x", "y")) == "other: 2"
