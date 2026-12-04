"""Availability calculators: allowed downtime, composite SLA, downtime budget and cost.

Book Step 3 (F1-F4, D6, D7, P4, P5): allowed downtime is ``(1 - A) x period``; serial
components multiply; fallback/failover pairs combine as ``1 - (1 - A)(1 - B)``; the
number of nines is chosen from money (cost per minute x minutes down).

Year conventions (``--convention``):

* ``365`` (plugin default) — an exact 365-day year.
* ``book`` — 362.2425 days (31,297,752 s). Every yearly figure the book prints
  (e.g. 99.9 % → 8h 41m 38s) reproduces exactly with this year length, so use it to
  check numbers against the book.
* ``365.2425`` — the Gregorian average year used by common uptime calculators.

Operating window (plugin addition, ``--hours-per-day`` / ``--days-per-week``): an SLA
scoped to business hours counts downtime only inside the window, so every period is
scaled to its operating time (the book's Step 3 "active window" applied to the SLA).
Deploys scheduled outside the window use none of the budget (book Step 5: an off-hours
window makes basic deployment acceptable); only an overrun past the nightly gap counts.

Examples:
    >>> allowed_downtime(99.9).periods[0].human
    '8h 45m 36s'
    >>> allowed_downtime(99.9, "book").periods[0].human
    '8h 41m 37.75s'
    >>> composite("serial(99.9, 99.5)").exact_availability
    '0.994005'
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from pragmatic_arch.calc.common import (
    BOOK,
    PLUGIN,
    CalcInputError,
    Note,
    exact,
    fmt_duration,
    fmt_num,
    non_negative,
    positive,
    within,
)
from pragmatic_arch.calc.expr import (
    CompositeStep,
    availability,
    components,
    decimal_text,
    explain,
    parse,
    to_text,
)

DAY_SECONDS = 86_400
BOOK_YEAR_DAYS = 362.2425
"""Year length implied by the book's printed downtime figures (31,297,752 s)."""
DEFAULT_CONVENTION = "365"
TIGHT_SHARE_PCT = 50.0
"""Budget share above which planned downtime is called "tight" (plugin default)."""


@dataclass(frozen=True)
class Convention:
    """A year-length convention for downtime periods.

    Attributes:
        name: CLI value.
        year_days: Days in the year.
        description: Human description.
        source: :data:`BOOK` or :data:`PLUGIN`.
    """

    name: str
    year_days: float
    description: str
    source: str


CONVENTIONS: Mapping[str, Convention] = MappingProxyType(
    {
        "365": Convention("365", 365.0, "365-day year", PLUGIN),
        "book": Convention(
            "book",
            BOOK_YEAR_DAYS,
            "362.2425-day year (reproduces the book's printed yearly figures)",
            BOOK,
        ),
        "365.2425": Convention("365.2425", 365.2425, "Gregorian average year", PLUGIN),
    }
)


@dataclass(frozen=True)
class OperatingWindow:
    """The hours an SLA applies to (Value Object); 24 x 7 is the whole calendar.

    Attributes:
        hours_per_day: Operating hours per operating day, ``0 < h <= 24``.
        days_per_week: Operating days per week, ``0 < d <= 7``.

    Examples:
        >>> OperatingWindow(14, 6).share
        0.5
    """

    hours_per_day: float = 24.0
    days_per_week: float = 7.0

    @property
    def fraction(self) -> Fraction:
        """Exact share of the calendar inside the window."""
        return exact(self.hours_per_day) / 24 * exact(self.days_per_week) / 7

    @property
    def share(self) -> float:
        """Share of the calendar inside the window (0-1)."""
        return float(self.fraction)

    @property
    def gap_minutes(self) -> float:
        """Shortest regular gap outside the window: the night between operating days.

        With 24-hour days the gap is the free days of the week instead.
        """
        if self.hours_per_day < 24:
            return (24 - self.hours_per_day) * 60
        return (7 - self.days_per_week) * 1440

    def describe(self) -> str:
        """Describe the window for a worksheet.

        Returns:
            E.g. ``"14 h a day, 6 days a week (50% of the calendar)"``.
        """
        return (
            f"{fmt_num(self.hours_per_day)} h a day, {fmt_num(self.days_per_week)} days a "
            f"week ({fmt_num(self.share * 100)}% of the calendar)"
        )


