"""``pa adr``: the Architecture Decision Log commands (book Step 7).

Sub-commands::

    pa adr init      [--record-format md|adoc|txt] [--dir PATH] [--path ROOT]
    pa adr new       "<title>" [--supersedes N[,N]] [--drivers QA-1,FR-2] [--record-format F]
    pa adr supersede N "<title>" [--drivers ...] [--record-format F]
    pa adr lint      [--strict-book] [--git-immutability]
    pa adr index
    pa adr list

The log directory is ``--dir`` (relative to ``--path``), else config ``adr_dir``, else the
first existing ``architecture-decision-log/``, ``docs/adr/``, ``docs/decisions/``,
``doc/adr/``, ``adr/``, else ``architecture-decision-log/``. For ``init``/``new``/
``supersede``, ``--format md|adoc|txt`` also selects the record format (``--format json``
selects JSON output). Exit codes: 0 ok, 1 lint errors, 2 usage or configuration error.

Examples:
    >>> import argparse
    >>> root = argparse.ArgumentParser()
    >>> register_cli(root.add_subparsers())
    >>> root.parse_args(["adr", "lint", "--strict-book"]).strict_book
    True
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import TextIO

from pragmatic_arch.adr.index import (
    README,
    index_rows,
    list_markdown,
    list_text,
    merge_readme,
    rows_to_json,
)
from pragmatic_arch.adr.lint import LintOptions, is_error, lint, summarize
from pragmatic_arch.adr.ops import (
    PlannedFile,
    dominant_format,
    parse_drivers_arg,
    parse_supersedes_arg,
    plan_init,
    plan_new,
    today,
)
from pragmatic_arch.adr.store import (
    AdrLog,
    create_file,
    git_history,
    known_drivers,
    load_log,
    read_utf8,
    resolve_dir,
    write_if_changed,
)
from pragmatic_arch.adr.template import FORMATS
from pragmatic_arch.core.clikit import (
    EXIT_FINDINGS,
    EXIT_OK,
    NOW_ENV,
    SubParsers,
    command_name,
    common_parent,
    emit,
    output_format,
    parse_now,
)
from pragmatic_arch.core.config import Config, load_config
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.gitio import make_runner
from pragmatic_arch.core.model import Finding
from pragmatic_arch.core.render import finding_to_dict, findings_markdown, findings_text
from pragmatic_arch.core.suppress import load_baseline, partition

__all__ = ["register_cli"]

_WRITER_FORMATS = ("text", "json", *FORMATS)


def _location_parent() -> argparse.ArgumentParser:
    """Return the ``--dir``/``--path`` options shared by every ``adr`` command.

    Returns:
        Parent parser.
    """
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--dir",
        default=None,
        help="decision-log directory (default: config adr_dir, an existing ADR folder, "
        "else architecture-decision-log)",
    )
    parent.add_argument("--path", default=".", help="repository root (default: .)")
    return parent


def _writer_parent() -> argparse.ArgumentParser:
    """Return the options of the commands that create records.

    Returns:
        Parent parser (``--format`` also accepts record formats).
    """
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--format",
        choices=_WRITER_FORMATS,
        default=argparse.SUPPRESS,
        help="output text or json; md, adoc or txt select the record format",
    )
    parent.add_argument(
        "--record-format",
        choices=FORMATS,
        default=None,
        help="record file format (default: the log's dominant format, else md)",
    )
    parent.add_argument("--now", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    return parent


def _drivers_option(parser: argparse.ArgumentParser) -> None:
    """Add ``--drivers``.

    Args:
        parser: Sub-command parser.
    """
    parser.add_argument(
        "--drivers",
        action="append",
        default=[],
        metavar="ID[,ID]",
        help="driver ids that forced the decision, e.g. QA-1,FR-2 (repeatable)",
    )


def register_cli(sub: SubParsers) -> None:
    """Register ``pa adr`` and its sub-commands.

    Args:
        sub: Root sub-parser action.
    """
    adr = sub.add_parser(
        "adr",
        help="Architecture Decision Log: init, new, supersede, lint, index, list",
        description="Keep the book's Architecture Decision Log: one numbered, immutable "
        "record per decision (Step 7). Records are never edited; supersede them instead.",
    )
    commands = adr.add_subparsers(dest="adr_command", metavar="<adr-command>", title="commands")
    location, writer, common = _location_parent(), _writer_parent(), common_parent()

    init = commands.add_parser(
        "init",
        parents=[writer, location],
        help="create the log with 0001-record-architecture-decisions (idempotent)",
        description="Create the decision-log directory and record 0001 (the decision to "
        "keep a log). Does nothing when the log already has records.",
    )
    init.set_defaults(func=_run_init)

    new = commands.add_parser(
        "new",
        parents=[writer, location],
        help="create the next numbered record from the book template",
        description="Create record max+1 with Title, Date, Problem, Decision, Consequences "
        "(Pros/Cons) and Considered alternatives. Starts the log with record 0001 when it "
        "is empty. Never edits existing records.",
    )
    new.add_argument("title", help="short sentence-case title, e.g. 'Use db schema per module'")
    new.add_argument(
        "--supersedes",
        action="append",
        default=[],
        metavar="N[,N]",
        help="numbers of the records this decision replaces (repeatable)",
    )
    _drivers_option(new)
    new.set_defaults(func=_run_new)

    supersede = commands.add_parser(
        "supersede",
        parents=[writer, location],
        help="create a new record that replaces record N (N is never edited)",
        description="Create the next record pre-linked with 'Supersedes: N'. The old "
        "record stays untouched; the index shows it as superseded.",
    )
    supersede.add_argument("number", help="record to supersede, e.g. 3, 0003 or ADR-0003")
    supersede.add_argument("title", help="title of the new decision")
    _drivers_option(supersede)
    supersede.set_defaults(func=_run_supersede)

    check = commands.add_parser(
        "lint",
        parents=[common, location],
        help="check records against the book's ADR format",
        description="Check file names, numbering, title headings, ISO dates, required "
        "sections (Problem/Context, Decision, Consequences), cons and considered "
        "alternatives (warnings), Supersedes targets and driver links. Exit 1 on errors.",
    )
    check.add_argument(
        "--strict-book",
        action="store_true",
        help="enforce the book's naming strictly; skip plugin-added driver checks",
    )
    check.add_argument(
        "--git-immutability",
        action="store_true",
        help="flag records edited after their first commit (beyond typo-size changes)",
    )
    check.set_defaults(func=_run_lint)

    index = commands.add_parser(
        "index",
        parents=[common, location],
        help="(re)generate the README.md table of records",
        description=f"Write the record table into {README} inside the log, between marker "
        "comments; text outside the markers is kept.",
    )
    index.set_defaults(func=_run_index)

    listing = commands.add_parser(
        "list",
        parents=[common, location],
        help="list records: number, title, date, supersede links",
        description="List the records of the decision log.",
    )
    listing.set_defaults(func=_run_list)


def _locate(args: argparse.Namespace) -> tuple[Path, Config, AdrLog]:
    """Resolve the repository root, configuration and the log.

    Args:
        args: Parsed arguments.

    Returns:
        ``(root, config, log)``.

    Raises:
        ConfigError: When ``--path`` is not a directory or the config is invalid.
    """
    root = Path(args.path)
    if not root.is_dir():
        raise ConfigError(f"--path {args.path!r} is not a directory")
    cfg = load_config(root, os.environ)
    return root, cfg, load_log(root, resolve_dir(root, cfg, args.dir))


def _decision_date(args: argparse.Namespace) -> str:
    """Return today's decision date, honouring ``--now`` / ``PRAGMATIC_ARCH_NOW``.

    Args:
        args: Parsed arguments.

    Returns:
        ISO date.
    """
    raw = getattr(args, "now", None) or os.environ.get(NOW_ENV)
    return today(parse_now(raw) if raw else None, lambda: datetime.now().astimezone())


def _record_format(args: argparse.Namespace, log: AdrLog) -> str:
    """Pick the record format: ``--record-format`` > ``--format md|adoc|txt`` > the log's.

    Args:
        args: Parsed arguments.
        log: Current log.

    Returns:
        ``md``, ``adoc`` or ``txt``.
    """
    chosen = args.record_format or getattr(args, "format", None)
    return chosen if chosen in FORMATS else dominant_format(log.records)


def _shown(log: AdrLog, name: str = "") -> str:
    """Display a path inside the log.

    Args:
        log: Log.
        name: File name, or "" for the directory itself.

    Returns:
        POSIX path.
    """
    parts = [p for p in (log.display, name) if p]
    return "/".join(parts) or "."


def _write_planned(
    args: argparse.Namespace, out: TextIO, log: AdrLog, planned: Sequence[PlannedFile]
) -> int:
    """Create planned files and report them.

    Args:
        args: Parsed arguments.
        out: Output stream.
        log: Log the files belong to.
        planned: Files to create.

    Returns:
        Exit status 0.
    """
    for item in planned:
        create_file(log.directory / item.filename, item.text)
    created = [_shown(log, p.filename) for p in planned]
    if created:
        text = "".join(f"Created {path}\n" for path in created)
    else:
        text = (
            f"Decision log {_shown(log)} already has {len(log.records)} record(s); nothing to do.\n"
        )
    result = {
        "dir": _shown(log),
        "created": created,
        "records": len(log.records) + len(planned),
        "number": planned[-1].number if planned else None,
        "title": planned[-1].title if planned else None,
    }
    fmt = "json" if getattr(args, "format", None) == "json" else "text"
    emit(out, command=command_name(args), fmt=fmt, result=result, text=text)
    return EXIT_OK


def _run_init(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa adr init``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status.
    """
    _, _, log = _locate(args)
    planned = plan_init(log.records, date=_decision_date(args), fmt=_record_format(args, log))
    return _write_planned(args, out, log, planned)


