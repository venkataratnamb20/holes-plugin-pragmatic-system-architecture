#!/usr/bin/env python3
"""pragmatic-arch command-line entry point.

Commands, skills and hooks invoke it through the POSIX launcher, which picks a suitable
interpreter (``python3``, ``python`` or ``py -3``)::

    sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" review --path .

It also runs directly with any interpreter >= 3.10, from any working directory.

The script puts its own directory first on ``sys.path`` (so the bundled, stdlib-only
``pragmatic_arch`` package is always the one imported) and delegates to
:func:`pragmatic_arch.cli.main`. On an older interpreter it prints a clear message and
exits 2 -- except for ``hook`` invocations, which stay fail-open and exit 0 silently.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

MIN_PYTHON = (3, 10)


def too_old(version_info: Sequence[int], argv: Sequence[str]) -> int | None:
    """Return the exit status to use on an unsupported interpreter, else ``None``.

    Args:
        version_info: ``sys.version_info``-like sequence.
        argv: Command-line arguments without the program name.

    Returns:
        ``None`` when the interpreter is supported, otherwise 0 for hooks or 2.
    """
    found = (int(version_info[0]), int(version_info[1]))
    if found >= MIN_PYTHON:
        return None
    if "hook" in argv[:3]:
        return 0
    wanted = ".".join(map(str, MIN_PYTHON))
    sys.stderr.write(f"pragmatic-arch needs Python {wanted}+; found {found[0]}.{found[1]}\n")
    return 2


def run(argv: Sequence[str] | None = None) -> int:
    """Prepare ``sys.path`` and run the CLI.

    Args:
        argv: Arguments without the program name (``sys.argv[1:]`` when ``None``).

    Returns:
        Process exit status.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    status = too_old((sys.version_info[0], sys.version_info[1]), args)
    if status is not None:
        return status
    here = str(Path(__file__).resolve().parent)
    if sys.path[:1] != [here]:
        sys.path.insert(0, here)
    from pragmatic_arch.cli import main  # noqa: PLC0415 - sys.path must be prepared first

    return main(args)


if __name__ == "__main__":
    sys.exit(run())