def operating_window(
    hours_per_day: float | None = None, days_per_week: float | None = None
) -> OperatingWindow | None:
    """Build and validate an operating window from optional CLI values.

    Args:
        hours_per_day: Operating hours per day (default 24 when only days are given).
        days_per_week: Operating days per week (default 7 when only hours are given).

    Returns:
        The window, or ``None`` when neither value is given (24/7).

    Raises:
        CalcInputError: For values outside ``(0, 24]`` hours or ``(0, 7]`` days.
    """
    if hours_per_day is None and days_per_week is None:
        return None
    hours = 24.0 if hours_per_day is None else hours_per_day
    days = 7.0 if days_per_week is None else days_per_week
    within("hours-per-day", positive("hours-per-day", hours), 0.0, 24.0)
    within("days-per-week", positive("days-per-week", days), 0.0, 7.0)
    return OperatingWindow(float(hours), float(days))


@dataclass(frozen=True)
class Period:
    """A reporting period.

    Attributes:
        name: Key, e.g. ``month_30d``.
        label: Display label.
        seconds: Period length in seconds.
    """

    name: str
    label: str
    seconds: float


@dataclass(frozen=True)
class PeriodDowntime:
    """Allowed downtime in one period.

    Attributes:
        period: Period key.
        label: Display label.
        period_seconds: Period length.
        downtime_seconds: Allowed downtime.
        downtime_minutes: Allowed downtime in minutes.
        human: E.g. ``"8h 45m 36s"``.
    """

    period: str
    label: str
    period_seconds: float
    downtime_seconds: float
    downtime_minutes: float
    human: str


@dataclass(frozen=True)
class Downtime:
    """Allowed downtime for one availability across all periods.

    Attributes:
        availability_pct: Availability in percent.
        unavailability: ``1 - A`` as a fraction of 1.
        convention: Convention name.
        year_days: Days in the convention's year.
        periods: One entry per period (year, month avg, month 30 d, week, day).
        window: Operating window the SLA applies to (``None`` = 24/7).
    """

    availability_pct: float
    unavailability: float
    convention: str
    year_days: float
    periods: tuple[PeriodDowntime, ...]
    window: OperatingWindow | None = None

    def seconds(self, period: str) -> float:
        """Return the allowed downtime of one period.

        Args:
            period: ``year``, ``month_avg``, ``month_30d``, ``week`` or ``day``.

        Returns:
            Seconds of allowed downtime.

        Raises:
            KeyError: For an unknown period.
        """
        for entry in self.periods:
            if entry.period == period:
                return entry.downtime_seconds
        raise KeyError(period)


@dataclass(frozen=True)
class DowntimeTable:
    """Allowed downtime for several availabilities under one convention.

    Attributes:
        convention: Convention name.
        convention_description: Human description of the year length.
        convention_source: :data:`BOOK` or :data:`PLUGIN`.
        year_days: Days in the year.
        rows: One :class:`Downtime` per availability, in input order.
        notes: Provenance-tagged explanations.
        window: Operating window the SLA applies to (``None`` = 24/7).
    """

    convention: str
    convention_description: str
    convention_source: str
    year_days: float
    rows: tuple[Downtime, ...]
    notes: tuple[Note, ...]
    window: OperatingWindow | None = None


