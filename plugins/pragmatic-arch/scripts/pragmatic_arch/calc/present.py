"""Presenters: turn calculator results into :class:`~pragmatic_arch.calc.sheet.Sheet` views.

One presenter per result type. Each shows the inputs, every intermediate value (the
"working") and the provenance of book numbers versus plugin defaults; the numbers
themselves come only from the pure calculator modules.

Examples:
    >>> from pragmatic_arch.calc.economics import license_break_even
    >>> sheet = license_break_even_sheet(license_break_even(1_000, 100))
    >>> sheet.facts[-1].value
    'ceil(1,000 ÷ 100) = 10'
"""

from __future__ import annotations

from pragmatic_arch.calc.capacity import InstancesResult, RpsResult, RunwayResult, StorageResult
from pragmatic_arch.calc.common import (
    BOOK,
    EN_DASH,
    MINUS,
    PLUGIN,
    TIMES,
    fmt_bytes,
    fmt_duration,
    fmt_money,
    fmt_num,
    fmt_pct,
)
from pragmatic_arch.calc.economics import (
    ComponentShareResult,
    LicenseResult,
    PaybackResult,
    ScaleVsExtractResult,
)
from pragmatic_arch.calc.expr import CompositeStep
from pragmatic_arch.calc.sheet import Fact, Sheet, Table
from pragmatic_arch.calc.sla import (
    CONVENTIONS,
    TIGHT_SHARE_PCT,
    BudgetResult,
    CompositeResult,
    DowntimeCostTable,
    DowntimeTable,
    OperatingWindow,
)

_AVAILABILITY_PLACES = 7


def _avail(pct: float) -> str:
    """Format an availability percentage with enough places to stay exact.

    Args:
        pct: Availability in percent.

    Returns:
        E.g. ``"99.8975025%"``.
    """
    return fmt_pct(pct, _AVAILABILITY_PLACES)


def _convention_fact(name: str) -> Fact:
    """Describe a year convention as a fact.

    Args:
        name: Convention name.

    Returns:
        The fact, tagged with the convention's provenance.
    """
    info = CONVENTIONS[name]
    return Fact("Convention", f"{name} — {info.description}", info.source)


def _window_facts(window: OperatingWindow | None) -> tuple[Fact, ...]:
    """Describe the operating window the SLA applies to, if any.

    Args:
        window: Operating window (``None`` = 24/7).

    Returns:
        One plugin-default fact, or none.
    """
    return () if window is None else (Fact("Operating window", window.describe(), PLUGIN),)


# --- SLA ------------------------------------------------------------------------------


def downtime_sheet(table: DowntimeTable) -> Sheet:
    """Present allowed downtime per availability and period.

    Args:
        table: Result of :func:`~pragmatic_arch.calc.sla.downtime_table`.

    Returns:
        Worksheet.
    """
    first = table.rows[0]
    headers = (
        "Availability",
        *(p.label for p in first.periods[:1]),
        "Year (min)",
        *(p.label for p in first.periods[1:]),
    )
    rows = tuple(
        (
            _avail(row.availability_pct),
            row.periods[0].human,
            fmt_num(row.periods[0].downtime_minutes),
            *(p.human for p in row.periods[1:]),
        )
        for row in table.rows
    )
    facts = (
        _convention_fact(table.convention),
        Fact("Year length", f"{fmt_num(table.year_days, 4)} days"),
        *_window_facts(table.window),
    )
    return Sheet(
        title="Allowed downtime",
        facts=facts,
        tables=(Table("Allowed downtime per period", headers, rows),),
        notes=table.notes,
    )


def _step_rows(step: CompositeStep, depth: int) -> list[tuple[str, str, str]]:
    """Flatten the worked composite tree into indented table rows.

    Args:
        step: Node of the worked tree.
        depth: Indentation level.

    Returns:
        Rows of (step, formula, availability).
    """
    indent = "  " * depth
    if step.kind == "component":
        name = step.label or "component"
        rows = [(f"{indent}{name}", "given", _avail(step.availability_pct))]
    else:
        rows = [(f"{indent}{step.kind}", step.formula, _avail(step.availability_pct))]
    for child in step.children:
        rows += _step_rows(child, depth + 1)
    return rows


