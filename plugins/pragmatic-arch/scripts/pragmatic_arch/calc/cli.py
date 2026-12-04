"""``pa sla|capacity|economics`` sub-commands (thin CLI edge over the pure calculators).

Each calculation is one :class:`Calculation` record in :data:`CALCULATIONS` (Registry):
its argparse options, a ``compute`` step that maps arguments to a pure calculator call,
and a presenter that turns the result into a worksheet. One generic handler (Template
Method) runs them all: invalid input (:class:`~pragmatic_arch.calc.common.CalcInputError`)
becomes a :class:`~pragmatic_arch.core.errors.ConfigError`, which the CLI root reports on
stderr with exit status 2; ``--format json`` emits the raw result dataclass in the
standard envelope, ``text``/``md`` render the worksheet.

Option abbreviations are disabled so a retired flag such as ``--monthly-growth`` cannot
silently match ``--monthly-growth-users``.

Examples:
    >>> import io
    >>> from pragmatic_arch import cli
    >>> out = io.StringIO()
    >>> cli.main(["sla", "downtime", "--availability", "99.9", "--format", "json"],
    ...          stdout=out, modules=("pragmatic_arch.calc.cli",))
    0
    >>> '"command": "sla downtime"' in out.getvalue()
    True
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Generic, TextIO, TypeVar

from pragmatic_arch.calc.capacity import (
    RpsResult,
    StorageResult,
    estimate_rps,
    runway,
    size_instances,
    storage_growth,
    storage_worst_case,
)
from pragmatic_arch.calc.common import CalcInputError, parse_bytes, parse_number
from pragmatic_arch.calc.economics import (
    component_share,
    license_break_even,
    payback,
    scale_vs_extract,
)
from pragmatic_arch.calc.present import (
    budget_sheet,
    component_share_sheet,
    composite_sheet,
    downtime_cost_sheet,
    downtime_sheet,
    instances_sheet,
    license_break_even_sheet,
    payback_sheet,
    rps_sheet,
    runway_sheet,
    scale_vs_extract_sheet,
    storage_sheet,
)
from pragmatic_arch.calc.sheet import Sheet, render
from pragmatic_arch.calc.sla import (
    CONVENTIONS,
    DEFAULT_CONVENTION,
    OperatingWindow,
    composite,
    downtime_budget,
    downtime_cost,
    downtime_table,
    operating_window,
)
from pragmatic_arch.core.clikit import (
    EXIT_OK,
    SubParsers,
    command_name,
    common_parent,
    emit,
    output_format,
)
from pragmatic_arch.core.errors import ConfigError

R = TypeVar("R")
Configure = Callable[[argparse.ArgumentParser], None]

GROUPS: tuple[tuple[str, str], ...] = (
    ("sla", "availability: allowed downtime, composite SLA, downtime budget and cost"),
    ("capacity", "capacity: requests per second, instances, storage and runway"),
    ("economics", "cost: migration payback, licence break-even, component share, scale P&L"),
)
"""Command groups in help order, with their one-line help."""

_CREDIT = "Method: Master Software Architecture by Maciej 'MJ' Jedrzejewski."


@dataclass(frozen=True)
class Calculation(Generic[R]):
    """One ``pa <group> <name>`` calculation.

    Attributes:
        group: Command group (``sla``, ``capacity`` or ``economics``).
        name: Sub-command name.
        help: One-line help.
        description: Longer ``--help`` description.
        examples: Example invocations for the ``--help`` epilog.
        configure: Adds the options to the sub-parser.
        compute: Maps parsed arguments to a pure calculator result.
        present: Builds the human worksheet for the result.
    """

    group: str
    name: str
    help: str
    description: str
    examples: tuple[str, ...]
    configure: Configure
    compute: Callable[[argparse.Namespace], R]
    present: Callable[[R], Sheet]


# --- argument types -------------------------------------------------------------------


def _number(text: str) -> float:
    """Argparse type for numbers (thousands separators and a trailing ``%`` allowed).

    Args:
        text: Raw argument.

    Returns:
        The number.

    Raises:
        argparse.ArgumentTypeError: When the text is not a number.
    """
    try:
        return parse_number(text)
    except CalcInputError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _bytes(text: str) -> float:
    """Argparse type for byte sizes (``512``, ``400KB``, ``2.5MB``, ``1GiB``).

    Args:
        text: Raw argument.

    Returns:
        Size in bytes.

    Raises:
        argparse.ArgumentTypeError: When the text is not a size.
    """
    try:
        return parse_bytes(text)
    except CalcInputError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _convention_option(parser: argparse.ArgumentParser) -> None:
    """Add ``--convention``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument(
        "--convention",
        choices=tuple(CONVENTIONS),
        default=DEFAULT_CONVENTION,
        help="year length: 365 (default), book (362.2425 days, reproduces the book's printed "
        "figures) or 365.2425 (Gregorian average)",
    )


