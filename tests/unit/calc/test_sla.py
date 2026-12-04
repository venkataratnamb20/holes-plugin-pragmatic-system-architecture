"""Unit tests for pragmatic_arch.calc.sla, including the book's Step-3 test vectors."""

from __future__ import annotations

import pytest

from pragmatic_arch.calc.common import BOOK, PLUGIN, CalcInputError
from pragmatic_arch.calc.sla import (
    BOOK_YEAR_DAYS,
    CONVENTIONS,
    DEFAULT_CONVENTION,
    TIGHT_SHARE_PCT,
    OperatingWindow,
    allowed_downtime,
    composite,
    downtime_budget,
    downtime_cost,
    downtime_loss,
    downtime_table,
    operating_window,
    periods,
)


def test_conventions() -> None:
    assert DEFAULT_CONVENTION == "365"
    assert set(CONVENTIONS) == {"365", "book", "365.2425"}
    assert BOOK_YEAR_DAYS == 362.2425
    assert CONVENTIONS["book"].source == BOOK
    assert CONVENTIONS["365"].source == PLUGIN
    assert [p.name for p in periods("365")] == ["year", "month_avg", "month_30d", "week", "day"]
    assert periods("book")[0].seconds == 31_297_752
    with pytest.raises(CalcInputError, match=r"unknown convention 'julian' \(choose 365, book"):
        periods("julian")


@pytest.mark.parametrize(
    ("availability", "seconds", "human"),
    [
        # Book Step 3 F1, test vectors 1-4: printed yearly figures need a 362.2425-day year.
        (99.5, 156_488.76, "1d 19h 28m 8.76s"),
        (99.9, 31_297.752, "8h 41m 37.75s"),
        (99.99, 3_129.7752, "52m 9.78s"),
        (99.999, 312.97752, "5m 12.98s"),
    ],
)
def test_book_convention_reproduces_printed_figures(
    availability: float, seconds: float, human: str
) -> None:
    result = allowed_downtime(availability, "book")
    assert result.seconds("year") == pytest.approx(seconds)
    year = result.periods[0]
    assert year.human == human
    assert year.downtime_minutes == pytest.approx(seconds / 60)


def test_365_convention_vector_5() -> None:
    result = allowed_downtime(99.9)
    assert result.convention == "365"
    assert result.unavailability == pytest.approx(0.001)
    assert result.seconds("year") == pytest.approx(31_536)
    assert result.seconds("month_30d") == pytest.approx(2_592)
    assert result.seconds("month_avg") == pytest.approx(2_628)
    assert result.seconds("week") == pytest.approx(604.8)
    assert result.seconds("day") == pytest.approx(86.4)
    with pytest.raises(KeyError):
        result.seconds("fortnight")


def test_gregorian_convention() -> None:
    result = allowed_downtime(99.9, "365.2425")
    assert result.seconds("year") == pytest.approx(31_556.952)
    assert result.periods[0].human == "8h 45m 56.95s"
    assert result.periods[1].human == "43m 49.75s"


def test_downtime_eval_vector_num_11() -> None:
    assert allowed_downtime(99.99).seconds("year") / 60 == pytest.approx(52.56)


@pytest.mark.parametrize("availability", [-0.1, 100.5, float("nan")])
def test_allowed_downtime_rejects_out_of_range(availability: float) -> None:
    with pytest.raises(CalcInputError, match="availability"):
        allowed_downtime(availability)


def test_extremes_are_valid() -> None:
    assert allowed_downtime(100).seconds("year") == 0
    assert allowed_downtime(0).seconds("day") == 86_400


def test_downtime_table_keeps_order_and_notes() -> None:
    table = downtime_table([99.9, 99.99], "book")
    assert [r.availability_pct for r in table.rows] == [99.9, 99.99]
    assert table.year_days == BOOK_YEAR_DAYS
    assert any(n.source == BOOK for n in table.notes)
    with pytest.raises(CalcInputError, match="at least one availability"):
        downtime_table([])


def test_composite_book_failover_case() -> None:
    result = composite("serial(99.9, parallel(db1:99.5, db2:99.5))", target_pct=99.9)
    assert result.expression == "serial(99.9, parallel(db1:99.5, db2:99.5))"
    assert result.availability_pct == pytest.approx(99.8975025)
    assert result.exact_availability == "0.998975025"
    assert result.weakest_component_pct == 99.5
    assert result.component_count == 3
    assert result.meets_target is False
    assert result.gap_pct == pytest.approx(-0.0024975)
    assert result.tree.kind == "serial"
    assert result.downtime.seconds("year") == pytest.approx(0.001024975 * 31_536_000)
    assert any("fallback" in n.text for n in result.notes)
    assert any(n.source == PLUGIN for n in result.notes)