def composite_sheet(result: CompositeResult) -> Sheet:
    """Present a composite availability with its working and target gap.

    Args:
        result: Result of :func:`~pragmatic_arch.calc.sla.composite`.

    Returns:
        Worksheet.
    """
    facts = [
        Fact("Expression", result.expression),
        Fact("Composite availability", _avail(result.availability_pct)),
        Fact("Exact (fraction of 1)", result.exact_availability),
        Fact("Weakest component", _avail(result.weakest_component_pct)),
        Fact("Components", str(result.component_count)),
        _convention_fact(result.downtime.convention),
        Fact("Allowed downtime per year", result.downtime.periods[0].human),
        Fact("Allowed downtime per 30-day month", result.downtime.periods[2].human),
    ]
    verdict = ""
    if result.target_pct is not None and result.gap_pct is not None:
        target = _avail(result.target_pct)
        facts.append(Fact("Target", target))
        gap = fmt_num(abs(result.gap_pct), _AVAILABILITY_PLACES)
        if result.meets_target:
            verdict = f"meets the {target} target (+{gap} percentage points)"
        else:
            verdict = f"below the {target} target by {gap} percentage points"
    working = Table(
        "Working", ("Step", "Formula", "Availability"), tuple(_step_rows(result.tree, 0))
    )
    return Sheet(
        title="Composite availability",
        facts=tuple(facts),
        tables=(working,),
        verdict=verdict,
        notes=result.notes,
    )


def budget_sheet(result: BudgetResult) -> Sheet:
    """Present the monthly downtime budget check.

    Args:
        result: Result of :func:`~pragmatic_arch.calc.sla.downtime_budget`.

    Returns:
        Worksheet.
    """
    deploys = (
        f"{fmt_num(result.deploys_per_month)} {TIMES} {fmt_num(result.downtime_per_deploy_min)} min"
    )
    if result.deploys_outside_window and result.window is not None:
        deploys += (
            f" outside the operating window (nightly gap {fmt_num(result.window.gap_minutes)} "
            f"min) = {fmt_num(result.deploy_minutes)} min counted"
        )
    else:
        deploys += f" = {fmt_num(result.deploy_minutes)} min"
    facts = [
        Fact("Availability", _avail(result.availability_pct)),
        _convention_fact(result.convention),
        *_window_facts(result.window),
        Fact(
            "Month length" if result.window is None else "Operating time per month",
            fmt_duration(result.month_seconds) + " (year / 12)",
            PLUGIN,
        ),
        Fact("Allowed downtime per month", f"{fmt_num(result.allowed_minutes)} min"),
        Fact("Deployments", deploys),
    ]
    if result.offline_migrations_per_year:
        facts.append(
            Fact(
                "Offline migrations",
                f"{fmt_num(result.offline_migrations_per_year)}/year {TIMES} "
                f"{fmt_num(result.downtime_per_migration_min)} min ÷ 12 = "
                f"{fmt_num(result.migration_minutes_per_month)} min",
            )
        )
    share = "n/a" if result.used_share_pct is None else fmt_pct(result.used_share_pct)
    fits = (
        "unlimited (deployments use none of the budget)"
        if result.max_deploys_per_month is None
        else str(result.max_deploys_per_month)
    )
    facts += [
        Fact("Planned downtime per month", f"{fmt_num(result.planned_minutes)} min"),
        Fact("Left for incidents", f"{fmt_num(result.remaining_minutes)} min"),
        Fact("Budget used", share),
        Fact("Tight above", fmt_pct(TIGHT_SHARE_PCT), PLUGIN),
        Fact("Deployments that fit", fits),
    ]
    if result.verdict == "exceeds":
        detail = f"planned downtime is {fmt_num(-result.remaining_minutes)} min over the budget"
    else:
        detail = f"planned downtime uses {share} of the monthly budget"
    return Sheet(
        title="Downtime budget (monthly)",
        facts=tuple(facts),
        verdict=f"{result.verdict} — {detail}",
        notes=result.notes,
    )