def _window_options(parser: argparse.ArgumentParser) -> None:
    """Add ``--hours-per-day`` and ``--days-per-week`` (the SLA's operating window).

    Args:
        parser: Sub-parser.
    """
    parser.add_argument(
        "--hours-per-day",
        type=_number,
        metavar="H",
        help="operating hours a day the SLA covers, e.g. 14 for 06:00-20:00 (default 24); "
        "only downtime inside the window counts (plugin addition)",
    )
    parser.add_argument(
        "--days-per-week",
        type=_number,
        metavar="D",
        help="operating days a week the SLA covers, e.g. 6 for Mon-Sat (default 7)",
    )


def _window(args: argparse.Namespace) -> OperatingWindow | None:
    """Build the operating window from the parsed flags.

    Args:
        args: Parsed arguments.

    Returns:
        The window, or ``None`` for 24/7.

    Raises:
        CalcInputError: For out-of-range values.
    """
    return operating_window(args.hours_per_day, args.days_per_week)


# --- sla ------------------------------------------------------------------------------


def _configure_downtime(parser: argparse.ArgumentParser) -> None:
    """Options of ``sla downtime``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument(
        "--availability",
        type=_number,
        nargs="+",
        required=True,
        metavar="PCT",
        help="one or more availabilities in percent, e.g. 99.9 99.99",
    )
    _convention_option(parser)
    _window_options(parser)


def _configure_composite(parser: argparse.ArgumentParser) -> None:
    """Options of ``sla composite``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument(
        "--expr",
        required=True,
        help="expression of percentages: serial(...) multiplies, parallel(...) is a "
        "fallback/failover group; components may be labelled, e.g. db:99.95",
    )
    parser.add_argument("--target", type=_number, metavar="PCT", help="target availability")
    _convention_option(parser)


def _configure_budget(parser: argparse.ArgumentParser) -> None:
    """Options of ``sla budget``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument("--availability", type=_number, required=True, metavar="PCT")
    parser.add_argument("--deploys-per-month", type=_number, required=True, metavar="N")
    parser.add_argument(
        "--downtime-per-deploy-min",
        type=_number,
        required=True,
        metavar="MIN",
        help="downtime per deployment in minutes (0 for zero-downtime releases)",
    )
    parser.add_argument("--offline-migrations-per-year", type=_number, default=0.0, metavar="N")
    parser.add_argument(
        "--downtime-per-migration-min",
        type=_number,
        default=60.0,
        metavar="MIN",
        help="downtime per offline migration (default 60: the book's 'about an hour')",
    )
    _convention_option(parser)
    _window_options(parser)
    parser.add_argument(
        "--deploys-outside-window",
        action="store_true",
        help="deployments run outside the operating window: only an overrun past the "
        "nightly gap counts against the budget (needs --hours-per-day or --days-per-week)",
    )


def _configure_downtime_cost(parser: argparse.ArgumentParser) -> None:
    """Options of ``sla downtime-cost``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument(
        "--availability",
        type=_number,
        nargs="+",
        required=True,
        metavar="PCT",
        help="candidate availabilities to compare, e.g. 99.9 99.99",
    )
    revenue = parser.add_mutually_exclusive_group(required=True)
    revenue.add_argument("--revenue-per-hour", type=_number, metavar="AMOUNT")
    revenue.add_argument("--revenue-per-minute", type=_number, metavar="AMOUNT")
    _convention_option(parser)