@dataclass(frozen=True)
class CompositeResult:
    """Composite availability of an expression, with the full working.

    Attributes:
        expression: Canonical expression text.
        availability_pct: Composite availability in percent.
        exact_availability: Exact composite as a decimal fraction of 1.
        weakest_component_pct: Lowest single component.
        component_count: Number of components.
        tree: Worked evaluation per node.
        downtime: Allowed downtime implied by the composite.
        target_pct: Target availability, if given.
        meets_target: Whether the composite reaches the target (``None`` without one).
        gap_pct: Composite minus target in percentage points (``None`` without one).
        notes: Provenance-tagged explanations.
    """

    expression: str
    availability_pct: float
    exact_availability: str
    weakest_component_pct: float
    component_count: int
    tree: CompositeStep
    downtime: Downtime
    target_pct: float | None
    meets_target: bool | None
    gap_pct: float | None
    notes: tuple[Note, ...]


@dataclass(frozen=True)
class BudgetResult:
    """Monthly downtime budget versus planned downtime.

    Attributes:
        availability_pct: Availability in percent.
        convention: Convention name (the month is year / 12).
        month_seconds: Month length used.
        allowed_minutes: Allowed downtime per month.
        deploys_per_month: Deployments per month.
        downtime_per_deploy_min: Downtime per deployment.
        deploy_minutes: Deployment downtime per month.
        offline_migrations_per_year: Offline migrations per year.
        downtime_per_migration_min: Downtime per offline migration.
        migration_minutes_per_month: Migration downtime amortised per month.
        planned_minutes: Total planned downtime per month.
        remaining_minutes: Budget left for unplanned incidents (negative when exceeded).
        used_share_pct: Planned share of the budget (``None`` when the budget is zero).
        max_deploys_per_month: Deployments that fit after migrations (``None`` when
            deployments cause no downtime).
        verdict: ``fits``, ``tight`` or ``exceeds``.
        notes: Provenance-tagged explanations.
        window: Operating window the SLA applies to (``None`` = 24/7).
        deploys_outside_window: Deployments are scheduled outside the window.
        counted_minutes_per_deploy: Downtime of one deployment that counts against the
            budget (the overrun past the nightly gap when deploying outside the window).
    """

    availability_pct: float
    convention: str
    month_seconds: float
    allowed_minutes: float
    deploys_per_month: float
    downtime_per_deploy_min: float
    deploy_minutes: float
    offline_migrations_per_year: float
    downtime_per_migration_min: float
    migration_minutes_per_month: float
    planned_minutes: float
    remaining_minutes: float
    used_share_pct: float | None
    max_deploys_per_month: int | None
    verdict: str
    notes: tuple[Note, ...]
    window: OperatingWindow | None = None
    deploys_outside_window: bool = False
    counted_minutes_per_deploy: float | None = None


@dataclass(frozen=True)
class DowntimeCostRow:
    """Yearly cost of the downtime one availability allows.

    Attributes:
        availability_pct: Availability in percent.
        downtime_minutes_per_year: Allowed downtime per year.
        cost_per_year: Revenue lost per year at full use of the budget.
        cost_per_month: ``cost_per_year / 12``.
        saving_vs_previous: Saving compared with the previous row (``None`` for the first).
    """

    availability_pct: float
    downtime_minutes_per_year: float
    cost_per_year: float
    cost_per_month: float
    saving_vs_previous: float | None


@dataclass(frozen=True)
class DowntimeCostTable:
    """Downtime cost for candidate availabilities.

    Attributes:
        convention: Convention name.
        revenue_per_minute: Revenue (or cost) per minute of downtime.
        revenue_per_hour: The same per hour.
        rows: One row per availability, in input order.
        notes: Provenance-tagged explanations.
    """

    convention: str
    revenue_per_minute: float
    revenue_per_hour: float
    rows: tuple[DowntimeCostRow, ...]
    notes: tuple[Note, ...]


