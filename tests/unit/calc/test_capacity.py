"""Unit tests for pragmatic_arch.calc.capacity (book Steps 3, 6 and 7 vectors)."""

from __future__ import annotations

import pytest

from pragmatic_arch.calc.capacity import (
    ACCELERATION_FACTORS,
    HEADROOM_MULTIPLES,
    TRIGGER_BAND_PCT,
    average_rps,
    estimate_rps,
    inflight,
    instances_needed,
    runway,
    size_instances,
    storage_cost,
    storage_gb,
    storage_growth,
    storage_worst_case,
    threads_needed,
)
from pragmatic_arch.calc.common import BOOK, PLUGIN, CalcInputError

# --- RPS ------------------------------------------------------------------------------


def test_rps_daily_book_vector_9() -> None:
    result = estimate_rps("day", users=10_000, requests_per_user=100)
    assert result.requests == 1_000_000
    assert result.requests_per_day == 1_000_000
    assert result.window_seconds == 86_400
    assert result.average_rps == pytest.approx(11.574, abs=1e-3)
    assert result.peak_rps == pytest.approx(result.average_rps)
    assert result.peak_to_average == pytest.approx(1)
    rows = {row.multiple: row for row in result.headroom_check}
    assert tuple(rows) == HEADROOM_MULTIPLES == (2.0, 3.0, 5.0)
    assert rows[3.0].average_rps == pytest.approx(34.72, abs=1e-2)
    assert rows[3.0].recommended is True
    assert rows[2.0].recommended is False
    assert rows[5.0].peak_rps == pytest.approx(57.87, abs=1e-2)
    assert result.load_test_rps == pytest.approx(result.peak_rps)
    assert any(n.source == BOOK and "3x" in n.text for n in result.notes)


@pytest.mark.parametrize(("hours", "expected"), [(8, 34.72), (12, 23.15), (10, 27.78)])
def test_rps_business_hours_windows(hours: float, expected: float) -> None:
    result = estimate_rps("day", requests=1_000_000, active_hours=hours)
    assert result.average_rps == pytest.approx(expected, abs=1e-2)


@pytest.mark.parametrize(
    ("requests", "expected"),
    [(2_150_000, 2.488), (13_000_000, 15.046), (630_000_000, 729.17)],
)
def test_rps_monthly_book_vector_10(requests: float, expected: float) -> None:
    result = estimate_rps("month", requests=requests, active_days=20, active_hours=12)
    assert result.window_seconds == 864_000
    assert result.average_rps == pytest.approx(expected, abs=1e-2)
    assert result.requests_per_day == pytest.approx(requests / 20)


def test_rps_monthly_peak_window_from_step_7() -> None:
    # 80% of a day's requests landing in one hour (Step 7 warning).
    result = estimate_rps(
        "month", requests=2_150_000, active_days=20, active_hours=12, peak_share=0.8, peak_hours=1
    )
    assert result.peak_window_seconds == 3_600
    assert result.peak_rps == pytest.approx(23.89, abs=1e-2)
    assert result.peak_to_average == pytest.approx(9.6, abs=1e-2)


def test_rps_users_per_month_defaults_to_30_days() -> None:
    result = estimate_rps("month", users=100_000, requests_per_user=300)
    assert result.active_days == 30
    assert result.average_rps == pytest.approx(30_000_000 / (30 * 86_400))
    assert any(n.source == PLUGIN and "30" in n.text for n in result.notes)


def test_rps_eval_vectors_num_01_to_05() -> None:
    year3 = estimate_rps(
        "day",
        requests=5_000 * 40 * 5,
        active_hours=14,
        peak_share=0.6,
        peak_hours=3,
        peak_factor=2.5,
    )
    assert year3.peak_rps == pytest.approx(139, rel=0.2)  # NUM-01
    assert year3.average_rps == pytest.approx(19.8, rel=0.2)  # NUM-02
    year1 = estimate_rps(
        "day", requests=800 * 40 * 5, active_hours=14, peak_share=0.6, peak_hours=3, peak_factor=2.5
    )
    assert year1.peak_rps == pytest.approx(22, rel=0.2)  # NUM-03
    telemetry = estimate_rps("day", requests=120_000 * 0.4 * 12 * 10, active_hours=10)
    assert telemetry.average_rps == pytest.approx(160, rel=0.2)  # NUM-05


