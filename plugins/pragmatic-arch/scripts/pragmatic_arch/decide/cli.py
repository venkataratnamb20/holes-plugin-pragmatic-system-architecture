"""CLI edge for the decision helpers: ``pa decide deployment|release`` and ``pa drivers lint``.

Thin I/O layer (read answers files and artifact blocks, print, choose exit codes) over
the pure cores in :mod:`deployment_matrix`, :mod:`release_rules` and :mod:`drivers_lint`.

* ``decide deployment|release --answers FILE.json`` and/or ``--from-docs [--path .]``:
  explicit answers win over inferred ones; unanswered keys are listed in ``missing``
  with the question to ask, and the command still exits 0. Invalid answers exit 2.
* ``drivers lint [--file PATH] [--path .] [--fail-on medium]``: exit 1 when a finding
  reaches ``--fail-on``.

:func:`self_check` lets ``pa doctor`` verify the helpers against the book's case.

Examples:
    >>> self_check()
    ()
"""

from __future__ import annotations

import argparse
import json
import os
import textwrap
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import TextIO, cast

from pragmatic_arch.core.artifacts import find_blocks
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
from pragmatic_arch.core.model import Severity, at_least, severity_counts
from pragmatic_arch.core.render import (
    METHOD_CREDIT,
    finding_to_dict,
    findings_markdown,
    findings_text,
    to_json,
    to_plain,
)
from pragmatic_arch.decide import deployment_matrix, drivers_lint, release_rules
from pragmatic_arch.decide.docs import (
    Combined,
    Inference,
    combine,
    infer_deployment,
    infer_release,
    missing,
)
from pragmatic_arch.decide.report import deployment_markdown, release_markdown
from pragmatic_arch.decide.schemas import (
    DEPLOYMENT_ANSWERS_SCHEMA,
    RELEASE_ANSWERS_SCHEMA,
    Schema,
    require_valid,
    schema_json,
)

__all__ = ["MAX_ANSWERS_BYTES", "register_cli", "self_check"]

MAX_ANSWERS_BYTES = 1_048_576
"""Answers and drivers files larger than this are refused."""
FAIL_ON = ("high", "medium", "low", "info", "none")

DEPLOYMENT_EXAMPLE: Mapping[str, object] = MappingProxyType({
    "factors": {"MS1": 0, "MS3": {"score": 1, "evidence": "billing: 2x median commits"}},
    "counter_forces": {"MM3": 2, "MM4": 2, "MM5": 2, "MM6": 2, "MM7": 2},
    "readiness": {"RG1": False, "RG7": {"pass": False, "evidence": "2 of 5 know brokers"}},
    "heavy_operations": False,
    "modules": [{"name": "billing", "factors": {"MS3": 1}, "chatty_with": ["invoicing"]},
                {"name": "invoicing"}],
})  # fmt: skip
"""Example answers shown in ``--help`` (in the spirit of the book's clinic case)."""
RELEASE_EXAMPLE: Mapping[str, object] = MappingProxyType({
    "instances": 1, "sla": 99.5, "users": 1600, "time_zones": 1, "off_hours_window": True,
    "existing_infra": False, "team_size": 5,
    "skills": {"basic": 5, "blue-green": 4, "continuous-delivery": 3, "canary": 2,
               "continuous-deployment": 1},
    "db_changes": True, "deploys_per_month": 20, "downtime_per_deploy_min": 10,
})  # fmt: skip
"""Example answers shown in ``--help`` (the book's Step 5 case)."""


def _epilog(name: str, schema: Schema, example: Mapping[str, object], notes: str) -> str:
    """Build the ``--help`` epilog: notes, schema and example.

    Args:
        name: Answers file name (``deployment-answers.json``).
        schema: Answers schema.
        example: Example answers.
        notes: Rule and provenance notes.

    Returns:
        Epilog text (printed verbatim).
    """
    return (
        f"{textwrap.fill(notes, 88)}\n\n"
        f"Answers JSON schema ({name}):\n{schema_json(schema)}\n\n"
        f"Example {name}:\n{to_json(example)}\n\n"
        "Unanswered keys are listed under 'missing' with the question to ask; exit 0.\n"
        f"{METHOD_CREDIT}"
    )