def _convention(name: str) -> Convention:
    """Look up a convention.

    Args:
        name: Convention name.

    Returns:
        The convention.

    Raises:
        CalcInputError: For an unknown name.
    """
    try:
        return CONVENTIONS[name]
    except KeyError:
        *first, last = CONVENTIONS
        raise CalcInputError(
            f"unknown convention {name!r} (choose {', '.join(first)} or {last})"
        ) from None


def periods(
    convention: str = DEFAULT_CONVENTION, window: OperatingWindow | None = None
) -> tuple[Period, ...]:
    """Return the reporting periods for a convention, as operating time in a window.

    Args:
        convention: Convention name.
        window: Operating window (``None`` = 24/7); each period then holds only its
            operating seconds, and the day becomes one operating day.

    Returns:
        Year, average month (year / 12), 30-day month, week and day.

    Raises:
        CalcInputError: For an unknown convention.
    """
    share = Fraction(1) if window is None else window.fraction
    year = float(exact(_convention(convention).year_days) * DAY_SECONDS * share)
    day = DAY_SECONDS if window is None else float(exact(window.hours_per_day) * 3600)
    return (
        Period("year", "Year", year),
        Period("month_avg", "Month (avg)", year / 12),
        Period("month_30d", "Month (30 d)", float(30 * DAY_SECONDS * share)),
        Period("week", "Week", float(7 * DAY_SECONDS * share)),
        Period("day", "Day" if window is None else "Operating day", float(day)),
    )


def _unavailability(availability_pct: float) -> Fraction:
    """Validate an availability and return ``1 - A`` exactly.

    Args:
        availability_pct: Availability in percent.

    Returns:
        Unavailability as an exact fraction of 1.

    Raises:
        CalcInputError: When the availability is outside 0-100.
    """
    within("availability", availability_pct, 0.0, 100.0)
    return (100 - exact(availability_pct)) / 100


def allowed_downtime(
    availability_pct: float,
    convention: str = DEFAULT_CONVENTION,
    *,
    window: OperatingWindow | None = None,
) -> Downtime:
    """Compute the downtime an availability allows per year, month, week and day (F1).

    Args:
        availability_pct: Availability in percent, ``0``-``100``.
        convention: Year convention.
        window: Operating window the SLA applies to (``None`` = 24/7).

    Returns:
        Allowed downtime per period (operating time only, inside a window).

    Raises:
        CalcInputError: For an out-of-range availability or unknown convention.
    """
    down = _unavailability(availability_pct)
    rows = []
    for period in periods(convention, window):
        seconds = float(down * exact(period.seconds))
        rows.append(
            PeriodDowntime(
                period.name,
                period.label,
                period.seconds,
                seconds,
                seconds / 60,
                fmt_duration(seconds),
            )
        )
    return Downtime(
        float(availability_pct),
        float(down),
        convention,
        CONVENTIONS[convention].year_days,
        tuple(rows),
        window,
    )


def _window_notes(window: OperatingWindow | None) -> tuple[Note, ...]:
    """Explain an operating window, if any.

    Args:
        window: Operating window.

    Returns:
        One note, or none for 24/7.
    """
    if window is None:
        return ()
    return (
        Note(
            PLUGIN,
            f"SLA scoped to an operating window of {window.describe()}: only downtime "
            "inside the window counts, so each period holds its operating time only.",
        ),
    )


def _convention_notes(convention: str) -> tuple[Note, ...]:
    """Explain the chosen year convention.

    Args:
        convention: Convention name.

    Returns:
        One note.
    """
    if convention == "book":
        return (
            Note(
                BOOK,
                "Year of 362.2425 days: reproduces every yearly figure the book "
                "prints (e.g. 99.9% → 8h 41m 38s).",
            ),
        )
    if convention == "365.2425":
        return (
            Note(
                PLUGIN,
                "Gregorian average year (365.2425 days), as used by common uptime calculators.",
            ),
        )
    return (
        Note(
            PLUGIN,
            "Exact 365-day year; use --convention book to match the book's "
            "printed figures (they imply a 362.2425-day year).",
        ),
    )