def downtime_cost_sheet(table: DowntimeCostTable) -> Sheet:
    """Present the yearly downtime cost of candidate availabilities.

    Args:
        table: Result of :func:`~pragmatic_arch.calc.sla.downtime_cost`.

    Returns:
        Worksheet.
    """
    rows = tuple(
        (
            _avail(row.availability_pct),
            fmt_num(row.downtime_minutes_per_year),
            fmt_money(row.cost_per_year),
            fmt_money(row.cost_per_month),
            "—" if row.saving_vs_previous is None else fmt_money(row.saving_vs_previous),
        )
        for row in table.rows
    )
    headers = ("Availability", "Minutes/year", "Cost/year", "Cost/month", "Saving vs previous")
    return Sheet(
        title="Downtime cost",
        facts=(
            Fact("Revenue per minute", fmt_money(table.revenue_per_minute)),
            Fact("Revenue per hour", fmt_money(table.revenue_per_hour)),
            _convention_fact(table.convention),
        ),
        tables=(Table("Cost of the allowed downtime", headers, rows),),
        notes=table.notes,
    )


# --- Capacity -------------------------------------------------------------------------


def _rate(value: float) -> str:
    """Format a request rate.

    Args:
        value: Requests per second.

    Returns:
        E.g. ``"11.57 req/s"``.
    """
    return f"{fmt_num(value)} req/s"


def _rps_volume(result: RpsResult) -> Fact:
    """Describe the request volume an estimate started from.

    Args:
        result: RPS estimate.

    Returns:
        The volume fact.
    """
    if result.users is not None and result.requests_per_user is not None:
        return Fact(
            "Volume",
            f"{fmt_num(result.users)} users {TIMES} {fmt_num(result.requests_per_user)} requests "
            f"per {result.per} = {fmt_num(result.requests)}",
        )
    return Fact("Volume", f"{fmt_num(result.requests)} requests per {result.per}")


def rps_sheet(result: RpsResult) -> Sheet:
    """Present average and peak RPS with the headroom check.

    Args:
        result: Result of :func:`~pragmatic_arch.calc.capacity.estimate_rps`.

    Returns:
        Worksheet.
    """
    if result.active_days is None:
        window = (
            f"{fmt_num(result.active_hours)} h {TIMES} 3,600 = {fmt_num(result.window_seconds)} s"
        )
    else:
        window = (
            f"{fmt_num(result.active_days)} days {TIMES} {fmt_num(result.active_hours)} h "
            f"{TIMES} 3,600 = {fmt_num(result.window_seconds)} s"
        )
    if result.peak_share is None or result.peak_hours is None:
        basis = "average (no peak window given)"
    else:
        basis = (
            f"{fmt_pct(result.peak_share * 100)} of {fmt_num(result.requests_per_day)} daily "
            f"requests in {fmt_num(result.peak_hours)} h"
        )
    facts = [
        _rps_volume(result),
        Fact("Active window", window),
        Fact("Average", _rate(result.average_rps)),
        Fact("Peak basis", basis),
        Fact("Peak factor", f"{TIMES} {fmt_num(result.peak_factor)}"),
        Fact("Peak", _rate(result.peak_rps)),
        Fact("Peak ÷ average", f"{TIMES} {fmt_num(result.peak_to_average)}"),
    ]
    if result.inflight_average is not None and result.inflight_peak is not None:
        facts.append(
            Fact(
                "In flight (average / peak)",
                f"{fmt_num(result.inflight_average)} / {fmt_num(result.inflight_peak)} at "
                f"{fmt_num(result.latency_ms or 0)} ms",
            )
        )
    if result.headroom > 0:
        facts.append(
            Fact(
                f"Load-test target (peak + {fmt_pct(result.headroom * 100)})",
                _rate(result.load_test_rps),
            )
        )
    rows = tuple(
        (
            f"{fmt_num(row.multiple)}{TIMES}",
            _rate(row.average_rps),
            _rate(row.peak_rps),
            "book default" if row.recommended else "book band",
        )
        for row in result.headroom_check
    )
    check = Table(
        f"Headroom check (validate at 3{TIMES}, 2{EN_DASH}5{TIMES} band)",
        ("Multiple", "Average", "Peak", "Source"),
        rows,
    )
    return Sheet(
        title="Requests per second", facts=tuple(facts), tables=(check,), notes=result.notes
    )