def test_rps_headroom_fraction_and_inflight() -> None:
    result = estimate_rps(
        "day", requests=12 * 86_400, peak_factor=2, headroom=0.25, latency_ms=10_000
    )
    assert result.average_rps == pytest.approx(12)
    assert result.peak_rps == pytest.approx(24)
    assert result.load_test_rps == pytest.approx(30)
    assert result.inflight_average == pytest.approx(120)  # book vector 12
    assert result.inflight_peak == pytest.approx(240)
    fast = estimate_rps("day", requests=12 * 86_400, latency_ms=50)
    assert fast.inflight_average == pytest.approx(0.6)
    assert estimate_rps("day", requests=1).inflight_average is None


def test_rps_peak_window_below_average_is_flagged() -> None:
    result = estimate_rps("day", requests=86_400, peak_share=0.01, peak_hours=12)
    assert result.peak_rps < result.average_rps
    assert any("below the average" in n.text for n in result.notes)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"per": "week", "requests": 1}, "per must be 'day' or 'month'"),
        ({"per": "day"}, "give either requests or users"),
        ({"per": "day", "requests": 1, "users": 1, "requests_per_user": 1}, "not both"),
        ({"per": "day", "users": 1}, "requests-per-user"),
        ({"per": "day", "requests": 1, "requests_per_user": 2}, "only applies with users"),
        ({"per": "day", "requests": -1}, "requests must be greater than 0"),
        ({"per": "day", "requests": 1, "active_hours": 25}, "active-hours"),
        ({"per": "day", "requests": 1, "active_hours": 0}, "active-hours"),
        ({"per": "month", "requests": 1, "active_days": 32}, "active-days"),
        ({"per": "day", "requests": 1, "peak_share": 0.5}, "together"),
        ({"per": "day", "requests": 1, "peak_hours": 1}, "together"),
        ({"per": "day", "requests": 1, "peak_share": 1.5, "peak_hours": 1}, "peak-share"),
        ({"per": "day", "requests": 1, "peak_share": 0.5, "peak_hours": 30}, "peak-hours"),
        (
            {"per": "day", "requests": 1, "active_hours": 8, "peak_share": 1, "peak_hours": 9},
            "peak",
        ),
        ({"per": "day", "requests": 1, "peak_factor": 0.5}, "peak-factor must be at least 1"),
        ({"per": "day", "requests": 1, "headroom": -0.1}, "headroom"),
        ({"per": "day", "requests": 1, "latency_ms": 0}, "latency-ms"),
    ],
)
def test_rps_validation(kwargs: dict[str, object], message: str) -> None:
    per = kwargs.pop("per")
    with pytest.raises(CalcInputError, match=message):
        estimate_rps(per, **kwargs)  # type: ignore[arg-type]


def test_rps_primitives() -> None:
    assert average_rps(1_000_000, 86_400) == pytest.approx(11.574, abs=1e-3)
    assert inflight(12, 10) == 120
    with pytest.raises(CalcInputError):
        average_rps(1, 0)


# --- Instances ------------------------------------------------------------------------


def test_threads_and_instances_book_vector_11() -> None:
    assert threads_needed(730, 100) == 73
    assert instances_needed(73, 4) == 19
    assert instances_needed(73, 1) == 73
    assert instances_needed(0.0001, 4) == 1


def test_size_instances_defaults_reproduce_book() -> None:
    result = size_instances(730, 100, threads_per_instance=4)
    assert result.target_utilization == 1.0
    assert result.threads == 73
    assert result.instances == 19
    assert result.utilization_at_instances_pct == pytest.approx(73 / 76 * 100)
    assert result.p95_instances is None
    assert any("percentile" in n.text for n in result.notes)


