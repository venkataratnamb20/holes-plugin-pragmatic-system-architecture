r"""Shared building blocks for every ``pa`` sub-command (one envelope writer, one clock).

Feature modules register sub-parsers with ``parents=[common_parent()]`` so ``--format``
(and the hidden ``--now``) are accepted after the sub-command, write output with
:func:`emit`, and read the clock with :func:`resolve_now`::

    def register_cli(sub: SubParsers) -> None:
        p = sub.add_parser("downtime", parents=[common_parent()], help="...")
        p.set_defaults(func=_run)

    def _run(args, out) -> int:
        emit(out, command="sla downtime", fmt=output_format(args, "text"),
             result={"minutes": 525.6}, text="525.6 min/year\n")
        return EXIT_OK

Examples:
    >>> import io
    >>> buf = io.StringIO()
    >>> emit(buf, command="x", fmt="text", result={"a": 1}, text="a = 1\n")
    >>> buf.getvalue()
    'a = 1\n'
"""

from __future__ import annotations

import argparse
import io
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import TextIO, TypeAlias

from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.render import envelope, to_json

SubParsers: TypeAlias = "argparse._SubParsersAction[argparse.ArgumentParser]"
"""Type of the object handed to ``register_cli``."""

FORMATS: tuple[str, ...] = ("text", "md", "json")
EXIT_OK, EXIT_FINDINGS, EXIT_USAGE, EXIT_INTERRUPTED = 0, 1, 2, 130
EXIT_INCOMPLETE = 3
"""``scan``/``review`` with ``--fail-on``: an analyzer crashed or failed to load."""
NOW_ENV = "PRAGMATIC_ARCH_NOW"
"""Clock override (Unix epoch or ISO-8601) for reproducible runs and evals."""
FORMAT_HELP = "output format (default depends on the command: text or md)"


def common_parent() -> argparse.ArgumentParser:
    """Return a parent parser with the options every sub-command accepts.

    ``--format`` defaults to "not given" (``argparse.SUPPRESS``) so a value given before
    the sub-command survives; ``--now`` is hidden (tests and evals).

    Returns:
        A parser to pass in ``parents=[...]``.
    """
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--format", choices=FORMATS, default=argparse.SUPPRESS, help=FORMAT_HELP)
    parent.add_argument("--now", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    return parent


def output_format(args: argparse.Namespace, default: str) -> str:
    """Resolve the output format for a handler.

    Args:
        args: Parsed arguments.
        default: Format to use when ``--format`` was not given.

    Returns:
        ``text``, ``md`` or ``json``.
    """
    return getattr(args, "format", None) or default


def command_name(args: argparse.Namespace) -> str:
    """Return the full sub-command path recorded by the CLI root, e.g. ``"sla downtime"``.

    Args:
        args: Parsed arguments.

    Returns:
        Space-separated canonical command names (empty at the root).
    """
    return str(getattr(args, "_pa_command", ""))


def emit(out: TextIO, *, command: str, fmt: str, result: object, text: str | None = None) -> None:
    """Write a command result: the JSON envelope for ``json``, else the given text.

    Args:
        out: Output stream.
        command: Sub-command path for the envelope.
        fmt: ``text``, ``md`` or ``json``.
        result: JSON-compatible result (always used for ``json``).
        text: Pre-rendered text or Markdown; ``None`` falls back to the envelope.
    """
    if fmt == "json" or text is None:
        out.write(to_json(envelope(command, result)) + "\n")
    else:
        out.write(text)


def parse_now(raw: str) -> datetime:
    """Parse a clock override (Unix epoch seconds or ISO-8601; naive means UTC).

    Args:
        raw: Value of ``--now`` or ``PRAGMATIC_ARCH_NOW``.

    Returns:
        Timezone-aware UTC datetime.

    Raises:
        ConfigError: When the value cannot be parsed.
    """
    text = raw.strip()
    try:
        if text.replace(".", "", 1).isdigit():
            return datetime.fromtimestamp(float(text), tz=timezone.utc)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ConfigError(f"{NOW_ENV}: expected epoch seconds or ISO-8601, got {raw!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def resolve_now(args: argparse.Namespace | None, env: Mapping[str, str]) -> datetime:
    """Return the clock for a command: ``--now``, else ``PRAGMATIC_ARCH_NOW``, else now.

    Args:
        args: Parsed arguments (may be ``None``).
        env: Environment mapping.

    Returns:
        Timezone-aware UTC datetime.

    Raises:
        ConfigError: When an override is not a valid time.
    """
    raw = getattr(args, "now", None) or env.get(NOW_ENV)
    return parse_now(raw) if raw else datetime.now(timezone.utc)


def ensure_utf8(stream: TextIO) -> TextIO:
    """Switch a real text stream to UTF-8 with replacement (Windows cp1252 consoles).

    Args:
        stream: Output stream; non-``TextIOWrapper`` streams are left alone.

    Returns:
        The same stream.
    """
    if isinstance(stream, io.TextIOWrapper):
        stream.reconfigure(encoding="utf-8", errors="replace")
    return stream