def instances_sheet(result: InstancesResult) -> Sheet:
    """Present threads and instances for a request rate.

    Args:
        result: Result of :func:`~pragmatic_arch.calc.capacity.size_instances`.

    Returns:
        Worksheet.
    """
    utilization_source = BOOK if result.target_utilization == 1 else ""
    facts = [
        Fact("Rate", _rate(result.rps)),
        Fact("Latency", f"{fmt_num(result.latency_ms)} ms"),
        Fact(
            "Threads needed",
            f"{fmt_num(result.rps)} {TIMES} {fmt_num(result.latency_ms)} ms ÷ 1,000 = "
            f"{fmt_num(result.threads)}",
            BOOK,
        ),
        Fact("Threads per instance", str(result.threads_per_instance)),
        Fact("Target utilization", fmt_pct(result.target_utilization * 100), utilization_source),
        Fact(
            "Instances",
            f"ceil({fmt_num(result.threads)} ÷ {fmt_num(result.usable_threads_per_instance)}) = "
            f"{result.instances}",
        ),
        Fact("Handler utilization at that count", fmt_pct(result.utilization_at_instances_pct)),
    ]
    if result.p95_threads is not None and result.p95_instances is not None:
        facts += [
            Fact("p95 latency", f"{fmt_num(result.p95_latency_ms or 0)} ms"),
            Fact("Threads at p95", fmt_num(result.p95_threads)),
            Fact("Instances at p95", str(result.p95_instances)),
        ]
    return Sheet(
        title="API instances",
        facts=tuple(facts),
        verdict=f"{result.instances} instance(s) of {result.threads_per_instance} thread(s)",
        notes=result.notes,
    )


def _cost_text(value: float | None) -> str:
    """Format an optional monthly cost.

    Args:
        value: Cost, or ``None`` without a price.

    Returns:
        Display text.
    """
    return "—" if value is None else fmt_money(value)


def storage_sheet(result: StorageResult) -> Sheet:
    """Present a storage estimate (growth or worst-case form).

    Args:
        result: Result of a storage calculator.

    Returns:
        Worksheet.
    """
    facts: list[Fact] = []
    tables: tuple[Table, ...] = ()
    if result.form == "worst-case":
        title = "Storage (worst case)"
        facts.append(
            Fact(
                "Worst case",
                f"{fmt_num(result.users or 0)} users {TIMES} {fmt_num(result.items_per_user or 0)} "
                f"items {TIMES} {fmt_bytes(result.max_item_bytes or 0)}",
                BOOK,
            )
        )
    else:
        title = "Storage growth"
        facts += [
            Fact(
                "Daily volume (year 1)",
                f"{fmt_num(result.records_per_day or 0)} records {TIMES} "
                f"{fmt_bytes(result.bytes_per_record or 0)}",
            ),
            Fact("Active days per year", fmt_num(result.days_per_year or 0)),
            Fact("Yearly growth", fmt_pct((result.yearly_growth or 0) * 100)),
            Fact("Years", str(result.years)),
        ]
        rows = tuple(
            (
                str(y.year),
                fmt_num(y.records),
                fmt_bytes(y.added_bytes),
                fmt_bytes(y.cumulative_bytes),
                fmt_bytes(y.stored_bytes),
                _cost_text(y.monthly_cost),
            )
            for y in result.years_table
        )
        headers = ("Year", "Records", "Added", "Cumulative", "Stored", "Monthly cost")
        tables = (Table("Per year", headers, rows),)
    facts += [
        Fact("Total (logical)", fmt_bytes(result.logical_bytes)),
        Fact("Replicas", str(result.replicas)),
        Fact("Stored", fmt_bytes(result.stored_bytes)),
        Fact("Price per GB-month", _cost_text(result.cost_per_gb_month)),
        Fact("Monthly cost", _cost_text(result.monthly_cost)),
    ]
    return Sheet(title=title, facts=tuple(facts), tables=tables, notes=result.notes)