def downtime_table(
    availabilities: Sequence[float],
    convention: str = DEFAULT_CONVENTION,
    *,
    window: OperatingWindow | None = None,
) -> DowntimeTable:
    """Compute allowed downtime for one or more availabilities.

    Args:
        availabilities: Availabilities in percent.
        convention: Year convention.
        window: Operating window the SLA applies to (``None`` = 24/7).

    Returns:
        The table with notes.

    Raises:
        CalcInputError: For no availabilities or invalid inputs.
    """
    if not availabilities:
        raise CalcInputError("give at least one availability")
    rows = tuple(allowed_downtime(a, convention, window=window) for a in availabilities)
    info = _convention(convention)
    notes = (
        Note(BOOK, "Allowed downtime = (1 - availability) x period."),
        *_convention_notes(convention),
        *_window_notes(window),
        Note(PLUGIN, "Month (avg) = year / 12; Month (30 d) is the common SLA window."),
        Note(
            BOOK,
            "Common targets are 99.5%, 99.9% and 99.99%; 99.999% needs complex "
            "failover plus fallback. Pick the nines from money (pa sla downtime-cost).",
        ),
    )
    return DowntimeTable(
        convention, info.description, info.source, info.year_days, rows, notes, window
    )


def composite(
    expression: str, *, target_pct: float | None = None, convention: str = DEFAULT_CONVENTION
) -> CompositeResult:
    """Evaluate a ``serial(...)``/``parallel(...)`` availability expression (P4).

    Args:
        expression: Expression text (percentages), see :mod:`pragmatic_arch.calc.expr`.
        target_pct: Optional target availability to compare against.
        convention: Year convention for the implied downtime.

    Returns:
        The composite with its working, downtime and target gap.

    Raises:
        CalcInputError: For syntax errors or out-of-range values.
    """
    if target_pct is not None:
        within("target", target_pct, 0.0, 100.0)
    node = parse(expression)
    value = availability(node)
    leaves = components(node)
    percent = float(value * 100)
    notes = [
        Note(
            BOOK,
            "Serial components on one request path multiply, so each one lowers the composite.",
        ),
        Note(
            BOOK,
            "A fallback (another mechanism) or failover (another instance) in "
            "parallel gives 1 - (1 - A) x (1 - B).",
        ),
        Note(
            PLUGIN,
            "Parallel groups generalise to n members and assume independent "
            "failures with full takeover.",
        ),
        Note(
            PLUGIN,
            "Arithmetic is exact: the book rounds its examples, but a serial "
            "chain always stays below its weakest member.",
        ),
        Note(
            BOOK,
            "Also reserve budget for non-infrastructure downtime: offline "
            "migrations, crashing bugs, misconfiguration.",
        ),
    ]
    meets: bool | None = None
    gap: float | None = None
    if target_pct is not None:
        meets = value * 100 >= exact(target_pct)
        gap = float(value * 100 - exact(target_pct))
        if not meets:
            notes.append(
                Note(
                    BOOK,
                    "To close the gap: accept it, add a fallback or add "
                    "failover; both raise running cost and complexity.",
                )
            )
    if any(0 < leaf.percent <= 1 for leaf in leaves):
        notes.append(Note(PLUGIN, "Values are percentages: 0.999 means 0.999%, not 99.9%."))
    return CompositeResult(
        expression=to_text(node),
        availability_pct=percent,
        exact_availability=decimal_text(value, max_places=30),
        weakest_component_pct=float(min(leaf.percent for leaf in leaves)),
        component_count=len(leaves),
        tree=explain(node),
        downtime=allowed_downtime(min(100.0, max(0.0, percent)), convention),
        target_pct=None if target_pct is None else float(target_pct),
        meets_target=meets,
        gap_pct=gap,
        notes=tuple(notes),
    )


