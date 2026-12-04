"""Cost calculators: migration payback, licence break-even, component share, scale vs extract.

Book sources: Step 7 P3 (migration P&L: payback = migration cost ÷ net monthly savings;
the $30k → $15k, $500k case pays back in ~33 months and is a cautionary result),
Step 3 F7/F8/D10 (a new component's cost as a share of running costs and the licences
needed to pay for it) and Step 4 P10 (scale the whole app vs extract the hot module:
monthly saving = N x (whole-app instance - module instance); do not extract when it costs
more than a year of that saving).

Examples:
    >>> round(payback(30_000, 15_000, 500_000).payback_months, 2)
    33.33
    >>> licenses_to_break_even(1_000, 100)
    10
    >>> scale_vs_extract(200, 50, 5, 10_000).year1_net
    98000.0
"""

from __future__ import annotations

from dataclasses import dataclass

from pragmatic_arch.calc.common import (
    BOOK,
    PLUGIN,
    Note,
    ceil_count,
    non_negative,
    positive,
    whole,
)

ONE_YEAR_MONTHS = 12
"""Book Step 4: extraction that costs more than a year of savings rarely makes sense.

``payback`` reuses it as its comfort line (a plugin default)."""
_EPSILON = 1e-12


# --- Payback --------------------------------------------------------------------------


@dataclass(frozen=True)
class PaybackResult:
    """Migration profit-and-loss (book Step 7 P3).

    Attributes:
        current_monthly: Monthly cost now (C0).
        new_monthly: Monthly cost after the change (C1).
        migration_cost: One-time migration cost including refactoring (M).
        extra_monthly: Added monthly cost of distribution (A).
        monthly_savings: ``C0 - C1`` (S).
        net_monthly_savings: ``S - A``.
        payback_months: ``M ÷ (S - A)`` (``None`` when it never pays back).
        break_even_month: First whole month with the cost recovered.
        payback_years: Payback in years.
        verdict: ``pays-back-within-a-year``, ``long-payback`` or ``never-pays-back``.
        notes: Provenance-tagged explanations.
    """

    current_monthly: float
    new_monthly: float
    migration_cost: float
    extra_monthly: float
    monthly_savings: float
    net_monthly_savings: float
    payback_months: float | None
    break_even_month: int | None
    payback_years: float | None
    verdict: str
    notes: tuple[Note, ...]


def payback(
    current_monthly: float,
    new_monthly: float,
    migration_cost: float,
    *,
    extra_monthly: float = 0.0,
) -> PaybackResult:
    """Compute the payback period of a re-architecture (book Step 7 P3).

    Args:
        current_monthly: Monthly running cost now.
        new_monthly: Monthly running cost after the change.
        migration_cost: One-time cost, including refactoring into cohesive modules.
        extra_monthly: Added monthly operating cost of distribution.

    Returns:
        Savings, payback and verdict.

    Raises:
        CalcInputError: For negative inputs.
    """
    c0 = non_negative("current-monthly", current_monthly)
    c1 = non_negative("new-monthly", new_monthly)
    cost = non_negative("migration-cost", migration_cost)
    extra = non_negative("extra-monthly", extra_monthly)
    savings = c0 - c1
    net = savings - extra
    months = cost / net if net > 0 else None
    if months is None:
        verdict = "never-pays-back"
    elif months <= ONE_YEAR_MONTHS:
        verdict = "pays-back-within-a-year"
    else:
        verdict = "long-payback"
    notes = [
        Note(
            BOOK,
            "Payback = migration cost ÷ (monthly savings - added distribution cost); "
            "reject the change when savings do not exceed the added cost.",
        ),
        Note(
            BOOK,
            "The book's case ($30k → $15k a month, $500k migration) pays back in about "
            "33 months before distribution costs, a cautionary result.",
        ),
        Note(
            BOOK,
            "Scale the current architecture to its limits and fix the bottleneck first; "
            "price the refactoring into cohesive modules into the migration cost.",
        ),
        Note(
            PLUGIN,
            "The 12-month line borrows the book's Step 4 rule (an extraction costing more "
            "than a year of savings rarely makes sense); longer paybacks need a reason "
            "beyond cost.",
        ),
    ]
    if extra == 0:
        notes.append(
            Note(
                PLUGIN,
                "No --extra-monthly given: the book names the added cost "
                "of distribution but does not quantify it; estimate it.",
            )
        )
    return PaybackResult(
        current_monthly=c0,
        new_monthly=c1,
        migration_cost=cost,
        extra_monthly=extra,
        monthly_savings=savings,
        net_monthly_savings=net,
        payback_months=months,
        break_even_month=None if months is None else ceil_count(months),
        payback_years=None if months is None else months / ONE_YEAR_MONTHS,
        verdict=verdict,
        notes=tuple(notes),
    )


