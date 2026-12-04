"""Command-line entry point (``pa.py``): argparse root plus dynamically loaded features.

Every feature module listed in :data:`CLI_MODULES` exposes
``register_cli(sub: argparse._SubParsersAction) -> None`` and attaches handlers with
``parser.set_defaults(func=_run)`` (``handler=`` is accepted too), where
``_run(args, out) -> int`` writes to ``out`` and returns the exit code.

Behaviour shared by all sub-commands:

* ``--format {text,md,json}`` is accepted before *or* after the sub-command (it is added
  to every sub-parser that does not define its own ``--format``); the default is
  ``None`` so each command picks its own (text for calculators, md for reports).
  Use :func:`output_format`, :func:`command_name` and :func:`emit` in handlers.
* ``PRAGMATIC_ARCH_DEBUG=1`` adds skip notes and tracebacks on stderr.
* Exit codes: 0 ok, 1 findings/lint failure (returned by handlers), 2 usage or
  configuration error, 130 interrupted.
* A feature module that does not exist yet (``ModuleNotFoundError`` naming the module
  itself or one of its packages) is skipped silently (incremental builds). Any other
  import failure prints a one-line warning, with a traceback when
  ``PRAGMATIC_ARCH_DEBUG=1``: ``cannot import name`` API mismatches and, importantly, a
  *present* module whose own imports are missing (otherwise its commands would vanish
  without a trace).
* ``pa.py hook <event>`` is fail-open: only the hook runtime is imported, and any
  usage error or exception exits 0 without output (details on stderr only in debug
  mode); an intentional block returned by the handler passes through unchanged.

Examples:
    >>> import io
    >>> main(["--version"], stdout=io.StringIO())
    0
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import os
import sys
import traceback
import types
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TextIO

from pragmatic_arch.core import clikit
from pragmatic_arch.core.clikit import (
    EXIT_FINDINGS,
    EXIT_INTERRUPTED,
    EXIT_OK,
    EXIT_USAGE,
    FORMAT_HELP,
    FORMATS,
    command_name,
    ensure_utf8,
    output_format,
)
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.version import __version__

CLI_MODULES: tuple[str, ...] = (
    "pragmatic_arch.calc.cli",
    "pragmatic_arch.adr.cli",
    "pragmatic_arch.decide.cli",
    "pragmatic_arch.domain.cli",
    "pragmatic_arch.review",
    "pragmatic_arch.stage",
    "pragmatic_arch.journey",
    "pragmatic_arch.doctor",
    "pragmatic_arch.hooks.runtime",
)
"""Feature modules contributing sub-commands, in help order."""

HOOK_MODULE = "pragmatic_arch.hooks.runtime"
"""The only module imported for ``pa.py hook ...`` (keeps hooks fast and isolated)."""

DEBUG_ENV = "PRAGMATIC_ARCH_DEBUG"
__all__ = [
    "CLI_MODULES",
    "DEBUG_ENV",
    "EXIT_FINDINGS",
    "EXIT_INTERRUPTED",
    "EXIT_OK",
    "EXIT_USAGE",
    "FORMATS",
    "HOOK_MODULE",
    "build_parser",
    "command_name",
    "debug_enabled",
    "emit",
    "is_absent_module",
    "is_hook_invocation",
    "main",
    "output_format",
]

_DESCRIPTION = (
    "pragmatic-arch: calculators, decision helpers, ADR tooling and repository analyzers "
    "for the 8-step method of Master Software Architecture by Maciej 'MJ' Jedrzejewski."
)

ImportModule = Callable[[str], types.ModuleType]
Warn = Callable[[str], None]


def debug_enabled(environ: Mapping[str, str]) -> bool:
    """Tell whether debug output is requested.

    Args:
        environ: Environment mapping.

    Returns:
        ``True`` when ``PRAGMATIC_ARCH_DEBUG`` is ``1``, ``true`` or ``yes``.
    """
    return environ.get(DEBUG_ENV, "").strip().lower() in {"1", "true", "yes"}


def is_hook_invocation(argv: Sequence[str]) -> bool:
    """Tell whether the first positional argument is ``hook``.

    Args:
        argv: Command-line arguments (without the program name).

    Returns:
        ``True`` for ``pa.py [--format X] hook ...``.
    """
    skip_value = False
    for arg in argv:
        if skip_value:
            skip_value = False
        elif arg == "--format":
            skip_value = True
        elif not arg.startswith("-"):
            return arg == "hook"
    return False


def emit(
    args: argparse.Namespace,
    out: TextIO,
    result: object,
    views: Mapping[str, str] | None = None,
) -> None:
    r"""Write a command result in the requested format (legacy alias of ``clikit.emit``).

    ``views`` maps a format (``text``/``md``) to pre-rendered output; its first key is
    the command's default format. JSON output is always the standard envelope around
    ``result``. A missing view falls back to the other view, then to JSON.

    Args:
        args: Parsed arguments (``format`` and the command path are read from it).
        out: Output stream.
        result: JSON-able result for ``--format json``.
        views: Pre-rendered outputs keyed by format, default format first.

    Examples:
        >>> import io
        >>> buf = io.StringIO()
        >>> emit(argparse.Namespace(format=None), buf, {"x": 1}, {"text": "x = 1\n"})
        >>> buf.getvalue()
        'x = 1\n'
    """
    rendered = dict(views or {})
    fmt = output_format(args, next(iter(rendered), "json"))
    body = rendered.get(fmt) or next(iter(rendered.values()), None)
    clikit.emit(out, command=command_name(args), fmt=fmt, result=result, text=body)


def is_absent_module(name: str, exc: ModuleNotFoundError) -> bool:
    """Tell whether an import failed because the feature module itself does not exist.

    Args:
        name: Dotted name of the feature module being imported.
        exc: The error raised while importing it.

    Returns:
        ``True`` when ``exc.name`` is ``name`` or one of its parent packages; ``False``
        when a module that ``name`` imports is missing (a real defect to report).

    Examples:
        >>> is_absent_module("pkg.cli", ModuleNotFoundError("x", name="pkg"))
        True
        >>> is_absent_module("pkg.cli", ModuleNotFoundError("x", name="pkg.helpers"))
        False
    """
    missing = exc.name or ""
    return bool(missing) and (name == missing or name.startswith(f"{missing}."))


def _load(name: str, import_module: ImportModule, warn: Warn, debug: bool) -> Any:
    """Import one feature module, reporting problems through ``warn``.

    Args:
        name: Dotted module name.
        import_module: Importer.
        warn: Sink for warnings.
        debug: Whether to include skip notes and tracebacks.

    Returns:
        The module, or ``None`` when it could not be imported.
    """
    try:
        return import_module(name)
    except Exception as exc:  # broken module or API mismatch: never disable the others
        if isinstance(exc, ModuleNotFoundError) and is_absent_module(name, exc):
            # Not built yet (incremental builds): stay quiet unless debugging.
            if debug:
                warn(f"skipping {name}: {exc}")
            return None
        warn(f"warning: could not load {name} ({type(exc).__name__}: {exc})")
        if debug:
            warn(traceback.format_exc().rstrip())
    return None


def _register(
    name: str,
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
    import_module: ImportModule,
    warn: Warn,
    debug: bool,
) -> None:
    """Let one feature module add its sub-commands.

    Args:
        name: Dotted module name.
        sub: Root sub-parser action.
        import_module: Importer.
        warn: Sink for warnings.
        debug: Whether to include tracebacks.
    """
    module = _load(name, import_module, warn, debug)
    if module is None:
        return
    register = getattr(module, "register_cli", None)
    if not callable(register):
        warn(f"warning: {name} has no register_cli()")
        return
    try:
        register(sub)
    except Exception as exc:  # keep the remaining commands usable
        warn(f"warning: register_cli of {name} failed ({type(exc).__name__}: {exc})")
        if debug:
            warn(traceback.format_exc().rstrip())


def _decorate(parser: argparse.ArgumentParser, path: tuple[str, ...]) -> None:
    """Give every sub-parser ``--format`` and remember its command path and parser.

    Args:
        parser: Parser whose sub-parsers are decorated (recursively).
        path: Command path of ``parser``.
    """
    parser.set_defaults(_pa_command=" ".join(path), _pa_parser=parser)
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        seen: set[int] = set()
        for name, child in action.choices.items():
            if id(child) in seen:  # aliases point at the same parser
                continue
            seen.add(id(child))
            options = child._option_string_actions
            if "--format" not in options:
                child.add_argument(
                    "--format", choices=FORMATS, default=argparse.SUPPRESS, help=FORMAT_HELP
                )
            if "--now" not in options:
                child.add_argument("--now", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
            _decorate(child, (*path, name))


def build_parser(
    modules: Sequence[str] = CLI_MODULES,
    *,
    import_module: ImportModule = importlib.import_module,
    warn: Warn = lambda _message: None,
    debug: bool = False,
) -> argparse.ArgumentParser:
    """Build the root parser and let feature modules register their commands.

    Args:
        modules: Feature modules to load.
        import_module: Importer (injected in tests).
        warn: Sink for load warnings.
        debug: Whether to report skipped modules and tracebacks.

    Returns:
        The configured parser.
    """
    parser = argparse.ArgumentParser(
        prog="pa.py",
        description=_DESCRIPTION,
        epilog=(
            "Exit codes: 0 ok, 1 findings at/above --fail-on or lint failure, 2 usage/config, "
            "3 incomplete review (scan/review --fail-on: an analyzer crashed or failed to load)."
        ),
    )
    parser.add_argument("--format", choices=FORMATS, default=None, help=FORMAT_HELP)
    parser.add_argument("--now", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"pragmatic-arch {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>", title="commands")
    for name in modules:
        _register(name, sub, import_module, warn, debug)
    _decorate(parser, ())
    return parser


def _exit_code(exc: SystemExit) -> int:
    """Convert a ``SystemExit`` payload into an exit status.

    Args:
        exc: The exception raised by argparse or a handler.

    Returns:
        Integer status (``None`` → 0, non-integers → 2).
    """
    if exc.code is None:
        return EXIT_OK
    return exc.code if isinstance(exc.code, int) else EXIT_USAGE


def _dispatch(
    args: argparse.Namespace, stdout: TextIO, stderr: TextIO, *, debug: bool, failure: int
) -> int:
    """Run the selected handler, mapping exceptions to exit codes.

    Args:
        args: Parsed arguments.
        stdout: Output stream handed to the handler.
        stderr: Error stream.
        debug: Whether to print tracebacks.
        failure: Status for errors (2 normally, 0 for fail-open hook invocations).

    Returns:
        The handler's status, or ``failure`` when it could not run to completion.
    """
    handler = getattr(args, "func", None) or getattr(args, "handler", None)
    if handler is None:
        args._pa_parser.print_help(stderr)
        return failure
    try:
        status = handler(args, stdout)
    except ConfigError as exc:
        stderr.write(f"pa: error: {exc}\n")
        return failure
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED if failure else EXIT_OK
    except SystemExit as exc:
        return _exit_code(exc) if failure else EXIT_OK
    except Exception as exc:  # report instead of a raw traceback; details in debug
        stderr.write(f"pa: error: {type(exc).__name__}: {exc}\n")
        if debug:
            stderr.write(traceback.format_exc())
        return failure
    return EXIT_OK if status is None else int(status)


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    import_module: ImportModule = importlib.import_module,
    modules: Sequence[str] | None = None,
) -> int:
    """Parse arguments, dispatch to the feature handler and return the exit status.

    Args:
        argv: Arguments without the program name (``sys.argv[1:]`` when ``None``).
        stdout: Output stream (``sys.stdout`` when ``None``).
        stderr: Error stream (``sys.stderr`` when ``None``).
        import_module: Importer for feature modules (injected in tests).
        modules: Feature modules to load; by default only the hook runtime for
            ``hook`` invocations and :data:`CLI_MODULES` otherwise.

    Returns:
        Process exit status.
    """
    args_list = list(sys.argv[1:] if argv is None else argv)
    out = ensure_utf8(sys.stdout if stdout is None else stdout)
    err = ensure_utf8(sys.stderr if stderr is None else stderr)
    debug = debug_enabled(os.environ)
    hook = is_hook_invocation(args_list)
    # Hooks must stay silent and never block by accident: swallow diagnostics and turn
    # every failure into exit 0 (fail-open). Intentional blocks come from the handler.
    diag: TextIO = err if debug or not hook else io.StringIO()
    failure = EXIT_OK if hook else EXIT_USAGE
    selected = modules if modules is not None else ((HOOK_MODULE,) if hook else CLI_MODULES)

    def warn(message: str) -> None:
        diag.write(f"pa: {message}\n")

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(diag):
        parser = build_parser(selected, import_module=import_module, warn=warn, debug=debug)
        try:
            args = parser.parse_args(args_list)
        except SystemExit as exc:
            status = _exit_code(exc)
            return failure if status else status
        return _dispatch(args, out, diag, debug=debug, failure=failure)