def downtime_budget(  # noqa: PLR0913 - mirrors the CLI flags one-to-one
    availability_pct: float,
    deploys_per_month: float,
    downtime_per_deploy_min: float,
    *,
    offline_migrations_per_year: float = 0.0,
    downtime_per_migration_min: float = 60.0,
    convention: str = DEFAULT_CONVENTION,
    window: OperatingWindow | None = None,
    deploys_outside_window: bool = False,
) -> BudgetResult:
    """Check planned downtime (deployments, offline migrations) against the monthly budget.

    Args:
        availability_pct: Availability in percent.
        deploys_per_month: Deployments per month.
        downtime_per_deploy_min: Minutes of downtime per deployment (0 = zero-downtime).
        offline_migrations_per_year: Offline database migrations per year.
        downtime_per_migration_min: Minutes of downtime per offline migration (the book
            puts an offline migration at about an hour).
        convention: Year convention (the month is year / 12).
        window: Operating window the SLA applies to (``None`` = 24/7).
        deploys_outside_window: Deployments run outside the window, so only an overrun
            past the nightly gap counts against the budget.

    Returns:
        Budget, planned use, remainder and verdict.

    Raises:
        CalcInputError: For negative or out-of-range inputs, or deployments outside a
            window that leaves no time outside it.
    """
    non_negative("deploys-per-month", deploys_per_month)
    non_negative("downtime-per-deploy-min", downtime_per_deploy_min)
    non_negative("offline-migrations-per-year", offline_migrations_per_year)
    non_negative("downtime-per-migration-min", downtime_per_migration_min)
    if deploys_outside_window and (window is None or window.gap_minutes <= 0):
        raise CalcInputError(
            "deploys outside the operating window need a window with time outside it "
            "(--hours-per-day below 24 or --days-per-week below 7)"
        )
    down = allowed_downtime(availability_pct, convention, window=window)
    month = periods(convention, window)[1].seconds
    allowed = down.seconds("month_avg") / 60
    counted = float(downtime_per_deploy_min)
    if deploys_outside_window and window is not None:
        counted = max(0.0, counted - window.gap_minutes)
    deploy = deploys_per_month * counted
    migrations = offline_migrations_per_year * downtime_per_migration_min / 12
    planned = deploy + migrations
    share = (planned / allowed * 100) if allowed > 0 else (0.0 if planned == 0 else None)
    if share is None or planned > allowed:
        verdict = "exceeds"
    elif share > TIGHT_SHARE_PCT:
        verdict = "tight"
    else:
        verdict = "fits"
    max_deploys = (
        None if counted == 0 else max(0, math.floor(round((allowed - migrations) / counted, 9)))
    )
    notes = [
        Note(
            BOOK,
            "Planned downtime (deployments, offline migrations of about an hour) and "
            "unplanned incidents share one budget.",
        ),
        Note(PLUGIN, "Month = year / 12 under the chosen convention."),
        *_window_notes(window),
        Note(
            PLUGIN,
            f"'tight' means planned downtime uses more than {TIGHT_SHARE_PCT:g}% of "
            "the budget, leaving little for incidents.",
        ),
    ]
    if deploys_outside_window:
        notes.append(
            Note(
                BOOK,
                "Deploying in an off-hours window makes basic deployment acceptable "
                "(Step 5); a deploy that overruns into the operating window counts "
                "against the budget, so roll back by default.",
            )
        )
    if verdict != "fits":
        notes.append(
            Note(
                BOOK,
                "Release strategies without downtime (rolling, blue-green, "
                "canary) take deployments out of the budget (Step 5).",
            )
        )
    return BudgetResult(
        availability_pct=float(availability_pct),
        convention=convention,
        month_seconds=month,
        allowed_minutes=allowed,
        deploys_per_month=float(deploys_per_month),
        downtime_per_deploy_min=float(downtime_per_deploy_min),
        deploy_minutes=deploy,
        offline_migrations_per_year=float(offline_migrations_per_year),
        downtime_per_migration_min=float(downtime_per_migration_min),
        migration_minutes_per_month=migrations,
        planned_minutes=planned,
        remaining_minutes=allowed - planned,
        used_share_pct=share,
        max_deploys_per_month=max_deploys,
        verdict=verdict,
        notes=tuple(notes),
        window=window,
        deploys_outside_window=deploys_outside_window,
        counted_minutes_per_deploy=counted,
    )


