"""CLI edge for Book Step 2: ``pa context-map validate|render`` and ``pa board lint|render``.

This is the only module of the package that touches the disk: it locates and reads
the artifacts, then hands text to the pure linters and renderers.

* ``pa context-map validate [--file PATH] [--path ROOT] [--fail-on LEVEL]`` checks a
  ``context-map.json`` (or a Markdown file holding a ``pragmatic-arch domain`` block)
  against the ``CTX-`` rules; without ``--file`` it looks for
  ``<docs_dir>/domain/context-map.json``, ``<docs_dir>/context-map.json``, then any
  ``domain`` block under ``docs_dir``. Exit 1 when a finding reaches ``--fail-on``
  (default ``medium``).
* ``pa context-map render`` prints a Mermaid flowchart plus Markdown tables (``--format
  text`` prints the bare Mermaid source).
* ``pa board lint FILE [--kind auto|board|story] [--processes FILE] [--fail-on LEVEL]``
  lints an Event Storming board or a domain story (exit 0 with warnings by default).
  The kickoff process list comes from the file's own ``## Processes`` section, else
  ``--processes``, else a companion ``case-profile.md`` / ``context-map.json`` /
  ``context-map.md`` in the same directory or the one above.
* ``pa board render FILE`` prints the board or story as Mermaid.
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from pragmatic_arch.core.artifacts import find_blocks, parse_blocks
from pragmatic_arch.core.clikit import (
    EXIT_FINDINGS,
    EXIT_OK,
    SubParsers,
    command_name,
    common_parent,
    emit,
    output_format,
)
from pragmatic_arch.core.config import load_config
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.fs import DiskSource
from pragmatic_arch.core.model import Finding, Severity, at_least
from pragmatic_arch.core.render import (
    METHOD_CREDIT,
    finding_to_dict,
    findings_markdown,
    findings_text,
)
from pragmatic_arch.domain.context_map import map_to_dict
from pragmatic_arch.domain.context_map_lint import MapReport, unreadable, validate_map
from pragmatic_arch.domain.context_map_render import render_markdown, render_mermaid
from pragmatic_arch.domain.coverage import ProcessRef
from pragmatic_arch.domain.mermaid import fence
from pragmatic_arch.domain.report import report_markdown, report_text, report_to_dict
from pragmatic_arch.domain.workshop import (
    COMPANIONS,
    FORMAT_HELP,
    KINDS,
    lint_document,
    processes_from_source,
    render_document,
)

FAIL_ON_CHOICES: tuple[str, ...] = ("high", "medium", "low", "none")
MAP_CANDIDATES: tuple[str, ...] = ("domain/context-map.json", "context-map.json")
"""Context-map locations tried under ``docs_dir`` when ``--file`` is not given."""


@dataclass(frozen=True)
class MapSource:
    """A context map read from disk.

    Attributes:
        path: Display path (as given, or relative to the repository root).
        text: Raw text (for line numbers).
        data: Decoded JSON object, or ``None`` when unreadable.
        error: Why ``data`` is ``None``.
    """

    path: str
    text: str
    data: object = None
    error: str | None = None


def _read(path: Path, what: str) -> str:
    """Read a text file safely (bounded, no symlink escape).

    Args:
        path: File path.
        what: Option name for the error message.

    Returns:
        File text.

    Raises:
        ConfigError: When the path is not a regular file.
    """
    if not path.is_file():
        raise ConfigError(f"{what} {path.as_posix()!r} is not a file")
    return DiskSource(path.parent).read(path.name)


def read_map(path: Path, display: str) -> MapSource:
    """Read a context map from JSON or from a Markdown ``domain`` block.

    Args:
        path: File path.
        display: Path shown in findings.

    Returns:
        The source (with ``error`` set when nothing could be decoded).

    Raises:
        ConfigError: When the file does not exist.
    """
    text = _read(path, "--file")
    if path.suffix.lower() == ".json":
        try:
            return MapSource(display, text, json.loads(text))
        except ValueError as exc:
            return MapSource(display, text, error=f"invalid JSON ({exc})")
    block = next((b for b in parse_blocks(text, path=display) if b.kind == "domain"), None)
    if block is None:
        return MapSource(display, text, error="no 'pragmatic-arch domain' block found")
    return MapSource(display, text, block.data, block.error)


def locate_map(root: Path, env: Mapping[str, str]) -> MapSource:
    """Find the project's context map.

    Args:
        root: Repository root.
        env: Environment (configuration policy).

    Returns:
        The first map found.

    Raises:
        ConfigError: When none exists (or the configuration is invalid).
    """
    if not root.is_dir():
        raise ConfigError(f"--path {root.as_posix()!r} is not a directory")
    docs = load_config(root, env).docs_dir.rstrip("/")
    for rel in MAP_CANDIDATES:
        candidate = root / docs / rel
        if candidate.is_file():
            return read_map(candidate, f"{docs}/{rel}")
    for block in find_blocks(root, docs).get("domain", ()):
        if block.data is not None:
            return MapSource(block.path, DiskSource(root).read(block.path), block.data)
    raise ConfigError(
        f"no context map found under {docs}/ (pass --file or create {docs}/{MAP_CANDIDATES[0]})"
    )


def _map_source(args: argparse.Namespace) -> MapSource:
    """Resolve the map for ``context-map`` commands.

    Args:
        args: Parsed arguments.

    Returns:
        The source.
    """
    if args.file:
        return read_map(Path(args.file), Path(args.file).as_posix())
    return locate_map(Path(args.path), os.environ)


def _validate(source: MapSource) -> MapReport:
    """Validate a source (an undecodable source yields one ``CTX-SCHEMA`` finding).

    Args:
        source: Map source.

    Returns:
        The report.
    """
    if source.error is not None:
        return unreadable(source.path, source.error)
    return validate_map(source.data, path=source.path, text=source.text)


def _exit_status(findings: tuple[Finding, ...], fail_on: str) -> int:
    """Map findings to an exit status.

    Args:
        findings: Findings.
        fail_on: ``high``, ``medium``, ``low`` or ``none``.

    Returns:
        1 when a finding reaches the threshold, else 0.
    """
    if fail_on == "none":
        return EXIT_OK
    hit = any(at_least(f.severity, Severity(fail_on)) for f in findings)
    return EXIT_FINDINGS if hit else EXIT_OK


def _run_validate(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa context-map validate``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status.
    """
    source = _map_source(args)
    report = _validate(source)
    counts = report.summary()
    tally = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items())
    fmt = output_format(args, "md")
    if fmt == "text":
        text = f"context-map {source.path}: {tally}\n" + findings_text(report.findings)
    else:
        text = (
            f"# Context map validation: `{source.path}`\n\n{tally}.\n\n## Findings\n\n"
            f"{findings_markdown(report.findings)}\n---\n\n{METHOD_CREDIT}\n"
        )
    result = {
        "path": source.path,
        "summary": counts,
        "findings": [finding_to_dict(f) for f in report.findings],
        "map": map_to_dict(report.map),
    }
    emit(out, command=command_name(args), fmt=fmt, result=result, text=text)
    return _exit_status(report.findings, args.fail_on)