# --- capacity -------------------------------------------------------------------------


def _configure_rps(parser: argparse.ArgumentParser) -> None:
    """Options of ``capacity rps``.

    Args:
        parser: Sub-parser.
    """
    volume = parser.add_argument_group("volume (choose one form)")
    volume.add_argument("--requests-per-day", type=_number, metavar="N")
    volume.add_argument("--requests-per-month", type=_number, metavar="N")
    volume.add_argument("--users", type=_number, metavar="N", help="users (DAU for --per day)")
    volume.add_argument("--requests-per-user", type=_number, metavar="R")
    volume.add_argument("--per", choices=("day", "month"), help="period of --requests-per-user")
    window = parser.add_argument_group("window and peak")
    window.add_argument(
        "--active-days",
        type=_number,
        metavar="D",
        help="active days per month for monthly volumes (default 30; the book's case uses 20)",
    )
    window.add_argument(
        "--active-hours",
        type=_number,
        default=24.0,
        metavar="H",
        help="active hours per day (24 for global 24/7 apps)",
    )
    window.add_argument(
        "--peak-share",
        type=_number,
        metavar="S",
        help="share of a day's requests arriving in the peak window, e.g. 0.8",
    )
    window.add_argument("--peak-hours", type=_number, metavar="H", help="peak window in hours")
    window.add_argument(
        "--peak-factor", type=_number, default=1.0, metavar="F", help="spike multiplier (>= 1)"
    )
    window.add_argument(
        "--headroom",
        type=_number,
        default=0.0,
        metavar="FRACTION",
        help="extra load-test headroom over the peak, e.g. 0.25 (Step 6: 0.2-0.3)",
    )
    window.add_argument(
        "--latency-ms", type=_number, metavar="MS", help="request duration for in-flight load"
    )


def _compute_rps(args: argparse.Namespace) -> RpsResult:
    """Resolve the volume form and estimate RPS.

    Args:
        args: Parsed arguments.

    Returns:
        The RPS estimate.

    Raises:
        CalcInputError: For a missing or conflicting volume form.
    """
    forms = (args.requests_per_day, args.requests_per_month, args.users)
    if sum(value is not None for value in forms) != 1:
        raise CalcInputError(
            "give one of --requests-per-day, --requests-per-month, or --users with "
            "--requests-per-user and --per day|month"
        )
    requests: float | None = None
    if args.users is not None:
        if args.requests_per_user is None or args.per is None:
            raise CalcInputError("--users needs --requests-per-user and --per day|month")
        per = args.per
    else:
        if args.per is not None or args.requests_per_user is not None:
            raise CalcInputError("--per only applies with --users (and --requests-per-user)")
        per = "day" if args.requests_per_day is not None else "month"
        requests = args.requests_per_day if per == "day" else args.requests_per_month
    return estimate_rps(
        per,
        requests=requests,
        users=args.users,
        requests_per_user=args.requests_per_user,
        active_days=args.active_days,
        active_hours=args.active_hours,
        peak_share=args.peak_share,
        peak_hours=args.peak_hours,
        peak_factor=args.peak_factor,
        headroom=args.headroom,
        latency_ms=args.latency_ms,
    )