def test_composite_without_target_and_meeting_target() -> None:
    plain = composite("serial(99.9, 99.5)")
    assert plain.availability_pct == pytest.approx(99.4005)
    assert (plain.target_pct, plain.meets_target, plain.gap_pct) == (None, None, None)
    met = composite("parallel(99.5, 99.99)", target_pct=99.99)
    assert met.meets_target is True
    assert met.availability_pct == pytest.approx(99.99995)


def test_composite_eval_vector_num_10() -> None:
    result = composite("serial(99.95, 99.95, 99.9, 99.0, 99.9)")
    assert result.availability_pct == pytest.approx(98.7, abs=0.2)
    assert result.exact_availability == "0.9870332160152475"


def test_composite_warns_about_fraction_like_values() -> None:
    result = composite("serial(0.999, 0.995)")
    assert any("percentages" in n.text for n in result.notes)
    assert not any("percentages" in n.text for n in composite("99").notes)


def test_composite_rejects_bad_target_and_expression() -> None:
    with pytest.raises(CalcInputError, match="target"):
        composite("99", target_pct=120)
    with pytest.raises(CalcInputError, match="composite expression"):
        composite("serial(")


def test_downtime_budget_fits_tight_and_exceeds() -> None:
    fits = downtime_budget(99.9, 2, 5)
    assert fits.allowed_minutes == pytest.approx(43.8)
    assert fits.deploy_minutes == 10
    assert fits.verdict == "fits"
    assert fits.max_deploys_per_month == 8
    tight = downtime_budget(99.9, 8, 5)
    assert tight.planned_minutes == 40
    assert tight.remaining_minutes == pytest.approx(3.8)
    assert tight.used_share_pct == pytest.approx(40 / 43.8 * 100)
    assert tight.verdict == "tight"
    assert TIGHT_SHARE_PCT == 50.0
    over = downtime_budget(99.9, 10, 5)
    assert over.verdict == "exceeds"
    assert over.remaining_minutes == pytest.approx(-6.2)


def test_downtime_budget_with_offline_migrations() -> None:
    # Book D7: offline migrations take about an hour each.
    result = downtime_budget(
        99.5, 4, 2, offline_migrations_per_year=6, downtime_per_migration_min=60
    )
    assert result.migration_minutes_per_month == pytest.approx(30)
    assert result.planned_minutes == pytest.approx(38)
    assert result.allowed_minutes == pytest.approx(219)
    assert result.verdict == "fits"


def test_downtime_budget_edge_cases() -> None:
    zero_downtime = downtime_budget(99.99, 30, 0)
    assert zero_downtime.max_deploys_per_month is None
    assert zero_downtime.verdict == "fits"
    perfect = downtime_budget(100, 0, 0)
    assert perfect.used_share_pct == 0
    assert perfect.verdict == "fits"
    impossible = downtime_budget(100, 1, 1)
    assert impossible.used_share_pct is None
    assert impossible.verdict == "exceeds"
    with pytest.raises(CalcInputError, match="deploys-per-month"):
        downtime_budget(99.9, -1, 5)
    with pytest.raises(CalcInputError, match="downtime-per-deploy-min"):
        downtime_budget(99.9, 1, -5)
    with pytest.raises(CalcInputError, match="offline-migrations-per-year"):
        downtime_budget(99.9, 1, 1, offline_migrations_per_year=-1)


# Business-hours SLA: Monday-Saturday 06:00-20:00 = 14 h x 6 days = half the calendar.
SHOP = OperatingWindow(14, 6)