def downtime_loss(cost_per_minute: float, minutes: float) -> float:
    """Revenue lost to downtime: cost per minute x minutes down (book F2).

    Args:
        cost_per_minute: Revenue or cost per minute of downtime.
        minutes: Minutes of downtime.

    Returns:
        Loss.

    Raises:
        CalcInputError: For negative inputs.

    Examples:
        >>> downtime_loss(10_000, 522)
        5220000.0
    """
    non_negative("cost-per-minute", cost_per_minute)
    non_negative("minutes", minutes)
    return float(cost_per_minute) * float(minutes)


def downtime_cost(
    availabilities: Sequence[float],
    *,
    revenue_per_minute: float | None = None,
    revenue_per_hour: float | None = None,
    convention: str = DEFAULT_CONVENTION,
) -> DowntimeCostTable:
    """Compare the yearly cost of the downtime each candidate availability allows (P5).

    Args:
        availabilities: Candidate availabilities in percent.
        revenue_per_minute: Revenue lost per minute of downtime.
        revenue_per_hour: Revenue lost per hour (alternative to ``revenue_per_minute``).
        convention: Year convention.

    Returns:
        One row per availability with the saving versus the previous row.

    Raises:
        CalcInputError: For missing, conflicting or invalid inputs.
    """
    if revenue_per_hour is not None and revenue_per_minute is None:
        per_minute = non_negative("revenue-per-hour", revenue_per_hour) / 60
    elif revenue_per_minute is not None and revenue_per_hour is None:
        per_minute = non_negative("revenue-per-minute", revenue_per_minute)
    else:
        raise CalcInputError("give exactly one of revenue-per-minute or revenue-per-hour")
    if not availabilities:
        raise CalcInputError("give at least one availability")
    rows: list[DowntimeCostRow] = []
    for pct in availabilities:
        minutes = allowed_downtime(pct, convention).seconds("year") / 60
        cost = downtime_loss(per_minute, minutes)
        previous = rows[-1].cost_per_year if rows else None
        rows.append(
            DowntimeCostRow(
                float(pct),
                minutes,
                cost,
                cost / 12,
                None if previous is None else previous - cost,
            )
        )
    notes = (
        Note(
            BOOK,
            "Downtime cost = cost per minute x minutes down; at 10,000 a minute, "
            "three nines (~522 min) lose about 5.2 million a year, so aim for four.",
        ),
        Note(
            BOOK,
            "Weigh each extra nine's saving against its extra infrastructure cost; a "
            "niche shop with loyal customers may be fine at 99%.",
        ),
        Note(
            PLUGIN,
            "Loss is linear in minutes at full use of the budget; reputation and "
            "penalties are not included.",
        ),
    )
    return DowntimeCostTable(convention, per_minute, per_minute * 60, tuple(rows), notes)


__all__ = [
    "BOOK_YEAR_DAYS",
    "CONVENTIONS",
    "DEFAULT_CONVENTION",
    "TIGHT_SHARE_PCT",
    "BudgetResult",
    "CompositeResult",
    "Convention",
    "Downtime",
    "DowntimeCostRow",
    "DowntimeCostTable",
    "DowntimeTable",
    "OperatingWindow",
    "Period",
    "PeriodDowntime",
    "allowed_downtime",
    "composite",
    "downtime_budget",
    "downtime_cost",
    "downtime_loss",
    "downtime_table",
    "operating_window",
    "periods",
]