def _configure_instances(parser: argparse.ArgumentParser) -> None:
    """Options of ``capacity instances``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument("--rps", type=_number, required=True, metavar="X", help="use the peak")
    parser.add_argument("--latency-ms", type=_number, required=True, metavar="MS")
    parser.add_argument("--threads-per-instance", type=_number, default=1, metavar="T")
    parser.add_argument(
        "--target-utilization",
        type=_number,
        default=1.0,
        metavar="U",
        help="planned handler utilization in (0, 1]; default 1.0 as in the book",
    )
    parser.add_argument(
        "--p95-latency-ms", type=_number, metavar="MS", help="also size at p95 latency"
    )


def _configure_storage(parser: argparse.ArgumentParser) -> None:
    """Options of ``capacity storage``.

    Args:
        parser: Sub-parser.
    """
    growth = parser.add_argument_group("growth form")
    growth.add_argument("--records-per-day", type=_number, metavar="N")
    growth.add_argument("--bytes-per-record", type=_bytes, metavar="SIZE", help="e.g. 2.5MB")
    growth.add_argument("--years", type=_number, metavar="Y")
    growth.add_argument("--days-per-year", type=_number, metavar="D", help="default 365")
    growth.add_argument(
        "--yearly-growth", type=_number, metavar="G", help="e.g. 0.2 for +20%% a year"
    )
    worst = parser.add_argument_group("worst-case form (book Step 3)")
    worst.add_argument("--users", type=_number, metavar="N")
    worst.add_argument("--items-per-user", type=_number, metavar="I")
    worst.add_argument("--max-item-bytes", type=_bytes, metavar="SIZE", help="e.g. 5MB")
    common = parser.add_argument_group("both forms")
    common.add_argument("--replicas", type=_number, default=1, metavar="N")
    common.add_argument("--cost-per-gb-month", type=_number, metavar="C")


def _compute_storage(args: argparse.Namespace) -> StorageResult:
    """Resolve the storage form and compute it.

    Args:
        args: Parsed arguments.

    Returns:
        The storage estimate.

    Raises:
        CalcInputError: For a missing or mixed form.
    """
    core_growth = (args.records_per_day, args.bytes_per_record)
    growth_options = (args.years, args.days_per_year, args.yearly_growth)
    worst = (args.users, args.items_per_user, args.max_item_bytes)
    has_growth = any(v is not None for v in core_growth)
    has_worst = any(v is not None for v in worst)
    if has_growth and has_worst:
        raise CalcInputError(
            "use either the growth form (--records-per-day ...) or the worst-case form "
            "(--users ...), not both"
        )
    if has_worst:
        if any(v is not None for v in growth_options):
            raise CalcInputError(
                "--years, --days-per-year and --yearly-growth only apply to the growth form"
            )
        if any(v is None for v in worst):
            raise CalcInputError(
                "the worst-case form needs --users, --items-per-user and --max-item-bytes"
            )
        return storage_worst_case(
            args.users,
            args.items_per_user,
            args.max_item_bytes,
            replicas=args.replicas,
            cost_per_gb_month=args.cost_per_gb_month,
        )
    if not has_growth and all(v is None for v in growth_options):
        raise CalcInputError(
            "choose one form: --records-per-day/--bytes-per-record/--years (growth) or "
            "--users/--items-per-user/--max-item-bytes (worst case)"
        )
    if any(v is None for v in (*core_growth, args.years)):
        raise CalcInputError(
            "the growth form needs --records-per-day, --bytes-per-record and --years"
        )
    return storage_growth(
        args.records_per_day,
        args.bytes_per_record,
        args.years,
        days_per_year=365.0 if args.days_per_year is None else args.days_per_year,
        yearly_growth=0.0 if args.yearly_growth is None else args.yearly_growth,
        replicas=args.replicas,
        cost_per_gb_month=args.cost_per_gb_month,
    )


def _configure_runway(parser: argparse.ArgumentParser) -> None:
    """Options of ``capacity runway``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument("--breaking-point-users", type=_number, required=True, metavar="N")
    parser.add_argument("--current-users", type=_number, required=True, metavar="N")
    growth = parser.add_mutually_exclusive_group(required=True)
    growth.add_argument(
        "--monthly-growth-users", type=_number, metavar="N", help="linear growth (book)"
    )
    growth.add_argument(
        "--monthly-growth-rate",
        type=_number,
        metavar="R",
        help="compound growth per month, e.g. 0.05 (plugin addition)",
    )


