"""Unit tests for pragmatic_arch.decide.sla_budget (the calc.sla adapter)."""

from __future__ import annotations

import types
from dataclasses import dataclass

import pytest

from pragmatic_arch.decide import sla_budget
from pragmatic_arch.decide.sla_budget import (
    YEAR_365_S,
    fallback_year_seconds,
    load_calc_downtime,
    yearly_downtime,
)


def test_fallback_uses_a_365_day_year() -> None:
    assert fallback_year_seconds(99.9) == pytest.approx(31_536.0)
    assert fallback_year_seconds(99.5) == pytest.approx(157_680.0)
    assert YEAR_365_S == 31_536_000


@dataclass(frozen=True)
class _Periods:
    year: float
    month: float


class _CalcDowntime:
    def seconds(self, period: str) -> float:
        return {"year": 31_536.0}[period]


@pytest.mark.parametrize(
    "result",
    [
        _CalcDowntime(),
        {"year": 31_536.0, "month": 2_592.0},
        {"year_s": 31_536.0},
        {"per_period": {"year": 31_536.0}},
        _Periods(31_536.0, 2_592.0),
        31_536.0,
    ],
)
def test_calc_results_of_any_reasonable_shape_are_used(result: object) -> None:
    calls: list[tuple[float, str]] = []

    def downtime(availability_pct: float, convention: str = "365") -> object:
        calls.append((availability_pct, convention))
        return result

    seconds, source = yearly_downtime(99.9, downtime=downtime)
    assert seconds == pytest.approx(31_536.0)
    assert source == "calc.sla"
    assert calls == [(99.9, "365")]


@pytest.mark.parametrize(
    "result",
    [
        {"month": 2_592.0},
        "8h",
        {"year": "a lot"},
        0.000_999,  # a fraction-based calculator: rejected by the sanity check
        {"year": float("nan")},
        {"outer": {"inner": {"year": 31_536.0}}},
    ],
)
def test_unusable_calc_results_fall_back(result: object) -> None:
    seconds, source = yearly_downtime(99.9, downtime=lambda *_a, **_k: result)
    assert seconds == pytest.approx(31_536.0)
    assert source == "fallback"


def test_calc_errors_fall_back() -> None:
    def broken(*_args: object, **_kwargs: object) -> object:
        raise ValueError("boom")

    assert yearly_downtime(99.5, downtime=broken)[1] == "fallback"
    assert yearly_downtime(99.5, downtime=None) == (pytest.approx(157_680.0), "fallback")


def test_loader_handles_missing_module_and_missing_function() -> None:
    def missing(name: str) -> types.ModuleType:
        raise ModuleNotFoundError(name)

    assert load_calc_downtime(missing) is None
    assert load_calc_downtime(lambda _n: types.ModuleType("empty")) is None
    module = types.ModuleType("sla")
    module.downtime = lambda _pct, **_kw: {"year": 1.0}  # type: ignore[attr-defined]
    assert load_calc_downtime(lambda _n: module) is module.downtime  # type: ignore[attr-defined]
    module.allowed_downtime = lambda _pct, **_kw: 1.0  # type: ignore[attr-defined]
    preferred = module.allowed_downtime  # type: ignore[attr-defined]
    assert load_calc_downtime(lambda _n: module) is preferred


def test_real_calculator_is_used_when_installed() -> None:
    seconds, source = yearly_downtime(99.9)
    assert seconds == pytest.approx(31_536.0)
    assert source in {"calc.sla", "fallback"}
    if load_calc_downtime() is not None:
        assert source == "calc.sla"


def test_loader_survives_a_broken_module() -> None:
    def broken(name: str) -> types.ModuleType:
        raise SyntaxError(name)

    assert load_calc_downtime(broken) is None


def test_default_loader_is_used_when_not_injected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sla_budget, "load_calc_downtime", lambda: None)
    assert yearly_downtime(99.9) == (pytest.approx(31_536.0), "fallback")