def test_size_instances_with_utilization_and_p95() -> None:
    result = size_instances(
        730, 100, threads_per_instance=4, target_utilization=0.7, p95_latency_ms=250
    )
    assert result.usable_threads_per_instance == pytest.approx(2.8)
    assert result.instances == 27
    assert result.p95_threads == pytest.approx(182.5)
    assert result.p95_instances == 66
    assert not any("percentile" in n.text for n in result.notes)
    assert any(n.source == PLUGIN and "utilization" in n.text for n in result.notes)


@pytest.mark.parametrize(
    ("args", "kwargs", "message"),
    [
        ((0, 100), {}, "rps"),
        ((10, -1), {}, "latency-ms"),
        ((10, 10), {"threads_per_instance": 0}, "threads-per-instance"),
        ((10, 10), {"threads_per_instance": 1.5}, "threads-per-instance"),
        ((10, 10), {"target_utilization": 0}, "target-utilization"),
        ((10, 10), {"target_utilization": 1.2}, "target-utilization"),
        ((10, 10), {"p95_latency_ms": 0}, "p95-latency-ms"),
    ],
)
def test_size_instances_validation(
    args: tuple[float, float], kwargs: dict[str, float], message: str
) -> None:
    with pytest.raises(CalcInputError, match=message):
        size_instances(*args, **kwargs)  # type: ignore[arg-type]


# --- Storage --------------------------------------------------------------------------


def test_storage_primitives_book_vector_13() -> None:
    assert storage_gb(10_000, 1, 5) == 50
    assert storage_gb(10_000, 10, 3) == 300
    assert storage_cost(5_000_000, 0.01) == 50_000


def test_storage_worst_case() -> None:
    result = storage_worst_case(10_000, 10, 3_000_000, replicas=2, cost_per_gb_month=0.02)
    assert result.form == "worst-case"
    assert result.logical_gb == pytest.approx(300)
    assert result.stored_gb == pytest.approx(600)
    assert result.monthly_cost == pytest.approx(12)
    assert result.years_table == ()
    assert any(n.source == BOOK and "worst case" in n.text for n in result.notes)
    no_cost = storage_worst_case(10_000, 1, 5_000_000)
    assert no_cost.monthly_cost is None
    assert no_cost.logical_gb == pytest.approx(50)


@pytest.mark.parametrize(
    ("records", "size", "years", "expected_bytes"),
    [
        (5_760_000, 200, 1, 345.6e9),  # NUM-06
        (100_000, 2_500_000, 1, 75e12),  # NUM-07
        (100_000, 2_500_000, 3, 225e12),  # NUM-08
        (5_000, 400_000, 10, 6e12),  # NUM-09
    ],
)
def test_storage_growth_eval_vectors(
    records: float, size: float, years: int, expected_bytes: float
) -> None:
    result = storage_growth(records, size, years, days_per_year=300)
    assert result.logical_bytes == pytest.approx(expected_bytes)
    assert len(result.years_table) == years


def test_storage_growth_compounds_yearly_with_replicas_and_cost() -> None:
    result = storage_growth(1_000, 1_000, 3, yearly_growth=0.1, replicas=3, cost_per_gb_month=0.1)
    added = [row.added_bytes for row in result.years_table]
    assert added == pytest.approx([3.65e8, 4.015e8, 4.4165e8])
    assert result.years_table[-1].cumulative_bytes == pytest.approx(1.20815e9)
    assert result.logical_gb == pytest.approx(1.20815)
    assert result.stored_gb == pytest.approx(3.62445)
    assert result.monthly_cost == pytest.approx(0.362445)
    assert result.years_table[0].monthly_cost == pytest.approx(3 * 0.365 * 0.1)
    assert result.days_per_year == 365


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"records_per_day": 0}, "records-per-day"),
        ({"bytes_per_record": -1}, "bytes-per-record"),
        ({"years": 0}, "years"),
        ({"years": 101}, "years"),
        ({"days_per_year": 400}, "days-per-year"),
        ({"yearly_growth": -0.5}, "yearly-growth"),
        ({"replicas": 0}, "replicas"),
        ({"cost_per_gb_month": -1}, "cost-per-gb-month"),
    ],
)
def test_storage_growth_validation(kwargs: dict[str, float], message: str) -> None:
    params: dict[str, float] = {"records_per_day": 1, "bytes_per_record": 1, "years": 1, **kwargs}
    with pytest.raises(CalcInputError, match=message):
        storage_growth(**params)  # type: ignore[arg-type]