_RUNWAY_VERDICTS = {
    "ok": "ok — plan the upgrade within {months} months, when load enters the trigger band",
    "plan-now": "plan-now — load is already inside the trigger band; plan the upgrade now",
    "at-breaking-point": "at-breaking-point — load has reached the breaking point",
}


def runway_sheet(result: RunwayResult) -> Sheet:
    """Present the capacity runway and planning trigger.

    Args:
        result: Result of :func:`~pragmatic_arch.calc.capacity.runway`.

    Returns:
        Worksheet.
    """
    if result.monthly_growth_users is not None:
        growth = f"+{fmt_num(result.monthly_growth_users)} users/month (linear)"
        growth_source = ""
    else:
        growth = f"+{fmt_pct((result.monthly_growth_rate or 0) * 100)}/month (compound)"
        growth_source = PLUGIN
    low, high = result.trigger_band_users
    band_low, band_high = result.trigger_band_pct
    facts = (
        Fact("Breaking point", f"{fmt_num(result.breaking_point_users)} users"),
        Fact(
            "Current load",
            f"{fmt_num(result.current_users)} users ({fmt_pct(result.utilization_pct)} of max)",
        ),
        Fact("Growth", growth, growth_source),
        Fact("Headroom", f"{fmt_num(result.headroom_users)} users"),
        Fact("Runway", f"{fmt_num(result.runway_months)} months"),
        Fact(
            "Planning trigger",
            f"{fmt_num(low)}{EN_DASH}{fmt_num(high)} users "
            f"({fmt_num(band_low)}{EN_DASH}{fmt_num(band_high)}%)",
            BOOK,
        ),
        Fact("Months until the trigger", f"{fmt_num(result.months_to_trigger)} months"),
    )
    tables: tuple[Table, ...] = ()
    if result.acceleration:
        rows = tuple(
            (
                f"{fmt_num(r.factor)}{TIMES}",
                f"+{fmt_num(r.monthly_growth_users)} users/month",
                f"{fmt_num(r.runway_months)} months",
            )
            for r in result.acceleration
        )
        tables = (
            Table(
                f"If growth accelerates (book: 5{EN_DASH}10{TIMES})",
                ("Factor", "Growth", "Runway"),
                rows,
            ),
        )
    verdict = _RUNWAY_VERDICTS[result.status].format(months=fmt_num(result.months_to_trigger))
    return Sheet(
        title="Capacity runway", facts=facts, tables=tables, verdict=verdict, notes=result.notes
    )


# --- Economics ------------------------------------------------------------------------

_PAYBACK_VERDICTS = {
    "pays-back-within-a-year": "pays back within a year",
    "long-payback": "pays back only after more than a year; scale and fix bottlenecks first",
    "never-pays-back": "savings never cover the added cost; reject the change",
}


def payback_sheet(result: PaybackResult) -> Sheet:
    """Present the migration P&L.

    Args:
        result: Result of :func:`~pragmatic_arch.calc.economics.payback`.

    Returns:
        Worksheet.
    """
    if result.payback_months is None or result.payback_years is None:
        payback_text = "never"
    else:
        payback_text = (
            f"{fmt_money(result.migration_cost)} ÷ {fmt_money(result.net_monthly_savings)} = "
            f"{fmt_num(result.payback_months)} months (≈ {fmt_num(result.payback_years)} years)"
        )
    break_even = "—" if result.break_even_month is None else str(result.break_even_month)
    facts = (
        Fact("Current monthly cost (C0)", fmt_money(result.current_monthly)),
        Fact("New monthly cost (C1)", fmt_money(result.new_monthly)),
        Fact(f"Monthly savings (S = C0 {MINUS} C1)", fmt_money(result.monthly_savings)),
        Fact("Added distribution cost (A)", fmt_money(result.extra_monthly)),
        Fact(f"Net monthly savings (S {MINUS} A)", fmt_money(result.net_monthly_savings)),
        Fact("Migration cost (M)", fmt_money(result.migration_cost)),
        Fact(f"Payback (M ÷ (S {MINUS} A))", payback_text, BOOK),
        Fact("Break-even month", break_even),
        Fact("Comfort line", "12 months", PLUGIN),
    )
    return Sheet(
        title="Migration payback",
        facts=facts,
        verdict=f"{result.verdict} — {_PAYBACK_VERDICTS[result.verdict]}",
        notes=result.notes,
    )