DEPLOYMENT_EPILOG = _epilog(
    "deployment-answers.json",
    DEPLOYMENT_ANSWERS_SCHEMA,
    DEPLOYMENT_EXAMPLE,
    deployment_matrix.BOOK_RULE + " The 0/1/2 scale, the readiness percentages, '3 strong "
    "counter-forces' and the microservices-from-the-start test are tagged plugin-default; "
    "counter-forces and the heavy-operation exception are always printed.",
)
RELEASE_EPILOG = _epilog(
    "release-answers.json",
    RELEASE_ANSWERS_SCHEMA,
    RELEASE_EXAMPLE,
    "Book eliminations (Step 5): a single instance rules out rolling; low skill or no "
    "infrastructure rules out canary and continuous deployment. Derived rules are tagged "
    "plugin-default: compliance or risk appetite keep continuous delivery; an SLA of 99.9% "
    "or more, 3+ time zones, no off-hours window or a blown downtime budget rule out basic; "
    "canary needs a clear business gain. An operating window scopes the downtime budget to "
    "the hours the SLA covers, and deploy_outside_window takes basic deploys out of it and "
    "out of the strict-SLA rule (only an overrun past the nightly gap counts). On a platform "
    "with native rolling updates (kubernetes, ecs, app-service), 2+ instances and db_changes "
    "false, rolling ranks before blue-green. Ranked simplest-sufficient first.",
)


# --------------------------------------------------------------------------- inputs


def _read_capped(path: Path, what: str) -> str:
    """Read a UTF-8 text file of at most :data:`MAX_ANSWERS_BYTES`.

    Args:
        path: File.
        what: Description for errors.

    Returns:
        The text (BOM stripped, undecodable bytes replaced).

    Raises:
        ConfigError: When the file cannot be read or is too large.
    """
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_ANSWERS_BYTES + 1)
    except OSError as exc:
        raise ConfigError(f"cannot read {what}: {exc.strerror or exc}", str(path)) from exc
    if len(raw) > MAX_ANSWERS_BYTES:
        raise ConfigError(f"{what} is larger than {MAX_ANSWERS_BYTES} bytes", str(path))
    return raw.decode("utf-8-sig", errors="replace")


def _load_answers(path_text: str, schema: Schema, what: str) -> Mapping[str, object]:
    """Read and validate an answers file.

    Args:
        path_text: File path.
        schema: Answers schema.
        what: ``deployment`` or ``release``.

    Returns:
        The validated answers.

    Raises:
        ConfigError: When unreadable, not JSON, or invalid (``AnswersError``).
    """
    text = _read_capped(Path(path_text), "answers file")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ConfigError(f"invalid JSON: {exc}", path_text) from exc
    return require_valid(data, schema, what=what, path=path_text)


def _root(args: argparse.Namespace) -> Path:
    """Return the repository root given by ``--path``.

    Args:
        args: Parsed arguments.

    Returns:
        The root.

    Raises:
        ConfigError: When it is not a directory.
    """
    root = Path(args.path)
    if not root.is_dir():
        raise ConfigError(f"--path {args.path!r} is not a directory")
    return root


def _gather(
    args: argparse.Namespace,
    schema: Schema,
    what: str,
    infer: Callable[..., Inference],
) -> Combined:
    """Collect answers from ``--answers`` and/or ``--from-docs``.

    Args:
        args: Parsed arguments.
        schema: Answers schema.
        what: ``deployment`` or ``release``.
        infer: Docs inference function.

    Returns:
        Merged answers with provenance.

    Raises:
        ConfigError: For missing inputs, unreadable files or invalid answers.
    """
    if not args.answers and not args.from_docs:
        raise ConfigError("give --answers FILE.json and/or --from-docs")
    explicit = _load_answers(args.answers, schema, what) if args.answers else None
    if not args.from_docs:
        return combine(explicit, None)
    root = _root(args)
    cfg = load_config(root, os.environ)
    combined = combine(explicit, infer(find_blocks(root, cfg.docs_dir)))
    if not combined.blocks:
        note = f"no pragmatic-arch blocks found under {cfg.docs_dir}/: every answer is missing"
        combined = replace(combined, problems=(*combined.problems, note))
    return combined


def _plain(value: object) -> dict[str, object]:
    """Convert a dataclass result into a plain JSON object.

    Args:
        value: Verdict or advice.

    Returns:
        The plain mapping.
    """
    return cast(dict[str, object], to_plain(value))


