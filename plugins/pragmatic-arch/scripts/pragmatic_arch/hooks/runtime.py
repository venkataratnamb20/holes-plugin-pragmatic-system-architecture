"""Hook runtime: one fail-open template around pure handlers, plus the ``pa hook`` command.

:func:`run_hook` is a Template Method: arm a watchdog, read at most 2 MB of stdin, parse
one JSON object, call the handler (a Strategy chosen by event), write at most one JSON
line, and always return 0. Decisions travel only through the JSON (Claude Code ignores
the exit code of ``onFailure: continue`` handlers anyway), and *every* problem --
tty stdin, oversize or non-object input, a handler bug, a closed pipe -- ends silently
(fail-open). With ``PRAGMATIC_ARCH_DEBUG=1`` the reason goes to stderr.

The watchdog is a daemon ``threading.Timer(budget, os._exit, (0,))`` because Windows has
no ``signal.alarm`` and a pathological regex can backtrack for a long time; ``os._exit``
skips buffered output, so a killed hook never prints half a decision. Handlers get a
softer deadline (:data:`SOFT_BUDGET_SHARE` of the budget) to skip optional checks.

Every fail-open exit except a terminal stdin (bad input, handler exception, watchdog
timeout) overwrites ``<plugin home>/state/last-error.json`` (redacted, atomic) so
``pa doctor`` can explain a silent hook.

Examples:
    >>> import io
    >>> out = io.StringIO()
    >>> run_hook(lambda inp, env: None, stdin=io.BytesIO(b"{}"), stdout=out,
    ...          env={}, clock=lambda: 0.0)
    0
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import json
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable, Mapping
from typing import Protocol, TextIO, cast

from pragmatic_arch.hooks import state
from pragmatic_arch.hooks.io import (
    DEBUG_ENV,
    HookEnv,
    HookHandler,
    HookInput,
    ImportModule,
    serialise,
)

MAX_STDIN_BYTES = 2 * 1024 * 1024
"""Largest payload read; anything bigger is ignored (fail-open)."""

DEFAULT_BUDGET_S = 1.5
"""Hard per-invocation budget (the watchdog fires after it)."""

SOFT_BUDGET_SHARE = 0.8
"""Share of the budget after which handlers skip optional work."""

NOW_ENV = "PRAGMATIC_ARCH_NOW"

EVENTS: Mapping[str, str] = {
    "session-start": "pragmatic_arch.hooks.session_start",
    "user-prompt": "pragmatic_arch.hooks.user_prompt",
    "pre-write": "pragmatic_arch.hooks.pre_write",
    "pre-bash": "pragmatic_arch.hooks.pre_bash",
    "post-write": "pragmatic_arch.hooks.post_write",
    "stop": "pragmatic_arch.hooks.stop",
}
"""CLI event name to handler module (each exports ``handle(inp, env)``)."""

_TRUE = frozenset({"1", "true", "yes", "on"})

Cancel = Callable[[], None]
Watchdog = Callable[[float, Callable[[], None]], Cancel]
"""``watchdog(budget_s, on_timeout)`` arms the hard budget and returns its canceller."""


class InputError(ValueError):
    """The stdin payload is oversized, not JSON, or not a JSON object."""


class Readable(Protocol):
    """The part of a stdin stream the runtime uses (binary or text)."""

    def isatty(self) -> bool:
        """Tell whether the stream is an interactive terminal."""
        ...

    def read(self, size: int = -1, /) -> bytes | str:
        """Read up to ``size`` bytes or characters."""
        ...


def _expire(on_timeout: Callable[[], None]) -> None:
    """Run the timeout callback, then hard-exit with status 0 whatever happens.

    Args:
        on_timeout: Last words (records the timeout for ``pa doctor``).
    """
    try:
        on_timeout()
    finally:
        os._exit(0)


def arm_watchdog(budget_s: float, on_timeout: Callable[[], None] = lambda: None) -> Cancel:
    """Start a daemon timer that hard-exits the process with status 0.

    Args:
        budget_s: Seconds before the process is terminated.
        on_timeout: Called just before the exit.

    Returns:
        A function that cancels the timer.
    """
    timer = threading.Timer(budget_s, _expire, (on_timeout,))
    timer.daemon = True
    timer.start()
    return timer.cancel


def _is_tty(stdin: Readable) -> bool:
    """Tell whether stdin is a terminal (or unusable), in which case nothing is read.

    Args:
        stdin: Input stream.

    Returns:
        ``True`` for a terminal or a stream whose state cannot be queried.
    """
    try:
        return bool(stdin.isatty())
    except (OSError, ValueError):
        return True


def read_payload(stdin: Readable) -> Mapping[str, object]:
    """Read and decode the hook payload.

    Args:
        stdin: Binary (or text) input stream; never read when it is a terminal.

    Returns:
        The decoded JSON object (invalid UTF-8 is replaced, not fatal).

    Raises:
        InputError: When the input is oversized, not JSON, or not an object.
    """
    raw = stdin.read(MAX_STDIN_BYTES + 1)
    data = raw.encode("utf-8", "replace") if isinstance(raw, str) else raw
    if len(data) > MAX_STDIN_BYTES:
        raise InputError(f"payload larger than {MAX_STDIN_BYTES} bytes")
    try:
        decoded = json.loads(data.decode("utf-8", "replace"))
    except (ValueError, RecursionError) as exc:
        raise InputError(f"payload is not JSON ({type(exc).__name__})") from exc
    if not isinstance(decoded, dict):
        raise InputError(f"payload is a JSON {type(decoded).__name__}, not an object")
    return decoded


def _now(environ: Mapping[str, str], wall_clock: Callable[[], float]) -> float:
    """Return the wall-clock time, honouring ``PRAGMATIC_ARCH_NOW`` (tests, evals).

    Args:
        environ: Environment.
        wall_clock: Real clock.

    Returns:
        Epoch seconds.
    """
    raw = environ.get(NOW_ENV, "").strip()
    if not raw:
        return wall_clock()
    from pragmatic_arch.core.clikit import parse_now  # noqa: PLC0415 - rarely needed

    try:
        return parse_now(raw).timestamp()
    except ValueError:
        return wall_clock()


def _debug(environ: Mapping[str, str]) -> bool:
    """Tell whether diagnostics go to stderr.

    Args:
        environ: Environment.

    Returns:
        ``True`` when ``PRAGMATIC_ARCH_DEBUG`` is set to a true value.
    """
    return environ.get(DEBUG_ENV, "").strip().lower() in _TRUE


def run_hook(  # noqa: PLR0913 - keyword-only injection points keep handlers pure
    handler: HookHandler,
    *,
    stdin: Readable | None,
    stdout: TextIO,
    env: Mapping[str, str],
    clock: Callable[[], float],
    budget_s: float = DEFAULT_BUDGET_S,
    event: str = "",
    watchdog: Watchdog = arm_watchdog,
    wall_clock: Callable[[], float] = time.time,
    import_module: ImportModule = importlib.import_module,
    stderr: TextIO | None = None,
) -> int:
    """Run one hook invocation; never raises and always returns 0.

    Args:
        handler: Pure handler for the event.
        stdin: Payload stream (``None`` when the process has no stdin).
        stdout: Where the single JSON line goes.
        env: Process environment.
        clock: Monotonic clock for the budget.
        budget_s: Hard budget enforced by the watchdog.
        event: CLI event name, recorded with fail-open errors.
        watchdog: Arms the hard budget and returns its cancel function.
        wall_clock: Wall clock for state timestamps and cache ages.
        import_module: Importer for lazily loaded analyzer helpers.
        stderr: Debug sink (``sys.stderr`` when ``None``).

    Returns:
        0, always: blocks and denials are expressed in the JSON output.
    """
    errors = sys.stderr if stderr is None else stderr
    debug = _debug(env)
    if stdin is None or _is_tty(stdin):
        return 0
    now = _now(env, wall_clock)

    def fail(error_type: str, message: str) -> None:
        state.record_error(env, event=event, error_type=error_type, message=message, now=now)

    cancel = watchdog(budget_s, lambda: fail("Timeout", f"hook exceeded its {budget_s}s budget"))
    try:
        payload = read_payload(stdin)
        hook_env = HookEnv(
            environ=env,
            now=now,
            clock=clock,
            deadline=clock() + budget_s * SOFT_BUDGET_SHARE,
            import_module=import_module,
        )
        # Stray prints from helpers must never corrupt the single JSON object.
        with contextlib.redirect_stdout(io.StringIO()):
            output = handler(HookInput.from_payload(payload), hook_env)
        if output is not None:
            stdout.write(serialise(output) + "\n")
            stdout.flush()
    except Exception as exc:  # fail-open: a hook must never break the user's session
        fail(type(exc).__name__, str(exc))
        if debug:
            errors.write(f"pragmatic-arch hook failed:\n{traceback.format_exc()}")
    finally:
        cancel()
    return 0


def load_handler(event: str, import_module: ImportModule = importlib.import_module) -> HookHandler:
    """Import the handler module of an event (lazily, so each hook loads only its code).

    Args:
        event: CLI event name (a key of :data:`EVENTS`).
        import_module: Importer.

    Returns:
        The module's ``handle`` function.

    Raises:
        KeyError: For an unknown event.
        TypeError: When the module has no callable ``handle``.
    """
    module = import_module(EVENTS[event])
    handle = getattr(module, "handle", None)
    if not callable(handle):
        raise TypeError(f"{EVENTS[event]} has no handle()")
    return cast(HookHandler, handle)


def _run(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa hook <event>``: wire the real streams, clock and watchdog.

    Args:
        args: Parsed arguments (``event``).
        out: Output stream.

    Returns:
        0, always.
    """
    try:
        handler = load_handler(args.event)
    except Exception as exc:  # a broken handler module must not break the session
        state.record_error(
            os.environ,
            event=args.event,
            error_type=type(exc).__name__,
            message=str(exc),
            now=_now(os.environ, time.time),
        )
        if _debug(os.environ):
            sys.stderr.write(traceback.format_exc())
        return 0
    stdin = cast("Readable | None", getattr(sys.stdin, "buffer", sys.stdin))
    return run_hook(
        handler,
        stdin=stdin,
        stdout=out,
        env=os.environ,
        clock=time.monotonic,
        event=args.event,
    )


def register_cli(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``pa hook <event>`` (stdin JSON → stdout JSON, always exit 0).

    Args:
        sub: Root sub-parser action.
    """
    parser = sub.add_parser(
        "hook",
        help="run a Claude Code hook handler (stdin JSON -> stdout JSON; always exits 0)",
        description=(
            "Run one pragmatic-arch hook. Reads the Claude Code hook payload (JSON) from "
            "stdin and prints at most one JSON object. Always exits 0: denials and blocks "
            "are expressed in the JSON. Profiles: plugin options hooks_enabled and "
            "hook_profile (minimal|standard|strict); project .pragmatic-arch.json 'hooks' "
            "may tighten them."
        ),
    )
    parser.add_argument("event", choices=tuple(EVENTS), help="hook event to handle")
    # Older hooks.json files passed a label per `if` filter; still accepted and ignored.
    parser.add_argument("label", nargs="?", default="", help=argparse.SUPPRESS)
    parser.set_defaults(func=_run)