def _run_render(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa context-map render``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status 0.

    Raises:
        ConfigError: When the map cannot be decoded.
    """
    source = _map_source(args)
    if source.error is not None:
        raise ConfigError(f"{source.path}: {source.error}")
    report = _validate(source)
    serious = sum(1 for f in report.findings if at_least(f.severity, Severity.MEDIUM))
    markdown = render_markdown(report.map)
    if serious:
        markdown += (
            f"\n> `pa context-map validate` reports {serious} problem(s) at medium "
            "severity or above.\n"
        )
    mermaid = render_mermaid(report.map)
    fmt = output_format(args, "md")
    result = {"path": source.path, "mermaid": mermaid, "markdown": markdown, "problems": serious}
    emit(
        out,
        command=command_name(args),
        fmt=fmt,
        result=result,
        text=mermaid if fmt == "text" else markdown,
    )
    return EXIT_OK


def companion_processes(path: Path) -> tuple[tuple[ProcessRef, ...], str]:
    """Look for a kickoff process list beside a workshop file (or one directory up).

    Args:
        path: Board or story file.

    Returns:
        ``(processes, source path)``; empty when nothing was found.
    """
    folder = path.parent
    for directory in dict.fromkeys((folder, folder.parent)):
        source = DiskSource(directory)
        for name in COMPANIONS:
            found = processes_from_source(name, source.read(name))
            if found:
                return found, (directory / name).as_posix()
    return (), ""


def _workshop_input(args: argparse.Namespace) -> tuple[str, str]:
    """Read the board or story named on the command line.

    Args:
        args: Parsed arguments.

    Returns:
        ``(display path, text)``.
    """
    path = Path(args.file)
    return path.as_posix(), _read(path, "FILE")


def _run_lint(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa board lint``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status.
    """
    display, text = _workshop_input(args)
    if args.processes:
        listing = Path(args.processes)
        processes = processes_from_source(listing.name, _read(listing, "--processes"))
        source = listing.as_posix()
    else:
        processes, source = companion_processes(Path(args.file))
    report = lint_document(display, text, kind=args.kind, processes=processes, source=source)
    fmt = output_format(args, "md")
    rendered = report_text(report) if fmt == "text" else report_markdown(report)
    emit(out, command=command_name(args), fmt=fmt, result=report_to_dict(report), text=rendered)
    return _exit_status(report.findings, args.fail_on)


def _run_board_render(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa board render``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status 0.
    """
    display, text = _workshop_input(args)
    kind, mermaid = render_document(display, text, kind=args.kind)
    fmt = output_format(args, "md")
    emit(
        out,
        command=command_name(args),
        fmt=fmt,
        result={"path": display, "kind": kind, "mermaid": mermaid},
        text=mermaid if fmt == "text" else fence(mermaid),
    )
    return EXIT_OK


def _map_options(parser: argparse.ArgumentParser) -> None:
    """Add the options shared by the ``context-map`` actions.

    Args:
        parser: Action parser.
    """
    parser.add_argument(
        "--file",
        help="context-map.json, or a Markdown file with a "
        "'pragmatic-arch domain' block (default: search docs_dir)",
    )
    parser.add_argument("--path", default=".", help="repository root (default: .)")


def _fail_on(parser: argparse.ArgumentParser, default: str) -> None:
    """Add ``--fail-on``.

    Args:
        parser: Action parser.
        default: Default threshold.
    """
    parser.add_argument(
        "--fail-on",
        choices=FAIL_ON_CHOICES,
        default=default,
        help=f"exit 1 when a finding has this severity or higher (default: {default})",
    )


def register_cli(sub: SubParsers) -> None:
    """Register ``context-map validate|render`` and ``board lint|render``.

    Args:
        sub: Root sub-parser action.
    """
    raw = argparse.RawDescriptionHelpFormatter
    cmap = sub.add_parser(
        "context-map",
        help="validate or render the Step-2 context map (subdomains, contexts, relations)",
        description="Book Step 2: check context-map.json (or a 'pragmatic-arch domain' "
        "block) against the strategic-design rules, or render it as Mermaid.",
    )
    actions = cmap.add_subparsers(dest="context_map_action", metavar="<action>", title="actions")
    validate = actions.add_parser(
        "validate",
        parents=[common_parent()],
        help="check the map against the CTX- rules",
        description="Validate a context map: schema, references, pattern sides, ACL vs "
        "conformist, customer/supplier loops, classification vs sourcing and chart.",
    )
    _map_options(validate)
    _fail_on(validate, "medium")
    validate.set_defaults(func=_run_validate)
    render = actions.add_parser(
        "render",
        parents=[common_parent()],
        help="Mermaid flowchart + Markdown tables",
        description="Render the context map as a Mermaid flowchart (U/D labels, pattern "
        "badges) and tables; --format text prints only the Mermaid source.",
    )
    _map_options(render)
    render.set_defaults(func=_run_render)

    board = sub.add_parser(
        "board",
        help="lint or render Event Storming boards (*.board.md) and domain stories (*.story.md)",
        description="Book Step 2 workshop artifacts.\n\n" + FORMAT_HELP,
        formatter_class=raw,
    )
    board_actions = board.add_subparsers(dest="board_action", metavar="<action>", title="actions")
    lint = board_actions.add_parser(
        "lint",
        parents=[common_parent()],
        help="lint a board or a story",
        description="Lint an Event Storming board or a domain story (ES-/DS- rules) and "
        "check discovery coverage against the kickoff process list.\n\n" + FORMAT_HELP,
        formatter_class=raw,
    )
    lint.add_argument("file", help="*.board.md or *.story.md file")
    lint.add_argument("--kind", choices=KINDS, default="auto", help="file type (default: auto)")
    lint.add_argument(
        "--processes",
        help="file with the kickoff process list ('## Processes' "
        "section, domain block or context-map.json)",
    )
    _fail_on(lint, "none")
    lint.set_defaults(func=_run_lint)
    show = board_actions.add_parser(
        "render",
        parents=[common_parent()],
        help="render a board or a story as Mermaid",
        description="Render an Event Storming board (lanes as subgraphs) or a domain story "
        "(actors, numbered activities, groups) as a Mermaid flowchart.\n\n" + FORMAT_HELP,
        formatter_class=raw,
    )
    show.add_argument("file", help="*.board.md or *.story.md file")
    show.add_argument("--kind", choices=KINDS, default="auto", help="file type (default: auto)")
    show.set_defaults(func=_run_board_render)