# --- Licences -------------------------------------------------------------------------


@dataclass(frozen=True)
class LicenseResult:
    """Licences needed to pay for a component (book Step 3 F8).

    Attributes:
        component_monthly: Monthly cost of the component.
        license_price: Price of one licence per month.
        licenses_to_break_even: ``ceil(cost ÷ price)``.
        revenue_at_break_even: Licences x price.
        notes: Provenance-tagged explanations.
    """

    component_monthly: float
    license_price: float
    licenses_to_break_even: int
    revenue_at_break_even: float
    notes: tuple[Note, ...]


def licenses_to_break_even(component_cost: float, license_price: float) -> int:
    """Licences that must be sold to pay for a component: ``ceil(cost ÷ price)`` (F8).

    Args:
        component_cost: Component cost per period.
        license_price: Price of one licence per period.

    Returns:
        Licence count.

    Raises:
        CalcInputError: For a negative cost or non-positive price.
    """
    cost = non_negative("component-monthly", component_cost)
    return ceil_count(cost / positive("license-price", license_price))


def license_break_even(component_monthly: float, license_price: float) -> LicenseResult:
    """Explain how many licences pay for a component (book Step 3 F8, D10).

    Args:
        component_monthly: Monthly cost of the component.
        license_price: Monthly price of one licence.

    Returns:
        The break-even count and notes.

    Raises:
        CalcInputError: For invalid inputs.
    """
    count = licenses_to_break_even(component_monthly, license_price)
    notes = (
        Note(
            BOOK,
            "Licences to break even = component cost ÷ licence price, rounded up "
            "(1,000 ÷ 100 → 10).",
        ),
        Note(
            BOOK,
            "Beware free first-year cloud credits: many services can cost far more "
            "than revenue once they expire. Start with minimal infrastructure.",
        ),
    )
    return LicenseResult(
        float(component_monthly), float(license_price), count, count * license_price, notes
    )


# --- Component share ------------------------------------------------------------------


@dataclass(frozen=True)
class ShareBand:
    """An interpretation band for a component's share of running costs.

    Attributes:
        name: Band key.
        min_pct: Lowest share (inclusive) that falls in this band; bands are ordered.
        guidance: What to do.
        source: :data:`BOOK` for the book's anchors, :data:`PLUGIN` for interpolation.
    """

    name: str
    min_pct: float
    guidance: str
    source: str


SHARE_BANDS: tuple[ShareBand, ...] = (
    ShareBand(
        "think-for-days",
        100.0,
        "As much as everything you run today: think about it "
        "for days and compare at least two options.",
        BOOK,
    ),
    ShareBand(
        "still-a-lot",
        10.0,
        "Still a lot: compare at least two options with the team before adding it.",
        BOOK,
    ),
    ShareBand(
        "moderate",
        0.1,
        "Between the book's anchors (0.1% and 10%): justify it with a driver and compare options.",
        PLUGIN,
    ),
    ShareBand(
        "just-add-it",
        0.0,
        "Negligible next to current running costs: just add it if it serves a driver.",
        BOOK,
    ),
)
"""Book Step 3 D10 anchors: 100 % → think for days; 10 % → still a lot; 0.1 % → add it."""


@dataclass(frozen=True)
class ComponentShareResult:
    """A new component's monthly cost as a share of current running costs.

    Attributes:
        component_monthly: Monthly cost of the component.
        running_monthly: Current monthly running costs.
        share_pct: ``component ÷ running x 100``.
        band: Interpretation band name.
        guidance: Interpretation.
        source: Provenance of the band.
        notes: Provenance-tagged explanations.
    """

    component_monthly: float
    running_monthly: float
    share_pct: float
    band: str
    guidance: str
    source: str
    notes: tuple[Note, ...]


def cost_share_pct(new_cost: float, current_cost: float) -> float:
    """New cost as a percentage of current running costs (book F7).

    Args:
        new_cost: Monthly cost of the candidate component.
        current_cost: Current monthly running costs.

    Returns:
        Percentage.

    Raises:
        CalcInputError: For a negative cost or non-positive running cost.
    """
    return (
        non_negative("component-monthly", new_cost)
        / positive("running-monthly", current_cost)
        * 100
    )


def _band(share_pct: float) -> ShareBand:
    """Pick the interpretation band for a share.

    The book's 0.1 % anchor belongs to "just add it", so "moderate" starts above it.

    Args:
        share_pct: Share in percent.

    Returns:
        The band.
    """
    days, lot, moderate, negligible = SHARE_BANDS
    if share_pct >= days.min_pct - _EPSILON:
        return days
    if share_pct >= lot.min_pct - _EPSILON:
        return lot
    if share_pct > moderate.min_pct + _EPSILON:
        return moderate
    return negligible


