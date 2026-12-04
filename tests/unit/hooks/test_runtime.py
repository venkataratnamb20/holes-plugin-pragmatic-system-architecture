"""Unit tests for pragmatic_arch.hooks.runtime (stdin/stdout template, watchdog, CLI)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import textwrap
import time
import types
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import cli
from pragmatic_arch.hooks import io as hio
from pragmatic_arch.hooks import runtime

SCRIPTS = Path(__file__).resolve().parents[3] / "plugins" / "pragmatic-arch" / "scripts"


class Watchdog:
    """Records arm/cancel calls instead of killing the test process."""

    def __init__(self) -> None:
        self.armed: list[float] = []
        self.cancelled = 0
        self.on_timeout: Callable[[], None] = lambda: None

    def __call__(self, budget: float, on_timeout: Callable[[], None]) -> Callable[[], None]:
        self.armed.append(budget)
        self.on_timeout = on_timeout

        def cancel() -> None:
            self.cancelled += 1

        return cancel


class TtyBytes(io.BytesIO):
    def isatty(self) -> bool:
        return True


class BrokenTty(io.BytesIO):
    def isatty(self) -> bool:
        raise ValueError("closed")


class BrokenRead(io.BytesIO):
    def read(self, _size: int | None = -1) -> bytes:
        raise OSError("gone")


class BrokenWrite(io.StringIO):
    def write(self, _text: str) -> int:
        raise OSError("pipe closed")


def _run(
    handler: hio.HookHandler,
    stdin: object,
    *,
    environ: dict[str, str] | None = None,
    budget: float = 1.5,
    stderr: io.StringIO | None = None,
) -> tuple[int, str, Watchdog]:
    out = io.StringIO()
    dog = Watchdog()
    code = runtime.run_hook(
        handler,
        stdin=stdin,  # type: ignore[arg-type]
        stdout=out,
        env={"PRAGMATIC_ARCH_HOME": os.environ["PRAGMATIC_ARCH_HOME"], **(environ or {})},
        event="stop",
        clock=lambda: 100.0,
        budget_s=budget,
        watchdog=dog,
        wall_clock=lambda: 1_700_000_000.0,
        stderr=stderr or io.StringIO(),
    )
    return code, out.getvalue(), dog


def _echo(inp: hio.HookInput, env: hio.HookEnv) -> hio.HookOutput:
    return hio.SystemMessage(f"{inp.event}|{env.now}|{env.deadline}")


def test_valid_payload_runs_handler_and_writes_one_json_line() -> None:
    code, out, dog = _run(_echo, io.BytesIO(b'{"hook_event_name": "Stop"}'))
    assert code == 0
    assert out.endswith("\n")
    assert out.count("\n") == 1
    soft = 100.0 + 1.5 * runtime.SOFT_BUDGET_SHARE
    assert json.loads(out) == {"systemMessage": f"Stop|1700000000.0|{soft}"}
    assert dog.armed == [1.5]
    assert dog.cancelled == 1


def test_handler_returning_none_writes_nothing() -> None:
    code, out, dog = _run(lambda _i, _e: None, io.BytesIO(b"{}"))
    assert (code, out, dog.cancelled) == (0, "", 1)


@pytest.mark.parametrize(
    "raw",
    [b"", b"not json", b"[1, 2]", b'"text"', b"\xff\xfe\x00", b"{" * 5000, b"[" * 100_000],
)
def test_garbage_stdin_is_a_silent_no_op(raw: bytes) -> None:
    called: list[bool] = []

    def handler(_inp: hio.HookInput, _env: hio.HookEnv) -> None:
        called.append(True)

    code, out, _ = _run(handler, io.BytesIO(raw))
    assert (code, out, called) == (0, "", [])


def test_oversized_stdin_is_ignored() -> None:
    payload = json.dumps({"hook_event_name": "Stop", "x": "a" * runtime.MAX_STDIN_BYTES})
    code, out, _ = _run(_echo, io.BytesIO(payload.encode()))
    assert (code, out) == (0, "")


def test_tty_stdin_is_never_read() -> None:
    code, out, dog = _run(_echo, TtyBytes(b'{"hook_event_name": "Stop"}'))
    assert (code, out, dog.armed) == (0, "", [])


@pytest.mark.parametrize("stdin", [None, BrokenTty(b"{}"), BrokenRead(b"{}")])
def test_unusable_stdin_is_a_no_op(stdin: object) -> None:
    code, out, _ = _run(_echo, stdin)
    assert (code, out) == (0, "")


def test_text_stdin_is_accepted() -> None:
    code, out, _ = _run(_echo, io.StringIO('{"hook_event_name": "Stop"}'))
    assert code == 0
    assert json.loads(out)["systemMessage"].startswith("Stop|")


def test_handler_exception_fails_open_and_logs_only_in_debug() -> None:
    def boom(_inp: hio.HookInput, _env: hio.HookEnv) -> None:
        raise RuntimeError("bug in handler")

    quiet = io.StringIO()
    code, out, dog = _run(boom, io.BytesIO(b"{}"), stderr=quiet)
    assert (code, out, quiet.getvalue(), dog.cancelled) == (0, "", "", 1)
    loud = io.StringIO()
    code, out, _ = _run(boom, io.BytesIO(b"{}"), environ={"PRAGMATIC_ARCH_DEBUG": "1"}, stderr=loud)
    assert (code, out) == (0, "")
    assert "bug in handler" in loud.getvalue()


def test_stray_prints_inside_a_handler_never_reach_stdout() -> None:
    def chatty(_inp: hio.HookInput, _env: hio.HookEnv) -> hio.HookOutput:
        print("debug noise")
        return hio.SystemMessage("ok")

    code, out, _ = _run(chatty, io.BytesIO(b"{}"))
    assert code == 0
    assert out == '{"systemMessage":"ok"}\n'


def test_write_failure_is_swallowed(tmp_path: Path) -> None:
    dog = Watchdog()
    code = runtime.run_hook(
        _echo,
        stdin=io.BytesIO(b"{}"),
        stdout=BrokenWrite(),
        env={"PRAGMATIC_ARCH_HOME": str(tmp_path)},
        clock=lambda: 0.0,
        watchdog=dog,
    )
    assert code == 0
    assert dog.cancelled == 1


@pytest.mark.parametrize(
    ("override", "expected"),
    [("2026-01-15T12:00:00Z", 1768478400.0), ("1768478400", 1768478400.0), ("junk", 1.7e9)],
)
def test_now_override(override: str, expected: float) -> None:
    seen: list[float] = []

    def grab(_inp: hio.HookInput, env: hio.HookEnv) -> None:
        seen.append(env.now)

    _run(grab, io.BytesIO(b"{}"), environ={"PRAGMATIC_ARCH_NOW": override})
    assert seen == [pytest.approx(expected)]


def test_surrogates_and_invalid_utf8_are_replaced_not_fatal() -> None:
    seen: list[str] = []

    def grab(inp: hio.HookInput, _env: hio.HookEnv) -> None:
        seen.append(inp.prompt)

    _run(grab, io.BytesIO(b'{"prompt": "a\\ud800b \xff"}'))
    assert seen == ["a?b �"]


def test_load_handler_resolves_every_event() -> None:
    for event in runtime.EVENTS:
        handler = runtime.load_handler(event)
        assert callable(handler)


def test_load_handler_uses_the_injected_importer() -> None:
    module = types.ModuleType("fake")
    module.handle = _echo  # type: ignore[attr-defined]
    assert runtime.load_handler("stop", import_module=lambda _name: module) is _echo


def test_load_handler_rejects_unknown_events_and_missing_handlers() -> None:
    with pytest.raises(KeyError):
        runtime.load_handler("nope")
    empty = types.ModuleType("fake")
    with pytest.raises(TypeError):
        runtime.load_handler("stop", import_module=lambda _name: empty)


def test_real_watchdog_arms_a_daemon_timer_that_can_be_cancelled() -> None:
    cancel = runtime.arm_watchdog(60.0)
    cancel()


def test_cli_hook_command_runs_the_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b'{"hook_event_name": "x"}')))
    out = io.StringIO()
    assert cli.main(["hook", "stop"], stdout=out) == 0
    assert out.getvalue() == ""


def test_cli_hook_accepts_a_filter_label(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"{}")))
    out = io.StringIO()
    assert cli.main(["hook", "pre-bash", "git-add"], stdout=out) == 0
    assert out.getvalue() == ""


def test_cli_hook_with_unloadable_handler_fails_open(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_event: str, import_module: object = None) -> hio.HookHandler:
        raise ImportError("half-written handler")

    monkeypatch.setattr(runtime, "load_handler", broken)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"{}")))
    out = io.StringIO()
    assert cli.main(["hook", "stop"], stdout=out) == 0
    assert out.getvalue() == ""
    record = json.loads(_last_error().read_text(encoding="utf-8"))
    assert record["error_type"] == "ImportError"


def test_run_prints_load_tracebacks_only_in_debug(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(_event: str, import_module: object = None) -> hio.HookHandler:
        raise ImportError("half-written handler")

    monkeypatch.setattr(runtime, "load_handler", broken)
    monkeypatch.setenv("PRAGMATIC_ARCH_DEBUG", "1")
    import argparse

    assert runtime._run(argparse.Namespace(event="stop"), io.StringIO()) == 0
    assert "half-written handler" in capsys.readouterr().err


def _last_error() -> Path:
    return Path(os.environ["PRAGMATIC_ARCH_HOME"]) / "state" / "last-error.json"


def test_bad_input_handler_errors_and_timeouts_are_recorded() -> None:
    _run(_echo, io.BytesIO(b"[1]"))
    record = json.loads(_last_error().read_text(encoding="utf-8"))
    assert record == {
        "error_type": "InputError",
        "event": "stop",
        "message": "payload is a JSON list, not an object",
        "ts": "2023-11-14T22:13:20+00:00",
    }

    def boom(_inp: hio.HookInput, _env: hio.HookEnv) -> None:
        raise RuntimeError("bug with token ghp_" + "c" * 36)

    _run(boom, io.BytesIO(b"{}"))
    record = json.loads(_last_error().read_text(encoding="utf-8"))
    assert record["error_type"] == "RuntimeError"
    assert "c" * 36 not in record["message"]
    _, _, dog = _run(_echo, io.BytesIO(b"{}"))
    dog.on_timeout()
    assert json.loads(_last_error().read_text(encoding="utf-8"))["error_type"] == "Timeout"


def test_tty_stdin_records_nothing() -> None:
    _run(_echo, TtyBytes(b"{}"))
    assert not _last_error().exists()


def test_expire_runs_the_callback_then_exits(monkeypatch: pytest.MonkeyPatch) -> None:
    exits: list[int] = []
    monkeypatch.setattr(runtime.os, "_exit", exits.append)
    seen: list[bool] = []
    runtime._expire(lambda: seen.append(True))
    assert (seen, exits) == ([True], [0])

    def bad() -> None:
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        runtime._expire(bad)
    assert exits == [0, 0]


def test_watchdog_kills_a_hanging_handler_without_output(tmp_path: Path) -> None:
    script = textwrap.dedent(
        f"""
        import io, sys, time
        sys.path.insert(0, {str(SCRIPTS)!r})
        from pragmatic_arch.hooks import io as hio
        from pragmatic_arch.hooks.runtime import run_hook
        def hang(inp, env):
            time.sleep(30)
            return hio.SystemMessage("too late")
        sys.exit(run_hook(hang, stdin=io.BytesIO(b"{{}}"), stdout=sys.stdout,
                          env={{"PRAGMATIC_ARCH_HOME": {str(tmp_path)!r}}},
                          clock=time.monotonic, budget_s=0.3, event="stop"))
        """
    )
    started = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        cwd=tmp_path,
    )
    assert time.monotonic() - started < 5
    assert (done.returncode, done.stdout) == (0, "")
    record = json.loads((tmp_path / "state" / "last-error.json").read_text(encoding="utf-8"))
    assert (record["event"], record["error_type"]) == ("stop", "Timeout")
