"""Behaviour tests for the entry points: ``scripts/pa.py`` and the ``scripts/pa`` launcher."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import time
import types
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import __version__

SCRIPTS = Path(__file__).resolve().parents[3] / "plugins" / "pragmatic-arch" / "scripts"
PA = SCRIPTS / "pa.py"
LAUNCHER = SCRIPTS / "pa"
MakeRepo = Callable[..., Path]


def _pa(
    *args: str, cwd: Path, stdin: str = "", env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(PA), *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, **(env or {})},
        check=False,
    )


def _load_pa_module() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("pa_entry", PA)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_given_any_cwd_when_pa_py_runs_by_absolute_path_then_it_finds_its_package(
    tmp_path: Path,
) -> None:
    done = _pa("--version", cwd=tmp_path)
    assert done.returncode == 0
    assert done.stdout.strip() == f"pragmatic-arch {__version__}"


def test_given_a_project_when_scan_runs_end_to_end_then_markdown_is_printed(
    make_repo: MakeRepo,
) -> None:
    root = make_repo({"app.py": "x = 1\n"})
    done = _pa(
        "scan",
        "--path",
        str(root),
        cwd=root.parent,
        env={"PRAGMATIC_ARCH_NOW": "2026-01-15T12:00:00Z"},
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("# Architecture review")
    assert "Generated 2026-01-15T12:00:00+00:00" in done.stdout


def test_given_an_unknown_command_when_pa_py_runs_then_it_exits_2(tmp_path: Path) -> None:
    done = _pa("definitely-not-a-command", cwd=tmp_path)
    assert done.returncode == 2
    assert "invalid choice" in done.stderr


@pytest.mark.parametrize(
    "payload", ["not json", "", '{"hook_event_name": "PreToolUse"}', "\x00\xff garbage"]
)
def test_given_garbage_stdin_when_a_hook_runs_then_it_fails_open_fast(
    tmp_path: Path, payload: str
) -> None:
    started = time.monotonic()
    done = _pa("hook", "pre-write", cwd=tmp_path, stdin=payload)
    assert time.monotonic() - started < 2.0
    assert done.returncode == 0
    assert "Traceback" not in done.stderr


def test_given_an_old_interpreter_when_pa_py_starts_then_it_explains_or_fails_open(
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_pa_module()
    assert module.too_old((3, 12, 0), ["review"]) is None
    assert module.too_old((3, 9, 7), ["--format", "json", "hook", "stop"]) == 0
    assert module.too_old((3, 8, 0), ["review"]) == 2
    assert "needs Python 3.10+; found 3.8" in capsys.readouterr().err


def test_given_pa_module_when_run_in_process_then_it_delegates_to_cli(
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_pa_module()
    assert module.run(["--version"]) == 0
    assert __version__ in capsys.readouterr().out


# ------------------------------------------------------------------ scripts/pa launcher


def _stub(bin_dir: Path, name: str, *, probe: int = 0, status: int = 0) -> Path:
    path = bin_dir / name
    log = bin_dir / "calls.log"
    path.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-3" ]; then shift; fi\n'
        f'if [ "$1" = "-S" ]; then exit {probe}; fi\n'
        f'echo "{name} $*" >> "{log}"\n'
        f'while IFS= read -r line || [ -n "$line" ]; do echo "$line" >> "{log}"; done\n'
        f"exit {status}\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def _launch(
    bin_dir: Path, *args: str, env: dict[str, str] | None = None, stdin: str = ""
) -> subprocess.CompletedProcess[str]:
    sh = shutil.which("sh") or "/bin/sh"
    return subprocess.run(
        [sh, str(LAUNCHER), *args],
        env={"PATH": str(bin_dir), **(env or {})},
        input=stdin,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _calls(bin_dir: Path) -> list[str]:
    log = bin_dir / "calls.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


@pytest.fixture
def bin_dir(tmp_path: Path) -> Path:
    path = tmp_path / "bin"
    path.mkdir()
    return path


def test_given_python3_when_launching_then_pa_py_runs_once_and_status_propagates(
    bin_dir: Path,
) -> None:
    _stub(bin_dir, "python3", status=3)
    _stub(bin_dir, "python")
    done = _launch(bin_dir, "hook", "stop", stdin="payload")
    assert done.returncode == 3
    assert _calls(bin_dir) == [f"python3 {SCRIPTS}/pa.py hook stop", "payload"]


def test_given_python3_too_old_when_launching_then_python_is_used(bin_dir: Path) -> None:
    _stub(bin_dir, "python3", probe=1)
    _stub(bin_dir, "python", status=0)
    assert _launch(bin_dir, "doctor").returncode == 0
    assert _calls(bin_dir) == [f"python {SCRIPTS}/pa.py doctor"]


def test_given_only_the_windows_py_launcher_then_py_dash_3_is_used(bin_dir: Path) -> None:
    _stub(bin_dir, "py", status=1)
    assert _launch(bin_dir, "review").returncode == 1
    assert _calls(bin_dir) == [f"py {SCRIPTS}/pa.py review"]


def test_given_override_when_launching_then_it_wins(bin_dir: Path, tmp_path: Path) -> None:
    custom_dir = tmp_path / "custom dir"
    custom_dir.mkdir()
    custom = _stub(custom_dir, "mypython")
    _stub(bin_dir, "python3")
    done = _launch(bin_dir, "x", env={"PRAGMATIC_ARCH_PYTHON": str(custom)})
    assert done.returncode == 0
    assert _calls(custom_dir) == [f"mypython {SCRIPTS}/pa.py x"]
    assert _calls(bin_dir) == []


def test_given_broken_override_when_launching_then_path_interpreters_are_tried(
    bin_dir: Path,
) -> None:
    _stub(bin_dir, "python3")
    done = _launch(bin_dir, "x", env={"PRAGMATIC_ARCH_PYTHON": "/nope/python"})
    assert done.returncode == 0
    assert _calls(bin_dir) == [f"python3 {SCRIPTS}/pa.py x"]


def test_given_no_python_when_a_hook_runs_then_it_fails_open_silently(bin_dir: Path) -> None:
    done = _launch(bin_dir, "hook", "pre-write")
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    debug = _launch(bin_dir, "hook", "pre-write", env={"PRAGMATIC_ARCH_DEBUG": "1"})
    assert debug.returncode == 0
    assert "Python 3.10+ not found" in debug.stderr


def test_given_no_python_when_a_command_runs_then_it_explains_and_exits_127(
    bin_dir: Path,
) -> None:
    done = _launch(bin_dir, "review")
    assert done.returncode == 127
    assert "Python 3.10+ not found" in done.stderr
    assert done.stdout == ""


def test_given_real_python_when_launching_then_pa_py_runs(tmp_path: Path) -> None:
    python_dir = tmp_path / "py"
    python_dir.mkdir()
    (python_dir / "python3").symlink_to(sys.executable)
    done = _launch(python_dir, "--version")
    assert done.returncode == 0
    assert __version__ in done.stdout