def test_operating_window_shape_and_validation() -> None:
    assert SHOP.share == 0.5
    assert SHOP.gap_minutes == 600  # the nightly gap between two operating days
    assert SHOP.describe() == "14 h a day, 6 days a week (50% of the calendar)"
    assert OperatingWindow(24, 5).gap_minutes == 2880  # weekends only
    assert OperatingWindow(24, 7).gap_minutes == 0
    assert OperatingWindow(8.5, 5).describe().startswith("8.5 h a day, 5 days a week")
    assert operating_window(None, None) is None
    assert operating_window(14, None) == OperatingWindow(14, 7)
    assert operating_window(None, 5) == OperatingWindow(24, 5)
    for hours, days, fragment in (
        (0, 6, "hours-per-day"),
        (25, 6, "hours-per-day must be between 0 and 24"),
        (14, 0, "days-per-week"),
        (14, 8, "days-per-week must be between 0 and 7"),
    ):
        with pytest.raises(CalcInputError, match=fragment):
            operating_window(hours, days)


def test_allowed_downtime_counts_only_the_operating_window() -> None:
    down = allowed_downtime(99.9, window=SHOP)
    assert down.window == SHOP
    assert down.seconds("year") == pytest.approx(15_768)
    assert down.seconds("month_avg") == pytest.approx(1_314)
    assert down.seconds("month_30d") == pytest.approx(1_296)
    assert down.seconds("week") == pytest.approx(302.4)
    assert down.seconds("day") == pytest.approx(50.4)  # one operating day of 14 h
    assert [p.label for p in periods(window=SHOP)][-1] == "Operating day"
    assert allowed_downtime(99.9).window is None
    table = downtime_table([99.9], window=SHOP)
    assert table.window == SHOP
    assert any("operating window" in n.text and n.source == PLUGIN for n in table.notes)
    assert downtime_table([99.9]).window is None


def test_downtime_budget_with_deploys_outside_the_operating_window() -> None:
    inside = downtime_budget(99.9, 20, 5, window=SHOP)
    assert inside.allowed_minutes == pytest.approx(21.9)
    assert inside.deploy_minutes == 100
    assert inside.verdict == "exceeds"
    assert inside.counted_minutes_per_deploy == 5
    outside = downtime_budget(99.9, 20, 5, window=SHOP, deploys_outside_window=True)
    assert (outside.deploys_outside_window, outside.window) == (True, SHOP)
    assert outside.counted_minutes_per_deploy == 0
    assert outside.deploy_minutes == 0
    assert outside.max_deploys_per_month is None
    assert outside.verdict == "fits"
    assert any("off-hours" in n.text and n.source == BOOK for n in outside.notes)
    # A deploy longer than the nightly gap spills into the window: the overrun counts.
    overrun = downtime_budget(99.9, 2, 660, window=SHOP, deploys_outside_window=True)
    assert overrun.counted_minutes_per_deploy == 60
    assert overrun.deploy_minutes == 120
    assert overrun.max_deploys_per_month == 0
    plain = downtime_budget(99.9, 2, 5)
    assert (plain.window, plain.deploys_outside_window) == (None, False)
    assert plain.counted_minutes_per_deploy == 5
    for window in (None, OperatingWindow(24, 7)):
        with pytest.raises(CalcInputError, match="outside the operating window"):
            downtime_budget(99.9, 2, 5, window=window, deploys_outside_window=True)


def test_downtime_loss_vector_16() -> None:
    assert downtime_loss(10_000, 522) == 5_220_000
    with pytest.raises(CalcInputError, match="cost-per-minute"):
        downtime_loss(-1, 5)


def test_downtime_cost_compares_nines() -> None:
    table = downtime_cost([99.9, 99.99], revenue_per_minute=10_000)
    assert table.revenue_per_hour == 600_000
    first, second = table.rows
    assert first.downtime_minutes_per_year == pytest.approx(525.6)
    assert first.cost_per_year == pytest.approx(5_256_000)
    assert first.cost_per_month == pytest.approx(438_000)
    assert first.saving_vs_previous is None
    assert second.cost_per_year == pytest.approx(525_600)
    assert second.saving_vs_previous == pytest.approx(4_730_400)
    book = downtime_cost([99.9], revenue_per_minute=10_000, convention="book")
    assert book.rows[0].cost_per_year == pytest.approx(5_216_292)
    with pytest.raises(CalcInputError, match="revenue"):
        downtime_cost([99.9], revenue_per_minute=-5)
    with pytest.raises(CalcInputError, match="at least one availability"):
        downtime_cost([], revenue_per_minute=5)
    with pytest.raises(CalcInputError, match="exactly one of revenue-per-minute"):
        downtime_cost([99.9])
    with pytest.raises(CalcInputError, match="exactly one of revenue-per-minute"):
        downtime_cost([99.9], revenue_per_minute=1, revenue_per_hour=60)