def test_storage_worst_case_validation() -> None:
    with pytest.raises(CalcInputError, match="users"):
        storage_worst_case(0, 1, 1)
    with pytest.raises(CalcInputError, match="items-per-user"):
        storage_worst_case(1, -1, 1)
    with pytest.raises(CalcInputError, match="max-item-bytes"):
        storage_worst_case(1, 1, 0)


# --- Runway ---------------------------------------------------------------------------


def test_runway_book_example() -> None:
    # Book Step 6: max 30,000 concurrent, 10,000 now, +1,000/month -> 20 months.
    result = runway(30_000, 10_000, monthly_growth_users=1_000)
    assert result.growth_model == "linear"
    assert result.runway_months == pytest.approx(20)
    assert TRIGGER_BAND_PCT == (77.0, 83.0)
    assert result.trigger_band_users == pytest.approx((23_100, 24_900))
    assert result.months_to_trigger == pytest.approx(13.1)
    assert result.utilization_pct == pytest.approx(33.33, abs=1e-2)
    assert result.headroom_users == 20_000
    assert result.status == "ok"
    assert ACCELERATION_FACTORS == (5.0, 10.0)
    assert [(r.factor, r.runway_months) for r in result.acceleration] == [(5.0, 4.0), (10.0, 2.0)]
    assert any(n.source == BOOK for n in result.notes)


def test_runway_plan_now_and_over_capacity() -> None:
    plan = runway(30_000, 24_000, monthly_growth_users=1_000)
    assert plan.status == "plan-now"
    assert plan.months_to_trigger == 0
    assert plan.runway_months == pytest.approx(6)
    over = runway(30_000, 31_000, monthly_growth_users=1_000)
    assert over.status == "at-breaking-point"
    assert over.runway_months == 0
    assert over.headroom_users == 0
    assert all(r.runway_months == 0 for r in over.acceleration)


def test_runway_compound_growth_is_a_plugin_addition() -> None:
    result = runway(30_000, 10_000, monthly_growth_rate=0.05)
    assert result.growth_model == "compound"
    assert result.runway_months == pytest.approx(22.52, abs=1e-2)
    assert result.months_to_trigger == pytest.approx(17.16, abs=1e-2)
    assert result.acceleration == ()
    assert any(n.source == PLUGIN and "compound" in n.text for n in result.notes)
    done = runway(30_000, 30_000, monthly_growth_rate=0.05)
    assert done.runway_months == 0


@pytest.mark.parametrize(
    ("args", "kwargs", "message"),
    [
        ((30_000, 10_000), {}, "exactly one of"),
        ((30_000, 10_000), {"monthly_growth_users": 1, "monthly_growth_rate": 0.1}, "exactly one"),
        ((30_000, 10_000), {"monthly_growth_users": 0}, "monthly-growth-users"),
        ((30_000, 10_000), {"monthly_growth_rate": -0.1}, "monthly-growth-rate"),
        ((0, 10), {"monthly_growth_users": 1}, "breaking-point-users"),
        ((10, -1), {"monthly_growth_users": 1}, "current-users"),
        ((10, 0), {"monthly_growth_rate": 0.1}, "current-users must be greater than 0"),
    ],
)
def test_runway_validation(
    args: tuple[float, float], kwargs: dict[str, float], message: str
) -> None:
    with pytest.raises(CalcInputError, match=message):
        runway(*args, **kwargs)
