"""Unit tests for pragmatic_arch.calc.economics (book Steps 3, 4 and 7 vectors)."""

from __future__ import annotations

import pytest

from pragmatic_arch.calc.common import BOOK, PLUGIN, CalcInputError
from pragmatic_arch.calc.economics import (
    ONE_YEAR_MONTHS,
    SHARE_BANDS,
    component_share,
    cost_share_pct,
    license_break_even,
    licenses_to_break_even,
    payback,
    scale_vs_extract,
)

# --- Payback (Step 7 migration P&L) ---------------------------------------------------


def test_payback_book_regression_case() -> None:
    # Book Step 7: $30k -> $15k a month, $500k migration -> ~33 months (~3 years).
    result = payback(30_000, 15_000, 500_000)
    assert result.monthly_savings == 15_000
    assert result.net_monthly_savings == 15_000
    assert result.payback_months == pytest.approx(33.33, abs=1e-2)
    assert result.break_even_month == 34
    assert result.payback_years == pytest.approx(2.78, abs=1e-2)
    assert result.verdict == "long-payback"
    assert any(n.source == BOOK and "33" in n.text for n in result.notes)
    assert any("extra-monthly" in n.text for n in result.notes)


def test_payback_with_distribution_cost_and_quick_wins() -> None:
    slower = payback(30_000, 15_000, 500_000, extra_monthly=5_000)
    assert slower.net_monthly_savings == 10_000
    assert slower.payback_months == pytest.approx(50)
    assert not any("extra-monthly" in n.text for n in slower.notes)
    quick = payback(30_000, 15_000, 120_000)
    assert quick.payback_months == pytest.approx(8)
    assert quick.verdict == "pays-back-within-a-year"
    assert ONE_YEAR_MONTHS == 12
    free = payback(30_000, 15_000, 0)
    assert free.payback_months == 0
    assert free.break_even_month == 0


def test_payback_never_when_savings_do_not_cover_extra_cost() -> None:
    result = payback(10_000, 12_000, 1)
    assert result.net_monthly_savings == -2_000
    assert (result.payback_months, result.break_even_month, result.payback_years) == (
        None,
        None,
        None,
    )
    assert result.verdict == "never-pays-back"
    assert payback(30_000, 15_000, 1, extra_monthly=15_000).verdict == "never-pays-back"


@pytest.mark.parametrize(
    ("args", "kwargs", "message"),
    [
        ((-1, 0, 0), {}, "current-monthly"),
        ((1, -1, 0), {}, "new-monthly"),
        ((1, 0, -1), {}, "migration-cost"),
        ((1, 0, 1), {"extra_monthly": -1}, "extra-monthly"),
    ],
)
def test_payback_validation(
    args: tuple[float, float, float], kwargs: dict[str, float], message: str
) -> None:
    with pytest.raises(CalcInputError, match=message):
        payback(*args, **kwargs)


# --- Licences (Step 3 F8) -------------------------------------------------------------


def test_license_break_even_book_vector_15() -> None:
    assert licenses_to_break_even(1_000, 100) == 10
    assert licenses_to_break_even(1_050, 100) == 11
    assert licenses_to_break_even(0, 100) == 0
    result = license_break_even(1_000, 100)
    assert result.licenses_to_break_even == 10
    assert result.revenue_at_break_even == 1_000
    assert any(n.source == BOOK for n in result.notes)
    with pytest.raises(CalcInputError, match="license-price"):
        license_break_even(1_000, 0)
    with pytest.raises(CalcInputError, match="component-monthly"):
        license_break_even(-1, 10)


# --- Component share (Step 3 F7 / D10) ------------------------------------------------


def test_cost_share_book_vector_14() -> None:
    assert cost_share_pct(100, 100) == 100
    assert cost_share_pct(100, 1_000) == 10
    assert cost_share_pct(100, 100_000) == pytest.approx(0.1)


@pytest.mark.parametrize(
    ("component", "running", "band", "source"),
    [
        (100, 100, "think-for-days", BOOK),
        (500, 100, "think-for-days", BOOK),
        (100, 1_000, "still-a-lot", BOOK),
        (100, 10_000, "moderate", PLUGIN),
        (100, 100_000, "just-add-it", BOOK),
        (0, 100, "just-add-it", BOOK),
    ],
)
def test_component_share_bands(component: float, running: float, band: str, source: str) -> None:
    result = component_share(component, running)
    assert result.band == band
    assert result.source == source
    assert result.guidance


def test_share_bands_are_ordered_and_validation() -> None:
    assert [b.name for b in SHARE_BANDS] == [
        "think-for-days",
        "still-a-lot",
        "moderate",
        "just-add-it",
    ]
    with pytest.raises(CalcInputError, match="running-monthly"):
        component_share(1, 0)
    with pytest.raises(CalcInputError, match="component-monthly"):
        component_share(-1, 10)


# --- Scale vs extract (Step 4 P10) ----------------------------------------------------


def test_scale_vs_extract_book_example() -> None:
    result = scale_vs_extract(200, 50, 5, 10_000)
    assert result.monthly_saving == 9_000
    assert result.annual_saving == 108_000
    assert result.year1_net == 98_000
    assert result.break_even_month == 2
    assert result.verdict == "extract"
    assert any(n.source == BOOK for n in result.notes)


def test_scale_vs_extract_keep_scaling() -> None:
    small = scale_vs_extract(10, 50, 45, 10_000)
    assert small.year1_net == -9_400
    assert small.break_even_month == 200
    assert small.verdict == "keep-scaling"
    loss = scale_vs_extract(10, 50, 60, 10_000)
    assert loss.break_even_month is None
    assert loss.verdict == "keep-scaling"
    costly_ops = scale_vs_extract(200, 50, 5, 10_000, extra_monthly=9_000)
    assert costly_ops.monthly_saving == 0
    assert costly_ops.verdict == "keep-scaling"


@pytest.mark.parametrize(
    ("args", "kwargs", "message"),
    [
        ((0, 50, 5, 1), {}, "instances"),
        ((1.5, 50, 5, 1), {}, "instances"),
        ((1, -50, 5, 1), {}, "whole-app-monthly"),
        ((1, 50, -5, 1), {}, "module-monthly"),
        ((1, 50, 5, -1), {}, "extraction-cost"),
        ((1, 50, 5, 1), {"extra_monthly": -1}, "extra-monthly"),
    ],
)
def test_scale_vs_extract_validation(
    args: tuple[float, float, float, float], kwargs: dict[str, float], message: str
) -> None:
    with pytest.raises(CalcInputError, match=message):
        scale_vs_extract(*args, **kwargs)