def _run_new(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa adr new``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status.
    """
    return _create(args, out, parse_supersedes_arg(args.supersedes))


def _run_supersede(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa adr supersede``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status.

    Raises:
        ConfigError: When the number argument is not exactly one record number.
    """
    numbers = parse_supersedes_arg([args.number])
    if len(numbers) != 1:
        raise ConfigError(f"supersede: expected one record number, got {args.number!r}")
    return _create(args, out, numbers)


def _create(args: argparse.Namespace, out: TextIO, supersedes: tuple[int, ...]) -> int:
    """Plan and write a new record.

    Args:
        args: Parsed arguments.
        out: Output stream.
        supersedes: Records the new one replaces.

    Returns:
        Exit status.
    """
    _, _, log = _locate(args)
    planned = plan_new(
        log.records,
        title=args.title,
        date=_decision_date(args),
        fmt=_record_format(args, log),
        supersedes=supersedes,
        drivers=parse_drivers_arg(args.drivers),
    )
    return _write_planned(args, out, log, planned)


def _lint_options(
    args: argparse.Namespace, root: Path, cfg: Config, log: AdrLog
) -> tuple[LintOptions, tuple[str, ...]]:
    """Gather lint inputs from disk and git.

    Args:
        args: Parsed arguments.
        root: Repository root.
        cfg: Configuration.
        log: Log.

    Returns:
        ``(options, notes)``.
    """
    history: dict[str, tuple[str, str]] = {}
    notes: tuple[str, ...] = ()
    if args.git_immutability and log.records:
        names = [r.filename for r in log.records if r.readable]
        history, notes = git_history(make_runner(log.directory), names, log.texts)
    drivers = None if args.strict_book else known_drivers(root, cfg.docs_dir)
    return LintOptions(args.strict_book, drivers, history), notes


def _run_lint(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa adr lint``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status: 1 when any error (MEDIUM or worse) remains after suppressions.
    """
    root, cfg, log = _locate(args)
    options, notes = _lint_options(args, root, cfg, log)
    findings = lint(log.records, directory=log.display, exists=log.exists, options=options)
    texts = {_shown(log, name): text for name, text in log.texts.items()}
    kept, dropped = partition(findings, snapshot_from_texts(texts), cfg, load_baseline(root))
    errors, warnings = summarize(kept)
    summary = (
        f"Checked {len(log.records)} record(s) in {_shown(log)}: "
        f"{errors} error(s), {warnings} warning(s)"
        + (f", {sum(dropped.values())} suppressed" if dropped else "")
        + ".\n"
    )
    result = {
        "dir": _shown(log),
        "exists": log.exists,
        "records": len(log.records),
        "strict_book": args.strict_book,
        "git_immutability": args.git_immutability,
        "errors": errors,
        "warnings": warnings,
        "suppressed": dropped,
        "notes": list(notes),
        "findings": [finding_to_dict(f) for f in kept],
    }
    emit(out, command=command_name(args), fmt=output_format(args, "text"), result=result,
         text=_lint_view(output_format(args, "text"), kept, notes, summary))  # fmt: skip
    return EXIT_FINDINGS if any(is_error(f) for f in kept) else EXIT_OK


def _lint_view(fmt: str, findings: Sequence[Finding], notes: Sequence[str], summary: str) -> str:
    """Render lint results as text or Markdown.

    Args:
        fmt: ``text`` or ``md``.
        findings: Findings kept after suppressions.
        notes: Notes from the git check.
        summary: Summary line.

    Returns:
        Rendered output.
    """
    note_lines = "".join(f"note: {n}\n" for n in notes)
    if fmt == "md":
        notes_md = "".join(f"- {n}\n" for n in notes)
        return f"## ADR lint\n\n{findings_markdown(findings)}\n{notes_md}{summary}"
    body = findings_text(findings) if findings else ""
    return f"{body}{note_lines}{summary}"


def _run_index(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa adr index``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status.

    Raises:
        ConfigError: When there is no log directory yet.
    """
    _, _, log = _locate(args)
    if not log.exists:
        raise ConfigError(f"{_shown(log)}: no decision log yet; run `pa adr init` first")
    readme = log.directory / README
    rows = index_rows(log.records)
    changed = write_if_changed(readme, merge_readme(read_utf8(readme), rows))
    path = _shown(log, README)
    verb = "Updated" if changed else "Index already up to date:"
    text = f"{verb} {path} ({len(rows)} record(s))\n"
    result = {"path": path, "records": len(rows), "changed": changed}
    emit(out, command=command_name(args), fmt=output_format(args, "text"), result=result, text=text)
    return EXIT_OK


def _run_list(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa adr list``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status.
    """
    _, _, log = _locate(args)
    rows = index_rows(log.records)
    fmt = output_format(args, "text")
    text = list_markdown(rows) if fmt == "md" else list_text(rows)
    result = {"dir": _shown(log), "exists": log.exists, "records": rows_to_json(rows)}
    emit(out, command=command_name(args), fmt=fmt, result=result, text=text)
    return EXIT_OK