def component_share(component_monthly: float, running_monthly: float) -> ComponentShareResult:
    """Judge a new component by its share of current running costs (book Step 3 D10).

    Args:
        component_monthly: Monthly cost of the component.
        running_monthly: Current monthly running costs.

    Returns:
        Share, band and notes.

    Raises:
        CalcInputError: For invalid inputs.
    """
    share = cost_share_pct(component_monthly, running_monthly)
    band = _band(share)
    notes = (
        Note(
            BOOK,
            "Share = component cost ÷ current running costs x 100; the book's anchors: "
            "100% → think for days, 10% → still a lot, 0.1% → just add it.",
        ),
        Note(PLUGIN, "Shares between 0.1% and 10% are interpolated as 'moderate'."),
        Note(
            BOOK,
            "Also count the cost of choice: learning unfamiliar technology costs "
            "time even when the bill is small.",
        ),
    )
    return ComponentShareResult(
        float(component_monthly),
        float(running_monthly),
        share,
        band.name,
        band.guidance,
        band.source,
        notes,
    )


# --- Scale vs extract -----------------------------------------------------------------


@dataclass(frozen=True)
class ScaleVsExtractResult:
    """Scale the whole app or extract the hot module (book Step 4 P10).

    Attributes:
        instances: Peak instances needed for the hot feature.
        whole_app_monthly: Monthly cost of one whole-app instance.
        module_monthly: Monthly cost of one module-only instance.
        extraction_cost: One-time extraction cost.
        extra_monthly: Added monthly cost of running another unit (plugin addition).
        monthly_saving: ``N x (whole - module) - extra``.
        annual_saving: ``12 x monthly_saving``.
        year1_net: ``annual_saving - extraction_cost``.
        break_even_month: Month the extraction pays back (``None`` if never).
        verdict: ``extract`` or ``keep-scaling``.
        notes: Provenance-tagged explanations.
    """

    instances: int
    whole_app_monthly: float
    module_monthly: float
    extraction_cost: float
    extra_monthly: float
    monthly_saving: float
    annual_saving: float
    year1_net: float
    break_even_month: int | None
    verdict: str
    notes: tuple[Note, ...]


def scale_vs_extract(
    instances: int,
    whole_app_monthly: float,
    module_monthly: float,
    extraction_cost: float,
    *,
    extra_monthly: float = 0.0,
) -> ScaleVsExtractResult:
    """Compare scaling the whole app with extracting the hot module (book Step 4 P10).

    Args:
        instances: Peak instances needed for the hot feature.
        whole_app_monthly: Monthly cost of one whole-app instance.
        module_monthly: Monthly cost of one module-only instance.
        extraction_cost: One-time extraction cost.
        extra_monthly: Added monthly cost of operating another unit.

    Returns:
        Savings, year-one net and verdict.

    Raises:
        CalcInputError: For invalid inputs.
    """
    count = whole("instances", instances)
    whole_cost = non_negative("whole-app-monthly", whole_app_monthly)
    module_cost = non_negative("module-monthly", module_monthly)
    cost = non_negative("extraction-cost", extraction_cost)
    extra = non_negative("extra-monthly", extra_monthly)
    monthly = count * (whole_cost - module_cost) - extra
    annual = ONE_YEAR_MONTHS * monthly
    year1 = annual - cost
    notes = [
        Note(
            BOOK,
            "Monthly saving = peak instances x (whole-app instance - module "
            "instance); year-one net = 12 x saving - extraction cost.",
        ),
        Note(
            BOOK,
            "If extraction costs more than a year of savings it rarely makes sense; "
            "the bigger the app, the less whole-app scaling makes sense.",
        ),
        Note(BOOK, "Large apps take dozens of seconds to start: pre-scale before known peaks."),
    ]
    if extra > 0:
        notes.append(
            Note(
                PLUGIN,
                "--extra-monthly (running another unit) is a plugin "
                "addition to the book's formula.",
            )
        )
    return ScaleVsExtractResult(
        instances=count,
        whole_app_monthly=whole_cost,
        module_monthly=module_cost,
        extraction_cost=cost,
        extra_monthly=extra,
        monthly_saving=monthly,
        annual_saving=annual,
        year1_net=year1,
        break_even_month=ceil_count(cost / monthly) if monthly > 0 else None,
        verdict="extract" if year1 > 0 else "keep-scaling",
        notes=tuple(notes),
    )