def _inputs(combined: Combined) -> dict[str, object]:
    """Describe where the answers came from (for JSON).

    Args:
        combined: Merged answers.

    Returns:
        Plain mapping.
    """
    return {
        "given": list(combined.given),
        "inferred": to_plain(combined.inferred),
        "blocks": dict(combined.blocks),
        "problems": list(combined.problems),
    }


# --------------------------------------------------------------------------- handlers


def _run_deployment(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa decide deployment``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status 0 (errors raise ``ConfigError`` → 2).
    """
    combined = _gather(args, DEPLOYMENT_ANSWERS_SCHEMA, "deployment", infer_deployment)
    verdict = deployment_matrix.score(combined.answers)
    gaps = missing(verdict.unanswered)
    result = {**_plain(verdict), "missing": to_plain(gaps), "inputs": _inputs(combined)}
    text = deployment_markdown(verdict, combined, gaps)
    emit(out, command=command_name(args), fmt=output_format(args, "md"), result=result, text=text)
    return EXIT_OK


def _run_release(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa decide release``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status 0 (errors raise ``ConfigError`` → 2).
    """
    combined = _gather(args, RELEASE_ANSWERS_SCHEMA, "release", infer_release)
    advice = release_rules.evaluate(combined.answers)
    gaps = missing(advice.unanswered)
    result = {**_plain(advice), "missing": to_plain(gaps), "inputs": _inputs(combined)}
    text = release_markdown(advice, combined, gaps)
    emit(out, command=command_name(args), fmt=output_format(args, "md"), result=result, text=text)
    return EXIT_OK


def _drivers_file(args: argparse.Namespace, root: Path) -> tuple[Path, str]:
    """Locate the drivers register and the path to show in findings.

    Args:
        args: Parsed arguments.
        root: Repository root.

    Returns:
        ``(file, display path)``; the display path is root-relative when possible.
    """
    if args.file is None:
        docs_dir = load_config(root, os.environ).docs_dir.rstrip("/")
        return root / docs_dir / "drivers.md", f"{docs_dir}/drivers.md"
    file = Path(args.file)
    try:
        return file, file.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return file, args.file


def _run_drivers_lint(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa drivers lint``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        1 when a finding reaches ``--fail-on``, else 0.

    Raises:
        ConfigError: When the root or the register file is missing.
    """
    root = _root(args)
    file, shown = _drivers_file(args, root)
    if not file.is_file():
        raise ConfigError(f"no drivers register at {shown}; create it with /pragmatic-arch:drivers")
    text = _read_capped(file, "drivers register")
    parsed = drivers_lint.parse_drivers(text)
    findings = drivers_lint.lint(text, path=shown)
    by_type = Counter(d.type or "unknown" for d in parsed.drivers)
    result = {
        "file": shown,
        "source": parsed.source,
        "drivers": len(parsed.drivers),
        "by_type": dict(sorted(by_type.items())),
        "counts": severity_counts(findings),
        "findings": [finding_to_dict(f) for f in findings],
    }
    fmt = output_format(args, "text")
    if fmt == "md":
        summary = f"{len(parsed.drivers)} driver(s) parsed from the {parsed.source} format."
        body = f"# Drivers lint: {shown}\n\n{summary}\n\n{findings_markdown(findings)}"
    else:
        body = findings_text(findings)
    emit(out, command=command_name(args), fmt=fmt, result=result, text=body)
    failing = args.fail_on != "none" and any(at_least(f.severity, args.fail_on) for f in findings)
    return EXIT_FINDINGS if failing else EXIT_OK


# --------------------------------------------------------------------------- registration


def _decision(
    sub: SubParsers, name: str, summary: str, epilog: str, handler: Callable[..., int]
) -> None:
    """Register one ``decide`` sub-command.

    Args:
        sub: ``decide`` sub-parser action.
        name: ``deployment`` or ``release``.
        summary: One-line help.
        epilog: Schema and notes.
        handler: Handler function.
    """
    parser = sub.add_parser(
        name,
        parents=[common_parent()],
        help=summary,
        description=summary,
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--answers", metavar="FILE.json", help="answers file (schema below)")
    parser.add_argument(
        "--from-docs",
        action="store_true",
        help="infer answers from the pragmatic-arch blocks under the docs directory",
    )
    parser.add_argument("--path", default=".", help="repository root for --from-docs")
    parser.set_defaults(func=handler)


def register_cli(sub: SubParsers) -> None:
    """Register ``decide deployment``, ``decide release`` and ``drivers lint``.

    Args:
        sub: Root sub-parser action.
    """
    decide = sub.add_parser(
        "decide",
        help="Step 4/5 decision helpers: deployment matrices and release rules",
        description="Score the Step 4 deployment matrices or apply the Step 5 release rules.",
    )
    decisions = decide.add_subparsers(dest="decision", metavar="<decision>", title="decisions")
    _decision(
        decisions,
        "deployment",
        "matrices A/B/C -> single unit, prepare to extract, extract modules or microservices",
        DEPLOYMENT_EPILOG,
        _run_deployment,
    )
    _decision(
        decisions,
        "release",
        "elimination rules -> deployment strategy and automation, simplest-sufficient first",
        RELEASE_EPILOG,
        _run_release,
    )
    drivers = sub.add_parser(
        "drivers",
        help="Step 1 drivers register tools",
        description="Tools for docs/architecture/drivers.md.",
    )
    actions = drivers.add_subparsers(dest="drivers_action", metavar="<action>", title="actions")
    rules = "\n".join(
        f"  {r.id:<22} {r.severity.value:<6} {r.category:<10} {r.message}"
        for r in drivers_lint.RULES.values()
    )
    lint = actions.add_parser(
        "lint",
        parents=[common_parent()],
        help="lint the drivers register (measurable QAs, what-not-how FRs, sub-types)",
        description="Lint the drivers register: a pragmatic-arch drivers block, a table or a "
        "list with FR-/QA-/TC-/BC- ids.",
        epilog=f"Rules:\n{rules}\n\nExit codes: 0 ok, 1 findings at/above --fail-on, 2 usage.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    lint.add_argument("--file", help="register file (default: <docs_dir>/drivers.md)")
    lint.add_argument("--path", default=".", help="repository root (default: .)")
    lint.add_argument(
        "--fail-on",
        choices=FAIL_ON,
        default=Severity.MEDIUM.value,
        help="exit 1 when a finding has this severity or higher (default: medium)",
    )
    lint.set_defaults(func=_run_drivers_lint)


# --------------------------------------------------------------------------- doctor


def _check_examples() -> str | None:
    """Check that the ``--help`` examples still match their schemas.

    Returns:
        A problem, or ``None``.
    """
    for example, schema in (
        (DEPLOYMENT_EXAMPLE, DEPLOYMENT_ANSWERS_SCHEMA),
        (RELEASE_EXAMPLE, RELEASE_ANSWERS_SCHEMA),
    ):
        require_valid(example, schema, what="example")
    return None


def _check_deployment() -> str | None:
    """Check that the book's case still yields a single unit.

    Returns:
        A problem, or ``None``.
    """
    verdict = deployment_matrix.score(DEPLOYMENT_EXAMPLE).verdict
    return None if verdict == "single-unit" else f"book case gives {verdict}, not single-unit"


def _check_release() -> str | None:
    """Check that the book's case still starts with basic (and never with canary).

    Returns:
        A problem, or ``None``.
    """
    advice = release_rules.evaluate(RELEASE_EXAMPLE)
    ok = advice.recommended == "basic" and advice.strategies[0].name != "canary"
    return None if ok else f"book case starts with {advice.recommended}, not basic"


def _check_drivers() -> str | None:
    """Check that the lint still flags an unmeasurable quality attribute.

    Returns:
        A problem, or ``None``.
    """
    found = [f.rule_id for f in drivers_lint.lint("- QA-1 (performance): fast pages\n")]
    return None if "DRV-QA-UNMEASURABLE" in found else "lint misses an unmeasurable QA"


def self_check() -> tuple[str, ...]:
    """Verify the helpers against the book's running case (for ``pa doctor``); never raises.

    Returns:
        Problems found (empty when healthy).
    """
    problems: list[str] = []
    for check in (_check_examples, _check_deployment, _check_release, _check_drivers):
        try:
            problem = check()
        except Exception as exc:  # a health check reports, it never crashes doctor
            problem = f"{check.__name__.lstrip('_')}: {type(exc).__name__}: {exc}"
        if problem:
            problems.append(problem)
    return tuple(problems)
