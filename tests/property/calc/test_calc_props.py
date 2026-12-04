"""Property-based tests for the calculators (Hypothesis)."""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

from hypothesis import assume, given
from hypothesis import strategies as st

from pragmatic_arch.calc.capacity import estimate_rps, runway, size_instances
from pragmatic_arch.calc.common import CalcInputError, fmt_duration, fmt_num, parse_bytes
from pragmatic_arch.calc.economics import payback, scale_vs_extract
from pragmatic_arch.calc.expr import (
    Component,
    Group,
    Node,
    availability,
    components,
    parse,
    to_text,
)
from pragmatic_arch.calc.sla import CONVENTIONS, OperatingWindow, allowed_downtime, downtime_budget

PERCENT = st.floats(min_value=0, max_value=100, allow_nan=False, allow_infinity=False)
CONVENTION = st.sampled_from(sorted(CONVENTIONS))
POSITIVE = st.floats(min_value=1e-3, max_value=1e7, allow_nan=False, allow_infinity=False)

# Percent literals as the parser sees them: finite decimals in [0, 100].
LITERAL = st.decimals(
    min_value=Decimal(0), max_value=Decimal(100), places=4, allow_nan=False, allow_infinity=False
).map(lambda d: Fraction(str(d)))
LABEL = st.one_of(st.just(""), st.from_regex(r"[A-Za-z_][A-Za-z0-9_.\-]{0,8}", fullmatch=True))
LEAF = st.builds(Component, LITERAL, LABEL)
NODES: st.SearchStrategy[Node] = st.recursive(
    LEAF,
    lambda children: st.builds(
        Group,
        st.sampled_from(["serial", "parallel"]),
        st.lists(children, min_size=1, max_size=4).map(tuple),
    ),
    max_leaves=12,
)


# --- SLA ------------------------------------------------------------------------------


@given(PERCENT, PERCENT, CONVENTION)
def test_downtime_is_monotonic_decreasing_in_availability(a: float, b: float, conv: str) -> None:
    low, high = sorted((a, b))
    worse, better = allowed_downtime(low, conv), allowed_downtime(high, conv)
    for w, g in zip(worse.periods, better.periods, strict=True):
        assert w.downtime_seconds >= g.downtime_seconds
        assert 0 <= g.downtime_seconds <= g.period_seconds


HOURS = st.floats(min_value=0.5, max_value=24, allow_nan=False, allow_infinity=False)
DAYS = st.floats(min_value=0.5, max_value=7, allow_nan=False, allow_infinity=False)


@given(PERCENT, CONVENTION, HOURS, DAYS)
def test_window_scales_the_yearly_budget_by_its_share(
    a: float, conv: str, hours: float, days: float
) -> None:
    window = OperatingWindow(hours, days)
    assert 0 < window.share <= 1
    full = allowed_downtime(a, conv).seconds("year")
    scoped = allowed_downtime(a, conv, window=window).seconds("year")
    assert scoped <= full + 1e-6
    assert abs(scoped - full * window.share) <= 1e-6 * max(1.0, full)


@given(HOURS.filter(lambda h: h < 24), DAYS, st.integers(0, 60), st.integers(0, 1_000))
def test_deploying_outside_the_window_never_uses_more_budget(
    hours: float, days: float, deploys: int, minutes: int
) -> None:
    window = OperatingWindow(hours, days)
    inside = downtime_budget(99.9, deploys, minutes, window=window)
    outside = downtime_budget(99.9, deploys, minutes, window=window, deploys_outside_window=True)
    assert 0 <= outside.deploy_minutes <= inside.deploy_minutes
    assert outside.allowed_minutes == inside.allowed_minutes


@given(PERCENT, CONVENTION)
def test_downtime_human_text_never_fails(a: float, conv: str) -> None:
    for period in allowed_downtime(a, conv).periods:
        assert period.human


@given(NODES)
def test_parser_round_trips(node: Node) -> None:
    text = to_text(node)
    assert parse(text) == node
    assert parse(text.upper().replace(", ", " ,  ")) == _upper_labels(node)


def _upper_labels(node: Node) -> Node:
    if isinstance(node, Component):
        return Component(node.percent, node.label.upper())
    return Group(node.op, tuple(_upper_labels(c) for c in node.children))


@given(NODES)
def test_composite_stays_within_bounds(node: Node) -> None:
    value = availability(node)
    assert 0 <= value <= 1
    leaves = [c.percent / 100 for c in components(node)]
    if all(leaf == 1 for leaf in leaves):
        assert value == 1
    if all(leaf == 0 for leaf in leaves):
        assert value == 0