# --- economics ------------------------------------------------------------------------


def _configure_payback(parser: argparse.ArgumentParser) -> None:
    """Options of ``economics payback``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument("--current-monthly", type=_number, required=True, metavar="C0")
    parser.add_argument("--new-monthly", type=_number, required=True, metavar="C1")
    parser.add_argument(
        "--migration-cost",
        type=_number,
        required=True,
        metavar="M",
        help="one-time cost including refactoring into cohesive modules",
    )
    parser.add_argument(
        "--extra-monthly",
        type=_number,
        default=0.0,
        metavar="A",
        help="added monthly cost of operating a distributed system",
    )


def _configure_license(parser: argparse.ArgumentParser) -> None:
    """Options of ``economics license``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument("--component-monthly", type=_number, required=True, metavar="C")
    parser.add_argument("--license-price", type=_number, required=True, metavar="P")


def _configure_share(parser: argparse.ArgumentParser) -> None:
    """Options of ``economics component-share``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument("--component-monthly", type=_number, required=True, metavar="C")
    parser.add_argument("--running-monthly", type=_number, required=True, metavar="R")


def _configure_scale(parser: argparse.ArgumentParser) -> None:
    """Options of ``economics scale-vs-extract``.

    Args:
        parser: Sub-parser.
    """
    parser.add_argument(
        "--instances",
        type=_number,
        required=True,
        metavar="N",
        help="peak instances needed for the hot feature",
    )
    parser.add_argument("--whole-app-monthly", type=_number, required=True, metavar="C")
    parser.add_argument("--module-monthly", type=_number, required=True, metavar="C")
    parser.add_argument("--extraction-cost", type=_number, required=True, metavar="E")
    parser.add_argument(
        "--extra-monthly",
        type=_number,
        default=0.0,
        metavar="A",
        help="added monthly cost of running another unit (plugin addition)",
    )


# --- registry -------------------------------------------------------------------------

CALCULATIONS: tuple[Calculation[Any], ...] = (
    Calculation(
        "sla",
        "downtime",
        "allowed downtime per year, month, week and day",
        "Allowed downtime = (1 - availability) x period (book Step 3). With an operating "
        "window (--hours-per-day, --days-per-week) every period holds its operating time "
        "only, for SLAs scoped to business hours.",
        (
            "pa sla downtime --availability 99.9",
            "pa sla downtime --availability 99.5 99.9 99.99 --convention book",
            "pa sla downtime --availability 99.9 --hours-per-day 14 --days-per-week 6",
        ),
        _configure_downtime,
        lambda a: downtime_table(a.availability, a.convention, window=_window(a)),
        downtime_sheet,
    ),
    Calculation(
        "sla",
        "composite",
        "composite availability of serial/parallel components",
        "Serial components multiply; parallel (fallback/failover) groups combine as "
        "1 - (1 - A)(1 - B) (book Step 3). The expression is parsed, never evaluated.",
        (
            'pa sla composite --expr "serial(99.9, parallel(99.5, 99.5), 99.95)"',
            'pa sla composite --expr "serial(api:99.95, db:99.99)" --target 99.9',
        ),
        _configure_composite,
        lambda a: composite(a.expr, target_pct=a.target, convention=a.convention),
        composite_sheet,
    ),
    Calculation(
        "sla",
        "budget",
        "planned downtime versus the monthly downtime budget",
        "Deployments and offline migrations consume the same budget as incidents. With an "
        "operating window, only downtime inside it counts; --deploys-outside-window takes "
        "off-hours deployments out of the budget (book Step 5: an off-hours window makes "
        "basic deployment acceptable).",
        (
            "pa sla budget --availability 99.9 --deploys-per-month 8 --downtime-per-deploy-min 5",
            "pa sla budget --availability 99.9 --deploys-per-month 20 --downtime-per-deploy-min 5 "
            "--hours-per-day 14 --days-per-week 6 --deploys-outside-window",
        ),
        _configure_budget,
        lambda a: downtime_budget(
            a.availability,
            a.deploys_per_month,
            a.downtime_per_deploy_min,
            offline_migrations_per_year=a.offline_migrations_per_year,
            downtime_per_migration_min=a.downtime_per_migration_min,
            convention=a.convention,
            window=_window(a),
            deploys_outside_window=a.deploys_outside_window,
        ),
        budget_sheet,
    ),
    Calculation(
        "sla",
        "downtime-cost",
        "yearly revenue lost to the downtime each SLA allows",
        "Choose the nines from money: cost per minute x minutes down (book Step 3).",
        (
            "pa sla downtime-cost --availability 99.9 99.99 --revenue-per-hour 600000",
            "pa sla downtime-cost --availability 99.9 --revenue-per-minute 10000",
        ),
        _configure_downtime_cost,
        lambda a: downtime_cost(
            a.availability,
            revenue_per_minute=a.revenue_per_minute,
            revenue_per_hour=a.revenue_per_hour,
            convention=a.convention,
        ),
        downtime_cost_sheet,
    ),
    Calculation(
        "capacity",
        "rps",
        "average and peak requests per second with the 3x check",
        "Average RPS = requests / active seconds; always prints average, peak and the "
        "book's 3x (2-5x) headroom check.",
        (
            "pa capacity rps --requests-per-day 1000000",
            "pa capacity rps --users 10000 --requests-per-user 100 --per day --active-hours 8",
            "pa capacity rps --requests-per-month 630000000 --active-days 20 --active-hours 12 "
            "--peak-share 0.8 --peak-hours 1",
        ),
        _configure_rps,
        _compute_rps,
        rps_sheet,
    ),
    Calculation(
        "capacity",
        "instances",
        "threads and instances for a request rate",
        "Threads = RPS x latency / 1000 ms; instances = threads / threads per instance, "
        "rounded up (book Step 7).",
        ("pa capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4",),
        _configure_instances,
        lambda a: size_instances(
            a.rps,
            a.latency_ms,
            threads_per_instance=a.threads_per_instance,
            target_utilization=a.target_utilization,
            p95_latency_ms=a.p95_latency_ms,
        ),
        instances_sheet,
    ),
    Calculation(
        "capacity",
        "storage",
        "storage growth or worst-case size and cost",
        "Growth form: daily records x size, compounding yearly. Worst-case form (book "
        "Step 3): users x items per user x maximum item size.",
        (
            "pa capacity storage --records-per-day 100000 --bytes-per-record 2.5MB --years 3",
            "pa capacity storage --users 10000 --items-per-user 10 --max-item-bytes 3MB "
            "--cost-per-gb-month 0.02",
        ),
        _configure_storage,
        _compute_storage,
        storage_sheet,
    ),
    Calculation(
        "capacity",
        "runway",
        "months until load reaches the breaking point",
        "Runway = (breaking point - current) / monthly growth, with the book's planning "
        "trigger at about 77-83% of the breaking point (Step 6).",
        (
            "pa capacity runway --breaking-point-users 30000 --current-users 10000 "
            "--monthly-growth-users 1000",
        ),
        _configure_runway,
        lambda a: runway(
            a.breaking_point_users,
            a.current_users,
            monthly_growth_users=a.monthly_growth_users,
            monthly_growth_rate=a.monthly_growth_rate,
        ),
        runway_sheet,
    ),
    Calculation(
        "economics",
        "payback",
        "migration P&L: months until savings repay the migration",
        "Payback = migration cost / (monthly savings - added distribution cost) (book Step 7).",
        (
            "pa economics payback --current-monthly 30000 --new-monthly 15000 "
            "--migration-cost 500000",
        ),
        _configure_payback,
        lambda a: payback(
            a.current_monthly, a.new_monthly, a.migration_cost, extra_monthly=a.extra_monthly
        ),
        payback_sheet,
    ),
    Calculation(
        "economics",
        "license",
        "licences needed to pay for a component",
        "Break-even = ceil(component cost / licence price) (book Step 3).",
        ("pa economics license --component-monthly 1000 --license-price 100",),
        _configure_license,
        lambda a: license_break_even(a.component_monthly, a.license_price),
        license_break_even_sheet,
    ),
    Calculation(
        "economics",
        "component-share",
        "a new component's cost as a share of running costs",
        "Share = component cost / running costs x 100; 100% -> think for days, 10% -> "
        "still a lot, 0.1% -> just add it (book Step 3).",
        ("pa economics component-share --component-monthly 100 --running-monthly 100000",),
        _configure_share,
        lambda a: component_share(a.component_monthly, a.running_monthly),
        component_share_sheet,
    ),
    Calculation(
        "economics",
        "scale-vs-extract",
        "scale the whole app or extract the hot module",
        "Monthly saving = N x (whole-app instance - module instance); do not extract when "
        "it costs more than a year of savings (book Step 4).",
        (
            "pa economics scale-vs-extract --instances 200 --whole-app-monthly 50 "
            "--module-monthly 5 --extraction-cost 10000",
        ),
        _configure_scale,
        lambda a: scale_vs_extract(
            a.instances,
            a.whole_app_monthly,
            a.module_monthly,
            a.extraction_cost,
            extra_monthly=a.extra_monthly,
        ),
        scale_vs_extract_sheet,
    ),
)
"""Every calculation, in help order (Registry)."""


def _handler(calc: Calculation[Any]) -> Callable[[argparse.Namespace, TextIO], int]:
    """Build the ``_run(args, out) -> int`` handler for one calculation (Template Method).

    Args:
        calc: The calculation.

    Returns:
        Handler that computes, renders and emits the result.
    """

    def _run(args: argparse.Namespace, out: TextIO) -> int:
        """Compute, render and emit one calculation.

        Args:
            args: Parsed arguments.
            out: Output stream.

        Returns:
            Exit status 0.

        Raises:
            ConfigError: For invalid input (the CLI root exits 2).
        """
        try:
            result = calc.compute(args)
        except CalcInputError as exc:
            raise ConfigError(str(exc)) from exc
        fmt = output_format(args, "text")
        text = None if fmt == "json" else render(calc.present(result), fmt)
        emit(out, command=command_name(args), fmt=fmt, result=result, text=text)
        return EXIT_OK

    return _run


def _epilog(examples: Sequence[str]) -> str:
    """Build a ``--help`` epilog with examples and the method credit.

    Args:
        examples: Example invocations.

    Returns:
        Epilog text.
    """
    lines = ["Examples:", *(f"  {e}" for e in examples), "", _CREDIT]
    return "\n".join(lines)


def register_cli(sub: SubParsers) -> None:
    """Register the ``sla``, ``capacity`` and ``economics`` command groups.

    Args:
        sub: Root sub-parser action.
    """
    for group, group_help in GROUPS:
        parser = sub.add_parser(
            group,
            help=group_help,
            description=group_help[0].upper() + group_help[1:] + ".",
            allow_abbrev=False,
        )
        calcs = parser.add_subparsers(
            dest="calculation", metavar="<calculation>", title="calculations"
        )
        for calc in (c for c in CALCULATIONS if c.group == group):
            leaf = calcs.add_parser(
                calc.name,
                parents=[common_parent()],
                help=calc.help,
                description=calc.description,
                epilog=_epilog(calc.examples),
                formatter_class=argparse.RawDescriptionHelpFormatter,
                allow_abbrev=False,
            )
            calc.configure(leaf)
            leaf.set_defaults(func=_handler(calc))
