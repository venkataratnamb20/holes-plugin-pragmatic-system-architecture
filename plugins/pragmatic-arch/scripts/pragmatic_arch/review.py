"""Review Facade and Pipeline: snapshot → facts → analyzers → suppressions → stage → cache.

:func:`run_review` is the composition root used by ``pa review``/``scan``, ``stage`` and
the evals. It wires the shared :class:`~pragmatic_arch.facts_impl.LazyFacts`, runs the
analyzers in dependency order and gives each one a context whose ``results`` holds the
raw results of the analyzers that ran before it, plus a deadline derived from its
budget. An exception or an invalid return value becomes an
:class:`~pragmatic_arch.core.model.AnalyzerResult` carrying an error, so one broken
analyzer never sinks the review. Pipeline information (files, order, timings,
suppression tallies, loader/facts/stage/journey problems) is reported in an extra
result named ``"review"``; its metrics list the analyzers that ``crashed``, the
``load_failures`` and every ``incomplete`` part of the review (crash, skip, blown
deadline, truncated snapshot, load failure) so the CLI can say so on stderr and exit 3.

The evolution stage (``pragmatic_arch.stage.assess(report, cfg)``) and the journey
status (``pragmatic_arch.journey.status(root, cfg)``) are attached when those modules
are importable; their dataclass results are converted to plain mappings.

The cache of the last review lives in the plugin's data directory
(:func:`pragmatic_arch.core.paths.review_cache_path`), never inside the repository, and
has the layout of :func:`pragmatic_arch.core.render.report_to_dict`.

Book Step 7 (Evolve): a review is only useful when it is cheap to repeat, so the
pipeline is deterministic (injected clock, sorted output) and tolerant of partial setups.
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
import time
import types
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import TextIO

from pragmatic_arch.analyzers import ANALYZER_MODULES, load_analyzers_with_errors, normalise_name
from pragmatic_arch.core.clikit import (
    EXIT_FINDINGS,
    EXIT_INCOMPLETE,
    EXIT_OK,
    common_parent,
    emit,
    output_format,
    parse_now,
    resolve_now,
)
from pragmatic_arch.core.config import Config, load_config
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.fs import RepoSnapshot, snapshot
from pragmatic_arch.core.gitio import is_repo, make_runner
from pragmatic_arch.core.model import (
    AnalyzerResult,
    Report,
    Severity,
    at_least,
    severity_counts,
    sort_findings,
)
from pragmatic_arch.core.paths import atomic_write_text, ensure_private_dir, review_cache_path
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.render import (
    finding_to_dict,
    format_location,
    report_markdown,
    report_text,
    report_to_dict,
    to_json,
    to_plain,
    top_findings,
)
from pragmatic_arch.core.suppress import load_baseline, partition, write_baseline
from pragmatic_arch.core.textutil import redact, truncate
from pragmatic_arch.core.version import __version__
from pragmatic_arch.facts_impl import LazyFacts

__all__ = [
    "BASELINE_MODES",
    "EXIT_INCOMPLETE",
    "FAIL_ON_CHOICES",
    "META_ANALYZER",
    "REPORT_BASENAME",
    "ReviewOptions",
    "cache_path",
    "exit_status",
    "incomplete_line",
    "make_context",
    "out_summary",
    "parse_now",
    "register_cli",
    "run_analyzers",
    "run_review",
    "save_cache",
    "write_outputs",
]

REPORT_BASENAME = "architecture-review"
FAIL_ON_CHOICES: tuple[str, ...] = ("high", "medium", "low", "none")
BASELINE_MODES: tuple[str, ...] = ("use", "write", "ignore")
META_ANALYZER = "review"
DEFAULT_BUDGET_S = 20.0
_ERROR_LIMIT = 300
_REASON_LIMIT = 80
_CRASH_MARKERS = ("analyzer crashed:", "analyzer returned ")
"""Error prefixes written by :func:`_run_one` when an analyzer raised or misbehaved."""
EXIT_CODES_HELP = (
    "Exit codes: 0 ok; 1 a finding reaches --fail-on; 2 usage or configuration error; "
    "3 when --fail-on is not none and an analyzer crashed or failed to load (the review is "
    "incomplete; stderr lists every incomplete analyzer)."
)

Clock = Callable[[], float]
ImportModule = Callable[[str], types.ModuleType]


def _crashed(name: str, exc: Exception) -> AnalyzerResult:
    """Describe an analyzer crash without leaking secrets from the message.

    Args:
        name: Analyzer name.
        exc: The exception.

    Returns:
        An error-only result.
    """
    message = redact(f"analyzer crashed: {type(exc).__name__}: {exc}")
    return AnalyzerResult(name, (), {}, (truncate(message, _ERROR_LIMIT),))


def _run_one(spec: AnalyzerSpec, snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    """Run one analyzer, converting crashes, bad results and missing git into errors.

    Args:
        spec: Analyzer.
        snap: Repository snapshot.
        cfg: Configuration.
        ctx: Context for this analyzer (results and deadline already set).

    Returns:
        The analyzer's result, keyed by the spec's name.
    """
    if spec.needs_git and ctx.git is None:
        return AnalyzerResult(spec.name, (), {}, ("skipped: needs a git repository",))
    try:
        result: object = spec(snap, cfg, ctx)
    except Exception as exc:  # one broken analyzer must never sink the review
        return _crashed(spec.name, exc)
    if not isinstance(result, AnalyzerResult):
        error = f"analyzer returned {type(result).__name__} instead of AnalyzerResult"
        return AnalyzerResult(spec.name, (), {}, (error,))
    return result if result.analyzer == spec.name else replace(result, analyzer=spec.name)


def run_analyzers(
    snap: RepoSnapshot,
    cfg: Config,
    ctx: Context,
    analyzers: Iterable[AnalyzerSpec],
    *,
    clock: Clock = time.monotonic,
) -> tuple[tuple[AnalyzerResult, ...], dict[str, float]]:
    """Run analyzers in order, feeding each one the results of those before it.

    Each analyzer gets ``ctx.deadline = clock() + budget`` where the budget is its
    ``budget_s`` capped by the ``analyzer_budget_s`` threshold; slower analyzers get an
    error note (they are expected to return partial results at the deadline).

    Args:
        snap: Repository snapshot.
        cfg: Configuration.
        ctx: Base context (now, git, facts).
        analyzers: Analyzers in execution (dependency) order.
        clock: Monotonic clock (injected in tests).

    Returns:
        ``(raw results in order, {analyzer: seconds})``.
    """
    cap = float(cfg.thresholds.get("analyzer_budget_s", DEFAULT_BUDGET_S))
    done: dict[str, AnalyzerResult] = {}
    timings: dict[str, float] = {}
    for spec in analyzers:
        budget = min(float(spec.budget_s), cap)
        started = clock()
        local = replace(
            ctx, results=MappingProxyType(dict(done)), deadline=started + budget, clock=clock
        )
        result = _run_one(spec, snap, cfg, local)
        elapsed = clock() - started
        timings[result.analyzer] = round(elapsed, 3)
        if elapsed > budget:
            note = f"slow: took {elapsed:.1f} s (budget {budget:g} s)"
            result = replace(result, errors=(*result.errors, note))
        done[result.analyzer] = result
    return tuple(done.values()), timings


def _suppress(
    results: Sequence[AnalyzerResult], snap: RepoSnapshot, cfg: Config, baseline: frozenset[str]
) -> tuple[tuple[AnalyzerResult, ...], Counter[str]]:
    """Apply suppressions to every result and sort the surviving findings.

    Args:
        results: Raw analyzer results.
        snap: Snapshot (for inline markers).
        cfg: Configuration.
        baseline: Accepted fingerprints.

    Returns:
        ``(filtered results, tally of suppression reasons)``.
    """
    tally: Counter[str] = Counter()
    filtered = []
    for result in results:
        kept, dropped = partition(result.findings, snap, cfg, baseline)
        tally.update(dropped)
        filtered.append(replace(result, findings=sort_findings(kept)))
    return tuple(filtered), tally


def _attach(
    module_name: str, call: Callable[[types.ModuleType], object], import_module: ImportModule
) -> tuple[Mapping[str, object] | None, str | None]:
    """Call an optional feature module and convert its result to a plain mapping.

    Args:
        module_name: Dotted module name (``pragmatic_arch.stage`` or ``.journey``).
        call: Function invoking the module's entry point.
        import_module: Importer.

    Returns:
        ``(mapping or None, error message or None)``; a module that does not exist yet
        yields ``(None, None)``.
    """
    label = module_name.rsplit(".", 1)[-1]
    try:
        module = import_module(module_name)
    except ImportError as exc:
        missing_itself = getattr(exc, "name", None) == module_name
        return None, None if missing_itself else f"{label} unavailable: {exc}"
    except Exception as exc:  # optional feature: record, never raise
        return None, f"{label} failed: {type(exc).__name__}: {exc}"
    try:
        plain = to_plain(call(module))
    except Exception as exc:  # optional feature: record, never raise
        return None, redact(f"{label} failed: {type(exc).__name__}: {exc}")
    if not isinstance(plain, dict):
        return None, f"{label} returned {type(plain).__name__} instead of a mapping"
    return plain, None


@dataclass(frozen=True)
class ReviewOptions:
    """Knobs for :func:`run_review` (Parameter Object; every field has a safe default).

    Attributes:
        baseline: Accepted finding fingerprints to suppress.
        write_cache: Write the review cache into the plugin home (errors ignored).
        with_stage: Attach the evolution-stage assessment when available.
        with_journey: Attach the eight-step journey status when available.
        notes: Extra pipeline messages.
        load_errors: Analyzers that failed to load (from
            :func:`~pragmatic_arch.analyzers.load_analyzers_with_errors`); they make the
            review incomplete.
        max_files: Snapshot size cap; the review notes when it was reached.
        clock: Monotonic clock used for deadlines and timings.
        import_module: Importer for the optional stage/journey/lang modules.
        lazy_facts: Replace ``ctx.facts`` with :class:`LazyFacts` for this snapshot
            (set ``False`` to keep injected facts, e.g. ``StaticFacts`` in tests).
        env: Environment for the cache location (``os.environ`` when ``None``).
    """

    baseline: frozenset[str] = frozenset()
    write_cache: bool = True
    with_stage: bool = True
    with_journey: bool = True
    notes: tuple[str, ...] = ()
    load_errors: tuple[str, ...] = ()
    max_files: int = 50_000
    clock: Clock = time.monotonic
    import_module: ImportModule = importlib.import_module
    lazy_facts: bool = True
    env: Mapping[str, str] | None = None


def run_review(
    root: Path,
    cfg: Config,
    ctx: Context,
    analyzers: Sequence[AnalyzerSpec] | None = None,
    options: ReviewOptions | None = None,
) -> Report:
    """Review a repository (Facade over snapshot, facts, analyzers and suppressions).

    Args:
        root: Repository root.
        cfg: Configuration.
        ctx: Injected clock and git runner (``facts`` is replaced by lazy facts unless
            ``options.lazy_facts`` is ``False``).
        analyzers: Analyzers in execution order; every available one when ``None``.
        options: Pipeline options (defaults: no baseline, cache written, stage and
            journey attached).

    Returns:
        The report; never raises because of an analyzer, stage or journey failure.

    Examples:
        >>> from datetime import datetime, timezone
        >>> import tempfile
        >>> ctx = Context(now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        >>> with tempfile.TemporaryDirectory() as tmp:
        ...     report = run_review(Path(tmp), Config(), ctx, [], ReviewOptions(write_cache=False))
        >>> report.findings
        ()
    """
    opts = options or ReviewOptions()
    base = Path(root)
    snap = snapshot(base, ignore_globs=cfg.ignore_paths, max_files=opts.max_files, git=ctx.git)
    load_errors = list(opts.load_errors)
    pipeline_errors: list[str] = [*opts.notes, *load_errors]
    pipeline_errors += [f"cannot list {e}" for e in snap.errors]
    if snap.truncated:
        pipeline_errors.append(f"snapshot truncated at {len(snap.files)} files")
    if analyzers is None:
        loaded, found_errors = load_analyzers_with_errors()
        analyzers = loaded
        load_errors += found_errors
        pipeline_errors += found_errors
    lazy = (
        LazyFacts(snap, cfg, ctx.git, now=ctx.now, import_module=opts.import_module)
        if opts.lazy_facts
        else None
    )
    run_ctx = ctx if lazy is None else replace(ctx, facts=lazy)
    raw, timings = run_analyzers(snap, cfg, run_ctx, analyzers, clock=opts.clock)
    if lazy is not None:
        pipeline_errors.extend(f"facts: {e}" for e in lazy.errors)
    results, tally = _suppress(raw, snap, cfg, opts.baseline)
    metrics: dict[str, object] = {
        "files": len(snap.files),
        "truncated": snap.truncated,
        "languages": snap.language_counts,
        "suppressed_by": dict(sorted(tally.items())),
        "timings_s": timings,
        "order": [r.analyzer for r in results],
        **_completeness(results, load_errors, snap),
    }
    report = Report(
        root=base.resolve().as_posix(),
        generated_at=ctx.now.isoformat(timespec="seconds"),
        version=__version__,
        results=(*results, AnalyzerResult(META_ANALYZER, (), metrics, tuple(pipeline_errors))),
        suppressed=sum(tally.values()),
    )
    stage, stage_error = (
        _attach("pragmatic_arch.stage", lambda m: m.assess(report, cfg), opts.import_module)
        if opts.with_stage
        else (None, None)
    )
    journey, journey_error = (
        _attach("pragmatic_arch.journey", lambda m: m.status(base, cfg), opts.import_module)
        if opts.with_journey
        else (None, None)
    )
    extra = tuple(e for e in (stage_error, journey_error) if e)
    meta = AnalyzerResult(META_ANALYZER, (), metrics, (*pipeline_errors, *extra))
    report = replace(report, results=(*results, meta), stage=stage, journey=journey)
    if opts.write_cache:
        save_cache(base, report, os.environ if opts.env is None else opts.env)
    return report


def _completeness(
    results: Sequence[AnalyzerResult], load_errors: Sequence[str], snap: RepoSnapshot
) -> dict[str, object]:
    """Describe what made a review incomplete (pure; stored in the meta metrics).

    Args:
        results: Analyzer results.
        load_errors: Analyzers that failed to load.
        snap: Snapshot (truncation).

    Returns:
        ``{"crashed": [names], "load_failures": [messages], "incomplete": ["part: reason"]}``.
    """
    crashed = sorted(
        r.analyzer for r in results if any(e.startswith(_CRASH_MARKERS) for e in r.errors)
    )
    parts = [f"{r.analyzer}: {r.errors[0]}" for r in results if r.errors]
    parts += load_errors
    if snap.truncated:
        parts.append(f"snapshot: truncated at {len(snap.files)} files")
    return {"crashed": crashed, "load_failures": list(load_errors), "incomplete": sorted(parts)}


def _meta_list(report: Report, key: str) -> list[str]:
    """Read a list of strings from the review's meta metrics.

    Args:
        report: Report.
        key: Metric name.

    Returns:
        The strings (empty when absent or malformed).
    """
    value = report.metrics(META_ANALYZER).get(key)
    return [str(v) for v in value] if isinstance(value, list) else []


def incomplete_line(report: Report) -> str | None:
    """Summarise the incomplete parts of a review in one stderr line.

    Args:
        report: Report.

    Returns:
        ``pa: N analyzers incomplete: name (reason), ...`` or ``None`` when complete.
    """
    parts = _meta_list(report, "incomplete")
    if not parts:
        return None
    shown = []
    for part in parts:
        name, _, reason = part.partition(": ")
        shown.append(f"{name} ({truncate(reason, _REASON_LIMIT)})")
    return f"pa: {len(parts)} analyzers incomplete: {', '.join(shown)}"


def cache_path(root: Path, env: Mapping[str, str]) -> Path:
    """Return where the last review of ``root`` is cached (outside the repository).

    Args:
        root: Repository root.
        env: Environment (``PRAGMATIC_ARCH_HOME`` ...).

    Returns:
        The cache file path.
    """
    return review_cache_path(root, env)


def save_cache(root: Path, report: Report, env: Mapping[str, str] | None = None) -> Path | None:
    """Write the review cache atomically, ignoring file-system errors.

    Args:
        root: Repository root.
        report: Report to cache.
        env: Environment for the cache location (``os.environ`` when ``None``).

    Returns:
        The cache path, or ``None`` when it could not be written.
    """
    path = cache_path(root, os.environ if env is None else env)
    try:
        ensure_private_dir(path.parent)
        return atomic_write_text(path, to_json(report_to_dict(report)) + "\n", private=True)
    except OSError:
        return None


def write_outputs(out_dir: Path, report: Report) -> tuple[Path, Path]:
    """Write ``architecture-review.md`` and ``architecture-review.json`` atomically.

    Args:
        out_dir: Destination directory (created when missing).
        report: Report.

    Returns:
        ``(markdown path, json path)``.
    """
    md = atomic_write_text(out_dir / f"{REPORT_BASENAME}.md", report_markdown(report))
    js = atomic_write_text(
        out_dir / f"{REPORT_BASENAME}.json", to_json(report_to_dict(report)) + "\n"
    )
    return md, js


def exit_status(report: Report, fail_on: str) -> int:
    """Compute the exit status for ``--fail-on``.

    A gate that silently passes because an analyzer crashed would be worse than no
    gate, so a crash or load failure wins over the findings check.

    Args:
        report: Report.
        fail_on: ``high``, ``medium``, ``low`` or ``none``.

    Returns:
        0 for ``none``; else 3 when an analyzer crashed or failed to load, 1 when any
        finding is at or above the threshold, and 0 otherwise.
    """
    if fail_on == "none":
        return EXIT_OK
    if _meta_list(report, "crashed") or _meta_list(report, "load_failures"):
        return EXIT_INCOMPLETE
    threshold = Severity(fail_on)
    found = any(at_least(f.severity, threshold) for f in report.findings)
    return EXIT_FINDINGS if found else EXIT_OK


def out_summary(report: Report, md: Path, js: Path) -> dict[str, object]:
    """Build the short result printed when ``--out`` already holds the full report.

    Args:
        report: Report.
        md: Written Markdown report.
        js: Written JSON report.

    Returns:
        Report paths, counts by severity, stage, top findings and incomplete parts.
    """
    stage = report.stage
    return {
        "report": {"markdown": md.as_posix(), "json": js.as_posix()},
        "total": len(report.findings),
        "by_severity": severity_counts(report.findings),
        "suppressed": report.suppressed,
        "stage": None if stage is None else {k: stage.get(k) for k in ("stage", "label")},
        "top_findings": [finding_to_dict(f) for f in top_findings(report.findings)],
        "incomplete": _meta_list(report, "incomplete"),
    }


def summary_text(report: Report, md: Path) -> str:
    """Render the ``--out`` summary for humans (a few lines instead of the whole report).

    Args:
        report: Report.
        md: Written Markdown report.

    Returns:
        Text ending in a newline.
    """
    counts = severity_counts(report.findings)
    tally = ", ".join(f"{k} {v}" for k, v in counts.items())
    lines = [
        f"Architecture review written to {md.as_posix()} (and {md.with_suffix('.json').name}).",
        f"Findings: {len(report.findings)} ({tally}); suppressed {report.suppressed}",
    ]
    if report.stage is not None:
        stage = report.stage
        lines.append(f"Stage: {stage.get('stage', '?')} {stage.get('label') or ''}".rstrip())
    top = top_findings(report.findings)
    lines.append("Top findings:" if top else "Top findings: none")
    lines += [
        f"{i}. {f.severity.value.upper()} {f.rule_id} — {f.message}"
        + (f" ({format_location(f.location)})" if f.location else "")
        for i, f in enumerate(top, 1)
    ]
    return "\n".join(lines) + "\n"


def make_context(
    root: Path, environ: Mapping[str, str], args: argparse.Namespace | None = None
) -> Context:
    """Build the production analyzer context (the I/O edge).

    Args:
        root: Repository root.
        environ: Environment (``PRAGMATIC_ARCH_NOW`` overrides the clock).
        args: Parsed arguments (``--now`` overrides the environment).

    Returns:
        Context with a git runner when ``root`` is inside a work tree.

    Raises:
        ConfigError: When the clock override is invalid.
    """
    run = make_runner(Path(root))
    now = resolve_now(args, environ)
    return Context(now=now, git=run if is_repo(run) else None)


# --------------------------------------------------------------------------- CLI edge


def _render(args: argparse.Namespace, out: TextIO, report: Report, command: str) -> None:
    """Print a report in the requested format (Markdown by default).

    Args:
        args: Parsed arguments.
        out: Output stream.
        report: Report.
        command: Command name for the JSON envelope.
    """
    fmt = output_format(args, "md")
    text = report_text(report) if fmt == "text" else report_markdown(report)
    emit(out, command=command, fmt=fmt, result=report_to_dict(report), text=text)


def _prepare(args: argparse.Namespace) -> tuple[Path, Config, frozenset[str], Context]:
    """Resolve root, configuration, baseline and context for scan/review.

    Args:
        args: Parsed arguments (``path``, ``baseline``, optional ``now``).

    Returns:
        ``(root, config, baseline, context)``.

    Raises:
        ConfigError: For a missing directory, invalid config, policy, baseline or clock.
    """
    root = Path(args.path)
    if not root.is_dir():
        raise ConfigError(f"--path {args.path!r} is not a directory")
    cfg = load_config(root, os.environ)
    baseline = load_baseline(root) if args.baseline == "use" else frozenset()
    return root, cfg, baseline, make_context(root, os.environ, args)


def _baseline_written(args: argparse.Namespace, out: TextIO, root: Path, report: Report) -> int:
    """Write the baseline from a report and confirm it.

    Args:
        args: Parsed arguments.
        out: Output stream.
        root: Repository root.
        report: Report whose findings become the baseline.

    Returns:
        Exit status 0.
    """
    path = write_baseline(root, report.findings)
    count = len({f.fingerprint() for f in report.findings})
    emit(
        out,
        command=args.command,
        fmt=output_format(args, "md"),
        result={"baseline": path.as_posix(), "fingerprints": count},
        text=f"Wrote {count} fingerprint(s) to {path.as_posix()}\n",
    )
    return 0


def _run_scan(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa scan``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status (1 when findings reach ``--fail-on``).

    Raises:
        ConfigError: For unknown analyzers or invalid inputs (exit 2).
    """
    requested = [normalise_name(n) for n in args.analyzers]
    names = [] if "all" in requested else requested
    unknown = [n for n in names if n not in ANALYZER_MODULES]
    if unknown:
        choices = ", ".join(ANALYZER_MODULES)
        raise ConfigError(f"unknown analyzer(s): {', '.join(unknown)} (choose from all, {choices})")
    root, cfg, baseline, ctx = _prepare(args)
    selected, load_errors = load_analyzers_with_errors(names or None)
    options = ReviewOptions(
        baseline=baseline,
        write_cache=False,
        with_stage=False,
        with_journey=False,
        load_errors=tuple(load_errors),
    )
    report = run_review(root, cfg, ctx, selected, options)
    _warn_incomplete(report)
    if args.baseline == "write":
        return _baseline_written(args, out, root, report)
    _render(args, out, report, "scan")
    return exit_status(report, args.fail_on)


def _warn_incomplete(report: Report) -> None:
    """Tell the user on stderr which parts of the review are incomplete.

    Args:
        report: Report.
    """
    line = incomplete_line(report)
    if line:
        print(line, file=sys.stderr)


def _run_review(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa review``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        Exit status (1 when findings reach ``--fail-on``).
    """
    root, cfg, baseline, ctx = _prepare(args)
    report = run_review(root, cfg, ctx, None, ReviewOptions(baseline=baseline))
    _warn_incomplete(report)
    if args.baseline == "write":
        return _baseline_written(args, out, root, report)
    if args.out:
        # The report is on disk: print a short summary, not kilobytes of Markdown.
        md, js = write_outputs(Path(args.out), report)
        fmt = output_format(args, "md")
        summary = out_summary(report, md, js)
        emit(out, command="review", fmt=fmt, result=summary, text=summary_text(report, md))
    else:
        _render(args, out, report, "review")
    return exit_status(report, args.fail_on)


def _common(parser: argparse.ArgumentParser, fail_on_default: str) -> None:
    """Add the options shared by scan and review.

    Args:
        parser: Sub-command parser.
        fail_on_default: Default ``--fail-on`` value.
    """
    parser.add_argument("--path", default=".", help="repository root (default: .)")
    parser.add_argument(
        "--fail-on",
        choices=FAIL_ON_CHOICES,
        default=fail_on_default,
        help="exit 1 when a finding has this severity or higher (3 when an analyzer "
        "crashed or failed to load)",
    )
    parser.add_argument(
        "--baseline",
        choices=BASELINE_MODES,
        default="use",
        help="use .pragmatic-arch/baseline.json, write it, or ignore it",
    )


def register_cli(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the ``scan`` and ``review`` sub-commands.

    Args:
        sub: Root sub-parser action.
    """
    scan = sub.add_parser(
        "scan",
        parents=[common_parent()],
        help="run selected analyzers and list findings",
        description="Run analyzers (all by default) and print findings. "
        f"Analyzers: all, {', '.join(ANALYZER_MODULES)}.",
        epilog=EXIT_CODES_HELP,
    )
    scan.add_argument("analyzers", nargs="*", metavar="analyzer", help="analyzer names or 'all'")
    _common(scan, "none")
    scan.set_defaults(func=_run_scan)
    rev = sub.add_parser(
        "review",
        parents=[common_parent()],
        help="full review: all analyzers + evolution stage + journey; caches the result",
        description="Run every analyzer, attach the evolution stage and journey status, "
        "and cache the report in the plugin home directory.",
        epilog=EXIT_CODES_HELP,
    )
    rev.add_argument(
        "--out",
        help="write architecture-review.md/.json into this directory and print only a "
        "short summary (counts, stage, top findings, report paths)",
    )
    _common(rev, "none")
    rev.set_defaults(func=_run_review)
