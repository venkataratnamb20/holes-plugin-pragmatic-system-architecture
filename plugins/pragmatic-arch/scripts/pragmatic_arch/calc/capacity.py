"""Capacity calculators: requests per second, instances, storage and capacity runway.

Book sources: Step 3 (F5 RPS, D8 headroom 3x with a 2-5x band, F6 worst-case storage),
Step 7 (monthly-volume RPS, threads = RPS x latency, instances per thread count) and
Step 6 (capacity runway with a planning trigger at roughly 77-83 % of the breaking point).

Examples:
    >>> round(estimate_rps("day", users=10_000, requests_per_user=100).average_rps, 3)
    11.574
    >>> size_instances(730, 100, threads_per_instance=4).instances
    19
    >>> runway(30_000, 10_000, monthly_growth_users=1_000).runway_months
    20.0
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from pragmatic_arch.calc.common import (
    BOOK,
    PLUGIN,
    CalcInputError,
    Note,
    at_least,
    ceil_count,
    non_negative,
    positive,
    whole,
    within,
)

HOUR_SECONDS = 3_600
HEADROOM_MULTIPLES: tuple[float, ...] = (2.0, 3.0, 5.0)
"""Book Step 3 D8: validate at 3x the estimate, within a 2-5x band."""
RECOMMENDED_HEADROOM = 3.0
DEFAULT_ACTIVE_DAYS = 30.0
"""Active days per month when not given (plugin default; the book's case uses 20)."""
TRIGGER_BAND_PCT: tuple[float, float] = (77.0, 83.0)
"""Book Step 6 example: plan at 23,000-25,000 of a 30,000 breaking point."""
ACCELERATION_FACTORS: tuple[float, ...] = (5.0, 10.0)
"""Book Step 6: also plan early if growth accelerates 5-10x."""
MAX_STORAGE_YEARS = 100
GB = 1e9


# --- RPS ------------------------------------------------------------------------------


@dataclass(frozen=True)
class HeadroomRow:
    """Load to validate at one headroom multiple.

    Attributes:
        multiple: Multiple of the estimate.
        average_rps: Average RPS x multiple.
        peak_rps: Peak RPS x multiple.
        recommended: ``True`` for the book's default 3x.
    """

    multiple: float
    average_rps: float
    peak_rps: float
    recommended: bool


@dataclass(frozen=True)
class RpsResult:
    """Average and peak request rates with the book's headroom check.

    Attributes:
        per: ``day`` or ``month`` (period of ``requests``).
        requests: Requests per period.
        users: Users, when the estimate came from users x requests per user.
        requests_per_user: Requests per user per period, when given.
        active_days: Active days per month (monthly form only).
        active_hours: Active hours per day.
        window_seconds: Averaging window for the period.
        requests_per_day: Requests per active day.
        average_rps: ``requests / window_seconds``.
        peak_share: Share of a day's requests in the peak window, when given.
        peak_hours: Peak window length in hours, when given.
        peak_window_seconds: Peak window in seconds, when given.
        peak_factor: Multiplier for spikes on top of the peak basis.
        peak_rps: Peak rate (peak window or average) x peak factor.
        peak_to_average: ``peak_rps / average_rps``.
        headroom_check: Loads at 2x, 3x and 5x.
        headroom: Extra load-test headroom fraction (e.g. 0.25).
        load_test_rps: ``peak_rps x (1 + headroom)``.
        latency_ms: Request duration, when given.
        inflight_average: Requests in flight at the average rate (Little's law).
        inflight_peak: Requests in flight at the peak rate.
        notes: Provenance-tagged explanations.
    """

    per: str
    requests: float
    users: float | None
    requests_per_user: float | None
    active_days: float | None
    active_hours: float
    window_seconds: float
    requests_per_day: float
    average_rps: float
    peak_share: float | None
    peak_hours: float | None
    peak_window_seconds: float | None
    peak_factor: float
    peak_rps: float
    peak_to_average: float
    headroom_check: tuple[HeadroomRow, ...]
    headroom: float
    load_test_rps: float
    latency_ms: float | None
    inflight_average: float | None
    inflight_peak: float | None
    notes: tuple[Note, ...]


def average_rps(requests: float, window_seconds: float) -> float:
    """Average requests per second over a window (book F5).

    Args:
        requests: Requests in the window.
        window_seconds: Window length.

    Returns:
        Requests per second.

    Raises:
        CalcInputError: For a negative request count or non-positive window.
    """
    return non_negative("requests", requests) / positive("window-seconds", window_seconds)


def inflight(rps: float, duration_s: float) -> float:
    """Requests in flight: rate x duration (Little's law; book pile-up example).

    Args:
        rps: Requests per second.
        duration_s: Request duration in seconds.

    Returns:
        Concurrent requests.
    """
    return rps * duration_s


def _total_requests(
    requests: float | None, users: float | None, requests_per_user: float | None
) -> float:
    """Resolve the request volume from either form.

    Args:
        requests: Total requests per period.
        users: Users (DAU for daily volumes).
        requests_per_user: Requests per user per period.

    Returns:
        Requests per period.

    Raises:
        CalcInputError: For a missing, conflicting or invalid form.
    """
    if requests is not None:
        if users is not None:
            raise CalcInputError("give requests or users with requests-per-user, not both")
        if requests_per_user is not None:
            raise CalcInputError("requests-per-user only applies with users")
        return positive("requests", requests)
    if users is None:
        raise CalcInputError("give either requests or users with requests-per-user")
    if requests_per_user is None:
        raise CalcInputError("users needs requests-per-user")
    return positive("users", users) * positive("requests-per-user", requests_per_user)


def _active_days(per: str, active_days: float | None) -> float | None:
    """Validate active days for the period.

    Args:
        per: ``day`` or ``month``.
        active_days: Given active days, if any.

    Returns:
        Active days for monthly volumes, ``None`` for daily ones.

    Raises:
        CalcInputError: When active days are given for daily volumes or out of range.
    """
    if per == "day":
        if active_days is not None:
            raise CalcInputError("active-days only applies to monthly volumes")
        return None
    days = DEFAULT_ACTIVE_DAYS if active_days is None else active_days
    positive("active-days", days)
    return within("active-days", days, 0.0, 31.0)


def _peak_window(
    peak_share: float | None, peak_hours: float | None, active_hours: float
) -> tuple[float, float] | None:
    """Validate the optional peak window.

    Args:
        peak_share: Share of a day's requests in the window.
        peak_hours: Window length in hours.
        active_hours: Active hours per day.

    Returns:
        ``(window_seconds, share)``, or ``None`` without a window.

    Raises:
        CalcInputError: When only one is given or values are out of range.
    """
    if (peak_share is None) != (peak_hours is None):
        raise CalcInputError("peak-share and peak-hours go together")
    if peak_share is None or peak_hours is None:
        return None
    positive("peak-share", peak_share)
    within("peak-share", peak_share, 0.0, 1.0)
    positive("peak-hours", peak_hours)
    if peak_hours > active_hours:
        raise CalcInputError(
            f"peak-hours must be at most active-hours ({active_hours:g}) (got {peak_hours:g})"
        )
    return peak_hours * HOUR_SECONDS, peak_share


def _rps_notes(
    per: str, defaulted_days: bool, window: float | None, peak: float, average: float
) -> list[Note]:
    """Explain an RPS estimate.

    Args:
        per: ``day`` or ``month``.
        defaulted_days: Whether active days fell back to the plugin default.
        window: Peak window seconds, if any.
        peak: Peak RPS.
        average: Average RPS.

    Returns:
        Notes in display order.
    """
    notes = [
        Note(
            BOOK,
            "Average RPS = requests ÷ active seconds (86,400 for 24/7 apps, business "
            "hours x 3,600 otherwise).",
        ),
        Note(
            BOOK,
            "Validate the infrastructure at 3x the estimate (2-5x band) and add "
            "fan-out: internal calls per user request.",
        ),
    ]
    if per == "month":
        notes.append(
            Note(
                BOOK,
                "Monthly volumes: requests ÷ (active days x active hours x "
                "3,600); the book's Step 7 uses 20 working days x 12 h.",
            )
        )
    if defaulted_days:
        notes.append(Note(PLUGIN, f"Active days default to {DEFAULT_ACTIVE_DAYS:g} a month."))
    if window is not None:
        notes.append(
            Note(
                BOOK,
                "Peak = requests landing in the peak window ÷ its seconds; "
                "Step 7 warns that 80% may arrive within one hour.",
            )
        )
    else:
        notes.append(
            Note(
                PLUGIN,
                "Without --peak-share/--peak-hours the peak basis is the "
                "average; --peak-factor scales it for spikes.",
            )
        )
    if peak < average:
        notes.append(
            Note(
                PLUGIN,
                "The peak window gives a rate below the average; check peak-share and peak-hours.",
            )
        )
    notes.append(
        Note(
            BOOK,
            "After go-live, recalculate from measured traffic instead of planning far-future load.",
        )
    )
    return notes


def estimate_rps(  # noqa: PLR0913 - one keyword per CLI flag keeps the API explicit
    per: str,
    *,
    requests: float | None = None,
    users: float | None = None,
    requests_per_user: float | None = None,
    active_days: float | None = None,
    active_hours: float = 24.0,
    peak_share: float | None = None,
    peak_hours: float | None = None,
    peak_factor: float = 1.0,
    headroom: float = 0.0,
    latency_ms: float | None = None,
) -> RpsResult:
    """Estimate average and peak RPS from daily or monthly volumes (book F5, Step 7).

    Args:
        per: ``day`` or ``month`` — the period of ``requests`` / ``requests_per_user``.
        requests: Total requests per period.
        users: Users (DAU for daily volumes), with ``requests_per_user``.
        requests_per_user: Requests per user per period.
        active_days: Active days per month (monthly form; default 30).
        active_hours: Active hours per day (24 for global 24/7 apps).
        peak_share: Share of a day's requests arriving in the peak window.
        peak_hours: Peak window length in hours.
        peak_factor: Spike multiplier (>= 1) applied to the peak basis.
        headroom: Extra load-test headroom as a fraction (Step 6: 0.2-0.3).
        latency_ms: Request duration for the in-flight estimate.

    Returns:
        The estimate with average, peak, headroom check and notes.

    Raises:
        CalcInputError: For missing, conflicting or out-of-range inputs.
    """
    if per not in {"day", "month"}:
        raise CalcInputError(f"per must be 'day' or 'month' (got {per!r})")
    total = _total_requests(requests, users, requests_per_user)
    positive("active-hours", active_hours)
    within("active-hours", active_hours, 0.0, 24.0)
    days = _active_days(per, active_days)
    peak_window = _peak_window(peak_share, peak_hours, active_hours)
    at_least("peak-factor", peak_factor, 1.0)
    non_negative("headroom", headroom)
    if latency_ms is not None:
        positive("latency-ms", latency_ms)
    day_count = 1.0 if days is None else days
    window = day_count * active_hours * HOUR_SECONDS
    per_day = total / day_count
    average = total / window
    peak_seconds = None if peak_window is None else peak_window[0]
    basis = average if peak_window is None else per_day * peak_window[1] / peak_window[0]
    peak = basis * peak_factor
    rows = tuple(
        HeadroomRow(m, average * m, peak * m, m == RECOMMENDED_HEADROOM) for m in HEADROOM_MULTIPLES
    )
    seconds = None if latency_ms is None else latency_ms / 1000
    notes = _rps_notes(per, per == "month" and active_days is None, peak_seconds, peak, average)
    if headroom > 0:
        notes.append(Note(BOOK, "Load tests add 20-30% headroom over the expected load (Step 6)."))
    if seconds is not None:
        notes.append(
            Note(
                BOOK,
                "Requests in flight ≈ RPS x duration: slow requests pile up "
                "(12 RPS x 10 s → 120 in flight).",
            )
        )
    return RpsResult(
        per=per,
        requests=total,
        users=None if users is None else float(users),
        requests_per_user=None if requests_per_user is None else float(requests_per_user),
        active_days=days,
        active_hours=float(active_hours),
        window_seconds=window,
        requests_per_day=per_day,
        average_rps=average,
        peak_share=peak_share,
        peak_hours=peak_hours,
        peak_window_seconds=peak_seconds,
        peak_factor=float(peak_factor),
        peak_rps=peak,
        peak_to_average=peak / average,
        headroom_check=rows,
        headroom=float(headroom),
        load_test_rps=peak * (1 + headroom),
        latency_ms=latency_ms,
        inflight_average=None if seconds is None else inflight(average, seconds),
        inflight_peak=None if seconds is None else inflight(peak, seconds),
        notes=tuple(notes),
    )


# --- Instances ------------------------------------------------------------------------


@dataclass(frozen=True)
class InstancesResult:
    """Threads and instances needed for a request rate (book Step 7 D3).

    Attributes:
        rps: Requests per second.
        latency_ms: Request latency used for sizing.
        threads: Concurrent handlers needed (RPS x latency ÷ 1,000).
        threads_per_instance: Handlers per instance.
        target_utilization: Planned share of each instance's handlers in use.
        usable_threads_per_instance: ``threads_per_instance x target_utilization``.
        instances: Instances needed (rounded up).
        utilization_at_instances_pct: Actual handler utilization at that instance count.
        p95_latency_ms: p95 latency, when given.
        p95_threads: Threads needed at p95 latency.
        p95_instances: Instances needed at p95 latency.
        notes: Provenance-tagged explanations.
    """

    rps: float
    latency_ms: float
    threads: float
    threads_per_instance: int
    target_utilization: float
    usable_threads_per_instance: float
    instances: int
    utilization_at_instances_pct: float
    p95_latency_ms: float | None
    p95_threads: float | None
    p95_instances: int | None
    notes: tuple[Note, ...]


def threads_needed(rps: float, latency_ms: float) -> float:
    """Concurrent handlers needed: RPS x latency ÷ 1,000 ms (book Step 7; Little's law).

    Args:
        rps: Requests per second.
        latency_ms: Request latency in milliseconds.

    Returns:
        Threads (fractional).

    Raises:
        CalcInputError: For non-positive inputs.
    """
    return positive("rps", rps) * positive("latency-ms", latency_ms) / 1000


def instances_needed(
    threads: float, threads_per_instance: int = 1, target_utilization: float = 1.0
) -> int:
    """Instances needed for a thread count, rounded up (at least one).

    Args:
        threads: Concurrent handlers needed.
        threads_per_instance: Handlers per instance.
        target_utilization: Planned utilization in ``(0, 1]``.

    Returns:
        Instance count.

    Raises:
        CalcInputError: For invalid inputs.
    """
    non_negative("threads", threads)
    per_instance = whole("threads-per-instance", threads_per_instance)
    positive("target-utilization", target_utilization)
    within("target-utilization", target_utilization, 0.0, 1.0)
    return max(1, ceil_count(threads / (per_instance * target_utilization)))


def size_instances(
    rps: float,
    latency_ms: float,
    *,
    threads_per_instance: int = 1,
    target_utilization: float = 1.0,
    p95_latency_ms: float | None = None,
) -> InstancesResult:
    """Size API instances from RPS and latency (book Step 7 D3).

    Args:
        rps: Requests per second (use the peak).
        latency_ms: Request latency in milliseconds.
        threads_per_instance: Handlers per instance (book example: 4).
        target_utilization: Planned utilization; the book sizes at 1.0.
        p95_latency_ms: Optional p95 latency for a second sizing.

    Returns:
        Threads, instances and notes.

    Raises:
        CalcInputError: For invalid inputs.
    """
    threads = threads_needed(rps, latency_ms)
    count = instances_needed(threads, threads_per_instance, target_utilization)
    per_instance = int(threads_per_instance)
    p95_threads = (
        None
        if p95_latency_ms is None
        else threads_needed(rps, positive("p95-latency-ms", p95_latency_ms))
    )
    p95_count = (
        None
        if p95_threads is None
        else instances_needed(p95_threads, per_instance, target_utilization)
    )
    notes = [
        Note(
            BOOK,
            "Threads = RPS x latency ÷ 1,000 ms; instances = threads ÷ threads per "
            "instance, rounded up (730 RPS x 100 ms ÷ 4 → 19).",
        ),
        Note(
            BOOK,
            "Mostly I/O-bound work: async/await needs fewer threads; CPU-bound: more "
            "threads or instances.",
        ),
        Note(
            BOOK, "Never assume the API is the bottleneck: measure each component's latency first."
        ),
    ]
    if p95_latency_ms is None:
        notes.append(
            Note(
                BOOK,
                "Size from latency percentiles (p95/p99), not the mean: an "
                "average of 10 ms and 100 ms requests describes neither.",
            )
        )
    if target_utilization < 1:
        notes.append(
            Note(
                PLUGIN,
                "Target utilization below 1.0 keeps spare handlers per "
                "instance; the book sizes at full utilization.",
            )
        )
    return InstancesResult(
        rps=float(rps),
        latency_ms=float(latency_ms),
        threads=threads,
        threads_per_instance=per_instance,
        target_utilization=float(target_utilization),
        usable_threads_per_instance=per_instance * target_utilization,
        instances=count,
        utilization_at_instances_pct=threads / (count * per_instance) * 100,
        p95_latency_ms=p95_latency_ms,
        p95_threads=p95_threads,
        p95_instances=p95_count,
        notes=tuple(notes),
    )


# --- Storage --------------------------------------------------------------------------


@dataclass(frozen=True)
class StorageYear:
    """Storage at the end of one year of growth.

    Attributes:
        year: 1-based year.
        records: Records written that year.
        added_bytes: Bytes written that year.
        cumulative_bytes: Logical bytes stored so far.
        stored_bytes: Cumulative bytes x replicas.
        monthly_cost: Monthly cost at year end (``None`` without a price).
    """

    year: int
    records: float
    added_bytes: float
    cumulative_bytes: float
    stored_bytes: float
    monthly_cost: float | None


@dataclass(frozen=True)
class StorageResult:
    """Storage estimate (growth or worst-case form).

    Attributes:
        form: ``growth`` or ``worst-case``.
        logical_bytes: Bytes before replication.
        stored_bytes: Bytes x replicas.
        logical_gb: Logical size in GB (decimal).
        stored_gb: Stored size in GB.
        replicas: Copies kept.
        cost_per_gb_month: Price, when given.
        monthly_cost: Stored GB x price (``None`` without a price).
        records_per_day: Growth form input.
        bytes_per_record: Growth form input.
        years: Growth form horizon.
        days_per_year: Growth form active days per year.
        yearly_growth: Growth form yearly growth fraction.
        users: Worst-case form input.
        items_per_user: Worst-case form input.
        max_item_bytes: Worst-case form input.
        years_table: Per-year rows (growth form only).
        notes: Provenance-tagged explanations.
    """

    form: str
    logical_bytes: float
    stored_bytes: float
    logical_gb: float
    stored_gb: float
    replicas: int
    cost_per_gb_month: float | None
    monthly_cost: float | None
    records_per_day: float | None
    bytes_per_record: float | None
    years: int | None
    days_per_year: float | None
    yearly_growth: float | None
    users: float | None
    items_per_user: float | None
    max_item_bytes: float | None
    years_table: tuple[StorageYear, ...]
    notes: tuple[Note, ...]


def storage_gb(users: float, items_per_user: float, size_mb: float) -> float:
    """Worst-case storage in GB: users x items x size (MB) ÷ 1,000 (book F6).

    Args:
        users: Users.
        items_per_user: Items each user stores.
        size_mb: Maximum item size in MB.

    Returns:
        Gigabytes (decimal).
    """
    return users * items_per_user * size_mb / 1000


def storage_cost(gb: float, price_per_gb_month: float) -> float:
    """Monthly storage cost: GB x price per GB-month (book F6).

    Args:
        gb: Gigabytes stored.
        price_per_gb_month: Price per GB per month.

    Returns:
        Monthly cost.
    """
    return gb * price_per_gb_month


def _replicas_and_price(replicas: int, cost_per_gb_month: float | None) -> int:
    """Validate replication and price inputs.

    Args:
        replicas: Copies kept.
        cost_per_gb_month: Price, if any.

    Returns:
        Replicas as an int.

    Raises:
        CalcInputError: For invalid values.
    """
    if cost_per_gb_month is not None:
        non_negative("cost-per-gb-month", cost_per_gb_month)
    return whole("replicas", replicas)


def _cost(stored_bytes: float, price: float | None) -> float | None:
    """Monthly cost of stored bytes.

    Args:
        stored_bytes: Bytes stored (after replication).
        price: Price per GB-month, if any.

    Returns:
        Cost, or ``None`` without a price.
    """
    return None if price is None else storage_cost(stored_bytes / GB, price)


_STORAGE_NOTES = (
    Note(
        BOOK,
        "Cost = GB x price per GB-month, in decimal units (1 GB = 1,000 MB); revisit as "
        "users grow.",
    ),
    Note(PLUGIN, "Replicas multiply stored bytes; backups and snapshots are not included."),
)


def storage_growth(  # noqa: PLR0913 - mirrors the CLI flags one-to-one
    records_per_day: float,
    bytes_per_record: float,
    years: int,
    *,
    days_per_year: float = 365.0,
    yearly_growth: float = 0.0,
    replicas: int = 1,
    cost_per_gb_month: float | None = None,
) -> StorageResult:
    """Project storage from a daily write volume growing yearly.

    Args:
        records_per_day: Records written per active day in year 1.
        bytes_per_record: Size of one record in bytes.
        years: Horizon in whole years (1-100).
        days_per_year: Active days per year.
        yearly_growth: Yearly growth of the daily volume (0.1 = +10 %).
        replicas: Copies kept.
        cost_per_gb_month: Price per GB-month for the cost column.

    Returns:
        Per-year table and totals.

    Raises:
        CalcInputError: For invalid inputs.
    """
    positive("records-per-day", records_per_day)
    positive("bytes-per-record", bytes_per_record)
    horizon = whole("years", years)
    within("years", horizon, 1, MAX_STORAGE_YEARS)
    positive("days-per-year", days_per_year)
    within("days-per-year", days_per_year, 0.0, 366.0)
    non_negative("yearly-growth", yearly_growth)
    copies = _replicas_and_price(replicas, cost_per_gb_month)
    rows: list[StorageYear] = []
    cumulative = 0.0
    for year in range(1, horizon + 1):
        records = records_per_day * (1 + yearly_growth) ** (year - 1) * days_per_year
        added = records * bytes_per_record
        cumulative += added
        stored = cumulative * copies
        rows.append(
            StorageYear(year, records, added, cumulative, stored, _cost(stored, cost_per_gb_month))
        )
    notes = (
        Note(
            PLUGIN,
            "Yearly growth compounds on the daily volume; storage accumulates with "
            "no deletion or retention policy.",
        ),
        *_STORAGE_NOTES,
    )
    return StorageResult(
        form="growth",
        logical_bytes=cumulative,
        stored_bytes=cumulative * copies,
        logical_gb=cumulative / GB,
        stored_gb=cumulative * copies / GB,
        replicas=copies,
        cost_per_gb_month=cost_per_gb_month,
        monthly_cost=_cost(cumulative * copies, cost_per_gb_month),
        records_per_day=float(records_per_day),
        bytes_per_record=float(bytes_per_record),
        years=horizon,
        days_per_year=float(days_per_year),
        yearly_growth=float(yearly_growth),
        users=None,
        items_per_user=None,
        max_item_bytes=None,
        years_table=tuple(rows),
        notes=notes,
    )


def storage_worst_case(
    users: float,
    items_per_user: float,
    max_item_bytes: float,
    *,
    replicas: int = 1,
    cost_per_gb_month: float | None = None,
) -> StorageResult:
    """Worst-case storage: every user stores the maximum items at maximum size (book F6).

    Args:
        users: Users.
        items_per_user: Items each user may store.
        max_item_bytes: Maximum item size in bytes.
        replicas: Copies kept.
        cost_per_gb_month: Price per GB-month.

    Returns:
        Totals and notes.

    Raises:
        CalcInputError: For invalid inputs.
    """
    positive("users", users)
    non_negative("items-per-user", items_per_user)
    positive("max-item-bytes", max_item_bytes)
    copies = _replicas_and_price(replicas, cost_per_gb_month)
    logical = users * items_per_user * max_item_bytes
    notes = (
        Note(
            BOOK,
            "Plan for the worst case: every user stores the maximum number of items "
            "at the maximum size, not an average.",
        ),
        Note(BOOK, "GB = users x items per user x max size (MB) ÷ 1,000."),
        *_STORAGE_NOTES,
    )
    return StorageResult(
        form="worst-case",
        logical_bytes=logical,
        stored_bytes=logical * copies,
        logical_gb=logical / GB,
        stored_gb=logical * copies / GB,
        replicas=copies,
        cost_per_gb_month=cost_per_gb_month,
        monthly_cost=_cost(logical * copies, cost_per_gb_month),
        records_per_day=None,
        bytes_per_record=None,
        years=None,
        days_per_year=None,
        yearly_growth=None,
        users=float(users),
        items_per_user=float(items_per_user),
        max_item_bytes=float(max_item_bytes),
        years_table=(),
        notes=notes,
    )


# --- Runway ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AccelerationRow:
    """Runway if growth accelerates by a factor (book Step 6).

    Attributes:
        factor: Growth multiplier.
        monthly_growth_users: Accelerated growth per month.
        runway_months: Runway at that growth.
    """

    factor: float
    monthly_growth_users: float
    runway_months: float


@dataclass(frozen=True)
class RunwayResult:
    """Capacity runway until the breaking point (book Step 6).

    Attributes:
        breaking_point_users: Load at which the system breaks (from a stress test).
        current_users: Current load.
        growth_model: ``linear`` (book) or ``compound`` (plugin addition).
        monthly_growth_users: Linear growth per month.
        monthly_growth_rate: Compound growth per month.
        utilization_pct: Current load as a share of the breaking point.
        headroom_users: Load left before the breaking point (never negative).
        runway_months: Months until the breaking point (never negative).
        trigger_band_pct: Planning trigger band in percent of the breaking point.
        trigger_band_users: The band in users.
        months_to_trigger: Months until the band starts (0 when already inside).
        status: ``ok``, ``plan-now`` or ``at-breaking-point``.
        acceleration: Runway if linear growth accelerates 5x or 10x.
        notes: Provenance-tagged explanations.
    """

    breaking_point_users: float
    current_users: float
    growth_model: str
    monthly_growth_users: float | None
    monthly_growth_rate: float | None
    utilization_pct: float
    headroom_users: float
    runway_months: float
    trigger_band_pct: tuple[float, float]
    trigger_band_users: tuple[float, float]
    months_to_trigger: float
    status: str
    acceleration: tuple[AccelerationRow, ...]
    notes: tuple[Note, ...]


def _months_compound(target: float, current: float, rate: float) -> float:
    """Months for compound growth to lift ``current`` to ``target``.

    Args:
        target: Target load.
        current: Current load (> 0).
        rate: Monthly growth rate (> 0).

    Returns:
        Months (0 when already there).
    """
    return 0.0 if current >= target else math.log(target / current) / math.log1p(rate)


def runway(
    breaking_point_users: float,
    current_users: float,
    *,
    monthly_growth_users: float | None = None,
    monthly_growth_rate: float | None = None,
) -> RunwayResult:
    """Months until load reaches the breaking point, with the planning trigger band.

    Args:
        breaking_point_users: Maximum load found by stress testing.
        current_users: Current load.
        monthly_growth_users: Linear growth per month (the book's model).
        monthly_growth_rate: Compound growth per month (plugin addition), e.g. 0.05.

    Returns:
        Runway, trigger band and acceleration scenarios.

    Raises:
        CalcInputError: For missing, conflicting or invalid inputs.
    """
    maximum = positive("breaking-point-users", breaking_point_users)
    current = non_negative("current-users", current_users)
    headroom = max(0.0, maximum - current)
    low, high = (maximum * pct / 100 for pct in TRIGGER_BAND_PCT)
    notes = [
        Note(
            BOOK,
            "Runway = (breaking point - current load) ÷ monthly growth: 30,000 max, "
            "10,000 now, +1,000 a month → 20 months.",
        ),
        Note(
            BOOK,
            "Start planning the upgrade at 23,000-25,000 of 30,000 (about 77-83% of "
            "the breaking point), or sooner if growth accelerates 5-10x.",
        ),
        Note(
            BOOK,
            "Find the breaking point with a stepped stress test and repeat it before "
            "peak events and after heavily used features ship.",
        ),
    ]
    acceleration: tuple[AccelerationRow, ...] = ()
    if monthly_growth_users is not None and monthly_growth_rate is None:
        growth = positive("monthly-growth-users", monthly_growth_users)
        months = headroom / growth
        to_trigger = max(0.0, low - current) / growth
        acceleration = tuple(
            AccelerationRow(f, growth * f, headroom / (growth * f)) for f in ACCELERATION_FACTORS
        )
        model = "linear"
    elif monthly_growth_rate is not None and monthly_growth_users is None:
        rate = positive("monthly-growth-rate", monthly_growth_rate)
        if current <= 0:
            raise CalcInputError("current-users must be greater than 0 for compound growth")
        months = _months_compound(maximum, current, rate)
        to_trigger = _months_compound(low, current, rate)
        model = "compound"
        notes.append(
            Note(
                PLUGIN,
                "Growth compounding by a share per month is a plugin "
                "addition; the book's runway uses linear growth.",
            )
        )
    else:
        raise CalcInputError(
            "give exactly one of monthly-growth-users (linear) or monthly-growth-rate (compound)"
        )
    utilization = current / maximum * 100
    if current >= maximum:
        status = "at-breaking-point"
    elif utilization >= TRIGGER_BAND_PCT[0]:
        status = "plan-now"
    else:
        status = "ok"
    return RunwayResult(
        breaking_point_users=maximum,
        current_users=current,
        growth_model=model,
        monthly_growth_users=None if monthly_growth_users is None else float(monthly_growth_users),
        monthly_growth_rate=None if monthly_growth_rate is None else float(monthly_growth_rate),
        utilization_pct=utilization,
        headroom_users=headroom,
        runway_months=months,
        trigger_band_pct=TRIGGER_BAND_PCT,
        trigger_band_users=(low, high),
        months_to_trigger=to_trigger,
        status=status,
        acceleration=acceleration,
        notes=tuple(notes),
    )