@given(st.lists(LITERAL, min_size=1, max_size=8))
def test_serial_is_at_most_the_weakest_component(values: list[Fraction]) -> None:
    node = Group("serial", tuple(Component(v) for v in values))
    assert availability(node) <= min(values) / 100


@given(st.lists(LITERAL, min_size=1, max_size=8))
def test_parallel_is_at_least_the_strongest_component(values: list[Fraction]) -> None:
    node = Group("parallel", tuple(Component(v) for v in values))
    assert availability(node) >= max(values) / 100


@given(st.text(max_size=60))
def test_parser_only_raises_calc_input_errors(text: str) -> None:
    try:
        node = parse(text)
    except CalcInputError:
        return
    assert 0 <= availability(node) <= 1


# --- Capacity -------------------------------------------------------------------------


@given(POSITIVE, POSITIVE, POSITIVE, POSITIVE, st.integers(1, 64))
def test_instances_monotonic_in_rps_and_latency(
    rps_a: float, rps_b: float, lat_a: float, lat_b: float, threads: int
) -> None:
    rps_lo, rps_hi = sorted((rps_a, rps_b))
    lat_lo, lat_hi = sorted((lat_a, lat_b))
    base = size_instances(rps_lo, lat_lo, threads_per_instance=threads).instances
    assert size_instances(rps_hi, lat_lo, threads_per_instance=threads).instances >= base
    assert size_instances(rps_lo, lat_hi, threads_per_instance=threads).instances >= base
    assert base >= 1


@given(
    st.floats(1, 1e7, allow_nan=False),
    st.floats(0, 2e7, allow_nan=False),
    st.floats(1e-3, 1e6, allow_nan=False),
)
def test_runway_never_negative(max_users: float, current: float, growth: float) -> None:
    result = runway(max_users, current, monthly_growth_users=growth)
    assert result.runway_months >= 0
    assert result.months_to_trigger >= 0
    assert result.headroom_users >= 0
    assert all(row.runway_months >= 0 for row in result.acceleration)


@given(
    st.floats(1, 1e7, allow_nan=False),
    st.floats(1e-3, 2e7, allow_nan=False),
    st.floats(1e-4, 5, allow_nan=False),
)
def test_compound_runway_never_negative(max_users: float, current: float, rate: float) -> None:
    result = runway(max_users, current, monthly_growth_rate=rate)
    assert result.runway_months >= 0
    assert result.months_to_trigger >= 0


@given(st.floats(1, 1e7, allow_nan=False), st.floats(0, 1e7, allow_nan=False))
def test_runway_shrinks_as_users_grow(max_users: float, current: float) -> None:
    assume(current + 10 <= 2e7)
    now = runway(max_users, current, monthly_growth_users=100).runway_months
    later = runway(max_users, current + 10, monthly_growth_users=100).runway_months
    assert later <= now


@given(POSITIVE, st.floats(1, 24), st.floats(1, 10))
def test_peak_is_never_below_average_without_a_peak_window(
    requests: float, hours: float, factor: float
) -> None:
    result = estimate_rps("day", requests=requests, active_hours=hours, peak_factor=factor)
    assert result.peak_rps >= result.average_rps
    three = next(r for r in result.headroom_check if r.multiple == 3.0)
    assert three.average_rps >= result.average_rps


# --- Economics and formatting ---------------------------------------------------------


@given(POSITIVE, POSITIVE, st.floats(0, 1e7, allow_nan=False))
def test_payback_break_even_month_covers_the_payback(c0: float, c1: float, m: float) -> None:
    result = payback(c0, c1, m)
    if result.payback_months is None:
        assert result.verdict == "never-pays-back"
    else:
        assert result.break_even_month is not None
        assert result.break_even_month + 1e-6 >= result.payback_months


@given(st.integers(1, 10_000), POSITIVE, POSITIVE, st.floats(0, 1e7, allow_nan=False))
def test_scale_vs_extract_year1_net_identity(n: int, whole: float, module: float, e: float) -> None:
    result = scale_vs_extract(n, whole, module, e)
    assert abs(result.year1_net - (12 * result.monthly_saving - e)) <= 1e-6 * max(1.0, e)


@given(st.integers(0, 10**15))
def test_parse_bytes_reads_plain_and_grouped_integers(n: int) -> None:
    assert parse_bytes(str(n)) == n
    assert parse_bytes(f"{n:,}B") == n


@given(st.floats(0, 1e9, allow_nan=False))
def test_fmt_duration_and_num_never_fail(seconds: float) -> None:
    assert fmt_duration(seconds)
    assert fmt_num(seconds)