def license_break_even_sheet(result: LicenseResult) -> Sheet:
    """Present the licences needed to pay for a component.

    Args:
        result: Result of :func:`~pragmatic_arch.calc.economics.license_break_even`.

    Returns:
        Worksheet.
    """
    facts = (
        Fact("Component cost per month", fmt_money(result.component_monthly)),
        Fact("Licence price per month", fmt_money(result.license_price)),
        Fact("Revenue at break-even", fmt_money(result.revenue_at_break_even)),
        Fact(
            "Licences to break even",
            f"ceil({fmt_money(result.component_monthly)} ÷ {fmt_money(result.license_price)}) = "
            f"{result.licenses_to_break_even}",
        ),
    )
    return Sheet(
        title="Licence break-even",
        facts=facts,
        verdict=f"sell {result.licenses_to_break_even} licence(s) to pay for the component",
        notes=result.notes,
    )


def component_share_sheet(result: ComponentShareResult) -> Sheet:
    """Present a component's cost as a share of running costs.

    Args:
        result: Result of :func:`~pragmatic_arch.calc.economics.component_share`.

    Returns:
        Worksheet.
    """
    facts = (
        Fact("Component cost per month", fmt_money(result.component_monthly)),
        Fact("Current running cost per month", fmt_money(result.running_monthly)),
        Fact("Share", fmt_pct(result.share_pct, 4)),
        Fact("Band", result.band, result.source),
    )
    return Sheet(
        title="Component cost share",
        facts=facts,
        verdict=f"{result.band} — {result.guidance}",
        notes=result.notes,
    )


def scale_vs_extract_sheet(result: ScaleVsExtractResult) -> Sheet:
    """Present the scale-the-whole-app versus extract-the-module P&L.

    Args:
        result: Result of :func:`~pragmatic_arch.calc.economics.scale_vs_extract`.

    Returns:
        Worksheet.
    """
    saving = (
        f"{result.instances} {TIMES} ({fmt_money(result.whole_app_monthly)} {MINUS} "
        f"{fmt_money(result.module_monthly)})"
    )
    if result.extra_monthly:
        saving += f" {MINUS} {fmt_money(result.extra_monthly)}"
    break_even = "—" if result.break_even_month is None else str(result.break_even_month)
    facts = (
        Fact("Peak instances for the hot feature", str(result.instances)),
        Fact("Whole-app instance per month", fmt_money(result.whole_app_monthly)),
        Fact("Module-only instance per month", fmt_money(result.module_monthly)),
        Fact("Monthly saving", f"{saving} = {fmt_money(result.monthly_saving)}", BOOK),
        Fact("Annual saving", fmt_money(result.annual_saving)),
        Fact("Extraction cost", fmt_money(result.extraction_cost)),
        Fact("Year-one net", fmt_money(result.year1_net), BOOK),
        Fact("Break-even month", break_even),
    )
    if result.verdict == "extract":
        detail = f"extraction pays back within a year (year-one net {fmt_money(result.year1_net)})"
    else:
        detail = "extraction costs more than a year of savings; keep scaling the whole app"
    return Sheet(
        title="Scale vs extract",
        facts=facts,
        verdict=f"{result.verdict} — {detail}",
        notes=result.notes,
    )
