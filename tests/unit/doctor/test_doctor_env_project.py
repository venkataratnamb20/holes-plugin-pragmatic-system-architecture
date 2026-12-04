"""Unit tests for doctor's environment, hook dry-run and project checks."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import types
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch import doctor
from pragmatic_arch.core.paths import review_cache_path, state_dir
from pragmatic_arch.doctor import FAIL, PASS, WARN, Check, Probes, ProjectContext

MakePlugin = Callable[..., Path]


def _versions(table: Mapping[str, tuple[int, int] | None]) -> Callable[[Sequence[str]], object]:
    return lambda command: table.get(" ".join(command))


# --------------------------------------------------------------------------- python


def test_given_good_python3_when_checked_then_pass(probes: Probes) -> None:
    check = doctor._check_python({}, probes)
    assert (check.status, check.message) == (PASS, "launcher uses python3 (3.12)")


def test_given_old_python3_when_checked_then_warn_with_fallback(probes: Probes) -> None:
    tools = replace(
        probes,
        which=lambda name: f"/bin/{name}",
        python_version=_versions({"python3": (3, 9), "python": (3, 12)}),  # type: ignore[arg-type]
    )
    check = doctor._check_python({}, tools)
    assert check.status == WARN
    assert check.message == "launcher skips python3: 3.9 and uses python (3.12)"
    assert check.details == ("python3: 3.9", "python: 3.12")


def test_given_override_and_no_good_python_when_checked_then_fail(probes: Probes) -> None:
    tools = replace(
        probes,
        which=lambda name: f"/bin/{name}" if name != "python" else None,
        python_version=_versions({"/opt/py": None, "python3": (3, 8), "py -3": (2, 7)}),  # type: ignore[arg-type]
    )
    check = doctor._check_python({"PRAGMATIC_ARCH_PYTHON": "/opt/py"}, tools)
    assert check.status == FAIL
    assert check.details == ("/opt/py: unusable", "python3: 3.8", "py -3: 2.7")


def test_given_old_running_interpreter_when_checked_then_fail(probes: Probes) -> None:
    assert doctor._check_python({}, replace(probes, running_version=(3, 9))).status == FAIL


def test_given_real_interpreter_when_probed_then_version() -> None:
    assert doctor.probe_python([sys.executable]) == sys.version_info[:2]
    assert doctor.probe_python(["/definitely/not/python"]) is None


def test_given_garbage_output_when_probed_then_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 0, "garbage", "")

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    assert doctor.probe_python(["python3"]) is None


# --------------------------------------------------------------------------- shell, data dir


def test_given_shell_presence_when_checked_then_status(probes: Probes) -> None:
    assert doctor._check_shell(probes).status == PASS
    bash_only = replace(probes, which=lambda name: "/bin/bash" if name == "bash" else None)
    assert doctor._check_shell(bash_only).status == PASS
    none = replace(probes, which=lambda _name: None)
    assert doctor._check_shell(none).fix == "Install a POSIX sh."
    windows = replace(none, is_windows=True)
    assert doctor._check_shell(windows).fix == "Install Git for Windows (Git Bash)."


def test_given_data_dir_when_checked_then_writable_or_warn(tmp_path: Path) -> None:
    ok = doctor._check_data_dir({"PRAGMATIC_ARCH_HOME": str(tmp_path / "data")})
    assert ok.status == PASS
    assert ok.message == f"{tmp_path / 'data'} writable (PRAGMATIC_ARCH_HOME)"
    fallback = doctor._check_data_dir({"XDG_DATA_HOME": str(tmp_path / "xdg"), "HOME": "/x"})
    assert fallback.message.endswith("(OS default)")
    ignored = doctor._check_data_dir({"CLAUDE_PLUGIN_DATA": "/nowhere", "HOME": str(tmp_path)})
    assert ignored.message.endswith("(OS default)")  # hooks-only variable: never used
    blocker = tmp_path / "file"
    blocker.write_text("x")
    bad = doctor._check_data_dir({"PRAGMATIC_ARCH_HOME": str(blocker / "sub")})
    assert bad.status == WARN
    assert bad.fix == "Make the directory writable or set PRAGMATIC_ARCH_HOME."


# --------------------------------------------------------------------------- hook dry run


def test_given_hook_runs_when_checked_then_errors_and_slow_reported(
    probes: Probes, tmp_path: Path
) -> None:
    runs = (
        doctor.HookRun("stop", 0.1),
        doctor.HookRun("pre-write", 0.1, "boom"),
        doctor.HookRun("post-write", 2.0),
    )
    tools = replace(probes, hook_dry_run=lambda _project, _env: runs)
    check = doctor._check_hook_dry_run(tmp_path, {}, tools)
    assert check.status == FAIL
    assert check.details == ("FAIL: pre-write: boom", "WARN: post-write: 2.00 s (budget 1.5 s)")


def _fake_runtime(behaviours: Mapping[str, str]) -> types.ModuleType:
    """Build a fake hooks.runtime whose handlers misbehave on purpose."""
    module = types.ModuleType("fake_runtime")
    module.EVENTS = dict.fromkeys(behaviours, "x")  # type: ignore[attr-defined]

    def load_handler(event: str) -> str:
        if behaviours[event] == "unloadable":
            raise TypeError("no handle()")
        return event

    def run_hook(
        handler: str,
        *,
        stdin: io.BytesIO,
        stdout: io.StringIO,
        env: Mapping[str, str],
        clock: object,
        stderr: io.StringIO,
        watchdog: Callable[..., object],
    ) -> int:
        payload = json.loads(stdin.read())
        assert payload["session_id"] == "pragmatic-arch-doctor"
        cancel = watchdog(1.5, lambda: None)
        assert callable(cancel)
        kind = behaviours[handler]
        if kind == "trace":
            stderr.write("Traceback\n  ...\nValueError: bad payload\n")
        elif kind == "recorded":
            path = state_dir(env) / doctor.LAST_ERROR_FILE
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"ts": "t", "event": handler, "error_type": "Timeout"}))
        elif kind == "garbled-record":
            path = state_dir(env) / doctor.LAST_ERROR_FILE
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("[]")
        elif kind == "text":
            stdout.write("hello\n")
        elif kind == "list":
            stdout.write("[1]\n")
        elif kind == "json":
            stdout.write('{"systemMessage": "ok"}\n')
        return 0

    module.load_handler = load_handler  # type: ignore[attr-defined]
    module.run_hook = run_hook  # type: ignore[attr-defined]
    return module


def test_given_misbehaving_handlers_when_dry_run_then_each_error(tmp_path: Path) -> None:
    behaviours = {
        "session-start": "json",
        "user-prompt": "quiet",
        "pre-write": "trace",
        "pre-bash": "recorded",
        "post-write": "text",
        "stop": "list",
        "custom": "unloadable",
        "other": "garbled-record",
    }
    ticks = iter(range(100))
    runs = doctor.dry_run_hooks(
        tmp_path,
        {},
        import_module=lambda _name: _fake_runtime(behaviours),
        clock=lambda: float(next(ticks)),
    )
    errors = {r.event: r.error for r in runs}
    assert errors == {
        "session-start": "",
        "user-prompt": "",
        "pre-write": "ValueError: bad payload",
        "pre-bash": "t pre-bash Timeout",
        "post-write": "stdout is not a single JSON object",
        "stop": "stdout is JSON but not an object",
        "custom": "TypeError: no handle()",
        "other": "unreadable last-error.json",
    }
    assert all(r.seconds == 1.0 for r in runs)


def test_given_missing_runtime_when_dry_run_then_single_error(tmp_path: Path) -> None:
    def missing(name: str) -> types.ModuleType:
        raise ModuleNotFoundError(name)

    runs = doctor.dry_run_hooks(tmp_path, {}, import_module=missing)
    assert runs == (
        doctor.HookRun("runtime", 0.0, "ModuleNotFoundError: pragmatic_arch.hooks.runtime"),
    )


def test_given_real_hook_runtime_when_dry_run_then_valid_and_fast(tmp_path: Path) -> None:
    runs = doctor.dry_run_hooks(tmp_path, {"PRAGMATIC_ARCH_HOME": str(tmp_path / "d")})
    assert runs
    assert all(r.error == "" for r in runs), runs
    assert not (tmp_path / "d").exists()


def test_given_a_real_plugin_home_when_dry_run_then_hooks_see_a_temporary_home(
    tmp_path: Path,
) -> None:
    seen: list[Mapping[str, str]] = []
    module = _fake_runtime({"stop": "quiet"})
    original = module.run_hook

    def spy(handler: str, **kwargs: object) -> int:
        seen.append(dict(kwargs["env"]))  # type: ignore[call-overload]
        return int(original(handler, **kwargs))

    module.run_hook = spy  # type: ignore[attr-defined]
    real = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "real"), "PATH": "/bin"}
    doctor.dry_run_hooks(tmp_path, real, import_module=lambda _name: module)
    (env,) = seen
    assert env["PATH"] == "/bin"
    assert env["PRAGMATIC_ARCH_DEBUG"] == "1"
    assert env["PRAGMATIC_ARCH_HOME"] != real["PRAGMATIC_ARCH_HOME"]
    assert not Path(env["PRAGMATIC_ARCH_HOME"]).exists()  # removed after the run
    assert not (tmp_path / "real").exists()


# --------------------------------------------------------------------------- project


def _project(root: Path, probes: Probes, env: Mapping[str, str] | None = None) -> dict[str, Check]:
    ctx = ProjectContext(
        root, {"PRAGMATIC_ARCH_HOME": str(root.parent / "pd"), **(env or {})}, probes
    )
    return {c.id: c for c in doctor._project_checks(ctx)}


def test_given_missing_project_when_checked_then_single_fail(
    probes: Probes, tmp_path: Path
) -> None:
    checks = _project(tmp_path / "nope", probes)
    assert list(checks) == ["project.config"]
    assert checks["project.config"].status == FAIL


def test_given_plain_dir_when_checked_then_silence_explained(
    probes: Probes, tmp_path: Path
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    checks = _project(root, probes)
    assert checks["project.config"].message == "defaults (no file)"
    assert checks["project.opt-in"].status == WARN
    assert checks["project.decision-log"].status == WARN
    assert checks["project.hooks"].message == "hooks enabled, profile standard"
    assert checks["project.last-hook-error"].status == PASS
    assert checks["project.history"].status == WARN
    assert checks["project.cache"].message.startswith("no cached review yet")


def test_given_opted_in_project_when_checked_then_pass(probes: Probes, tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / "architecture-decision-log").mkdir(parents=True)
    (root / "architecture-decision-log" / "0001-record.md").write_text("# 1. Record\n")
    (root / "architecture-decision-log" / "README.md").write_text("index\n")
    (root / ".pragmatic-arch.json").write_text('{"hooks": {"boundary": "block"}}')
    (root / ".git").mkdir()
    checks = _project(root, probes)
    assert checks["project.config"].message == "valid"
    assert checks["project.opt-in"].status == PASS
    assert checks["project.decision-log"].message == "architecture-decision-log: 1 record(s)"
    assert "boundary: block" in checks["project.hooks"].details
    assert checks["project.history"].status == PASS
    (root / ".git" / "shallow").write_text("sha\n")
    assert _project(root, probes)["project.history"].message.startswith("shallow clone")


def test_given_worktree_git_file_when_checked_then_history_pass(
    probes: Probes, tmp_path: Path
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / ".git").write_text("gitdir: elsewhere\n")
    assert _project(root, probes)["project.history"].status == PASS


def test_given_config_problems_when_checked_then_fail_or_warn(
    probes: Probes, tmp_path: Path
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / ".pragmatic-arch.json").write_text("{nope")
    bad = _project(root, probes)
    # An unreadable project config is a project problem, not a broken plugin: WARN.
    assert bad["project.config"].status == WARN
    assert ".pragmatic-arch.json" in bad["project.config"].message
    assert "defaults" in bad["project.config"].message
    assert bad["project.config"].fix == "Fix the file named in the message."
    assert bad["project.opt-in"].status == PASS
    (root / ".pragmatic-arch.json").write_text('{"surprise": 1, "disabled_rules": ["SEC-X"]}')
    policy = tmp_path / "policy.json"
    policy.write_text('{"locked_rules": ["SEC-*"]}')
    warned = _project(root, probes, {"PRAGMATIC_ARCH_POLICY": str(policy)})
    assert warned["project.config"].status == WARN
    assert f"policy {policy} applied" in warned["project.config"].message
    (root / ".pragmatic-arch.json").write_text("{}")
    governed = _project(root, probes, {"PRAGMATIC_ARCH_POLICY": str(policy)})
    assert governed["project.config"].message == f"valid; policy {policy} applied"


@pytest.mark.parametrize("glob", ["**", "*", "**/*", "[!.]*", "./**"])
def test_given_catch_all_ignore_glob_when_checked_then_warn(
    probes: Probes, tmp_path: Path, glob: str
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / ".pragmatic-arch.json").write_text(json.dumps({"ignore_paths": ["vendor/**", glob]}))
    check = _project(root, probes)["project.config"]
    assert check.status == WARN
    assert "catch-all" in check.message
    shown = glob.removeprefix("./")  # the config normalises ./ prefixes
    assert check.details == (f"ignore_paths: {shown!r} matches every file",)
    assert "Narrow or remove" in check.fix


def test_given_narrow_ignore_globs_when_checked_then_pass(probes: Probes, tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / ".pragmatic-arch.json").write_text('{"ignore_paths": ["vendor/**", "*.min.js"]}')
    assert _project(root, probes)["project.config"].status == PASS


@pytest.mark.parametrize(
    ("env", "flag", "config", "status", "message"),
    [
        ({doctor.PROFILE_ENV: "strict"}, None, "{}", PASS, "hooks enabled, profile strict"),
        ({}, "strict", "{}", PASS, "hooks enabled, profile strict"),
        ({doctor.PROFILE_ENV: "loud"}, None, "{}", WARN, "unknown hook profile 'loud'"),
        ({doctor.ENABLED_ENV: "false"}, None, "{}", WARN, "hooks disabled by plugin option"),
        ({}, None, '{"hooks": {"enabled": false}}', WARN, "hooks disabled by .pragmatic-arch"),
        ({}, "minimal", "{}", WARN, "profile minimal"),
    ],
)
def test_given_hook_settings_when_checked_then_profile_explained(  # noqa: PLR0917
    probes: Probes,
    tmp_path: Path,
    env: dict[str, str],
    flag: str | None,
    config: str,
    status: str,
    message: str,
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / ".pragmatic-arch.json").write_text(config)
    check = _project(root, replace(probes, hook_profile=flag), env)["project.hooks"]
    assert check.status == status
    assert check.message.startswith(message)
    if flag:
        assert check.details[0].endswith("(--hook-profile)")


def test_given_last_hook_error_when_checked_then_explained(probes: Probes, tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    env = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "pd")}
    path = state_dir(env) / doctor.LAST_ERROR_FILE
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "ts": "2026-12-04T10:00:00+00:00",
                "event": "pre-write",
                "error_type": "Timeout",
                "message": "\x1b[31mslow\x1b[0m",
            }
        )
    )
    check = _project(root, probes)["project.last-hook-error"]
    assert check.status == WARN
    assert check.message == "last hook error: 2026-12-04T10:00:00+00:00 pre-write Timeout slow"
    path.write_text("{}")
    assert _project(root, probes)["project.last-hook-error"].message.endswith("(empty record)")
    path.write_text("not json")
    assert _project(root, probes)["project.last-hook-error"].message.endswith("is unreadable")


def test_given_cached_reviews_when_checked_then_age_and_truncation(
    probes: Probes, tmp_path: Path
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    env = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "pd")}
    cache = review_cache_path(root, env)
    cache.parent.mkdir(parents=True)

    def write(doc: object) -> Check:
        cache.write_text(json.dumps(doc))
        return _project(root, probes)["project.cache"]

    fresh = write({"generated_at": "2026-12-01T00:00:00+00:00", "results": []})
    assert fresh.message == "cached review present, 3 day(s) old"
    truncated = write(
        {
            "generated_at": "bad date",
            "results": ["x", {"metrics": "y"}, {"metrics": {"truncated": True}}],
        }
    )
    assert (truncated.status, truncated.message) == (WARN, "last review hit the file limit")
    assert write({"generated_at": None, "results": "nope"}).status == PASS
    assert write([]).message == "cached review is unreadable"


def test_given_naive_timestamp_when_cache_checked_then_age_skipped(
    probes: Probes, tmp_path: Path
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    env = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "pd")}
    cache = review_cache_path(root, env)
    cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps({"generated_at": "2026-12-01T00:00:00"}))
    now = replace(probes, now=lambda: datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert _project(root, now)["project.cache"].message == "cached review present"


def test_given_hooks_state_module_when_locating_last_error_then_it_decides(
    tmp_path: Path,
) -> None:
    env = {"PRAGMATIC_ARCH_HOME": str(tmp_path)}
    real = doctor.last_error_path(env)
    assert real == state_dir(env) / "last-error.json"
    custom = types.ModuleType("state")
    custom.last_error_path = lambda _environ: str(tmp_path / "custom.json")  # type: ignore[attr-defined]
    assert doctor.last_error_path(env, lambda _name: custom) == tmp_path / "custom.json"

    def broken(name: str) -> types.ModuleType:
        raise ImportError(name)

    assert doctor.last_error_path(env, broken) == state_dir(env) / doctor.LAST_ERROR_FILE


def test_given_pass_check_with_details_when_rendered_then_details_hidden() -> None:
    report = doctor.DoctorReport("p", "q", (Check("a", PASS, "fine", details=("x",)),))
    assert "- x" not in doctor.report_text(report)
