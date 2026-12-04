"""Unit tests for pragmatic_arch.calc.common (validation, parsing and formatting helpers)."""

from __future__ import annotations

import math

import pytest

from pragmatic_arch.calc.common import (
    BOOK,
    PLUGIN,
    CalcInputError,
    Note,
    at_least,
    ceil_count,
    fmt_bytes,
    fmt_duration,
    fmt_money,
    fmt_num,
    fmt_pct,
    non_negative,
    parse_bytes,
    parse_number,
    positive,
    whole,
    within,
)


def test_sources_and_note() -> None:
    assert (BOOK, PLUGIN) == ("book", "plugin-default")
    note = Note(BOOK, "Validate at 3x.")
    assert note.label == "book"
    assert Note(PLUGIN, "x").label == "plugin default"


def test_calc_input_error_is_a_value_error() -> None:
    assert issubclass(CalcInputError, ValueError)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(18.25, 19), (73.0, 73), (73.0000000001, 73), (0.2, 1), (0.0, 0), (2.0000001, 3)],
)
def test_ceil_count_ignores_float_noise(value: float, expected: int) -> None:
    assert ceil_count(value) == expected


def test_positive_and_non_negative() -> None:
    assert positive("rps", 2.5) == 2.5
    assert non_negative("cost", 0.0) == 0.0
    with pytest.raises(CalcInputError, match=r"rps must be greater than 0 \(got -5\)"):
        positive("rps", -5.0)
    with pytest.raises(CalcInputError, match="greater than 0"):
        positive("rps", 0.0)
    with pytest.raises(CalcInputError, match=r"cost must be 0 or more \(got -1\)"):
        non_negative("cost", -1.0)
    with pytest.raises(CalcInputError, match="finite"):
        positive("rps", math.inf)
    with pytest.raises(CalcInputError, match="finite"):
        non_negative("cost", math.nan)


def test_within_and_at_least() -> None:
    assert within("availability", 100.0, 0.0, 100.0) == 100.0
    with pytest.raises(CalcInputError, match=r"availability must be between 0 and 100 \(got 101\)"):
        within("availability", 101.0, 0.0, 100.0)
    with pytest.raises(CalcInputError, match="finite"):
        within("availability", math.nan, 0.0, 100.0)
    assert at_least("peak-factor", 1.0, 1.0) == 1.0
    with pytest.raises(CalcInputError, match=r"peak-factor must be at least 1 \(got 0.5\)"):
        at_least("peak-factor", 0.5, 1.0)
    with pytest.raises(CalcInputError, match="finite"):
        at_least("peak-factor", math.inf, 1.0)


def test_whole() -> None:
    assert whole("replicas", 3.0) == 3
    assert isinstance(whole("replicas", 3), int)
    with pytest.raises(CalcInputError, match=r"replicas must be a whole number of at least 1"):
        whole("replicas", 0)
    with pytest.raises(CalcInputError, match="whole number"):
        whole("replicas", 2.5)
    with pytest.raises(CalcInputError, match="whole number"):
        whole("replicas", math.inf)
    assert whole("count", 0, minimum=0) == 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("99.9", 99.9),
        ("99.9%", 99.9),
        (" 1,000,000 ", 1_000_000.0),
        ("1_000", 1000.0),
        ("-5", -5.0),
        ("2.5e3", 2500.0),
        (".5", 0.5),
    ],
)
def test_parse_number(text: str, expected: float) -> None:
    assert parse_number(text) == expected


@pytest.mark.parametrize("text", ["", "abc", "nan", "inf", "-inf", "1.2.3", "%"])
def test_parse_number_rejects_garbage(text: str) -> None:
    with pytest.raises(CalcInputError, match="expected a number"):
        parse_number(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("512", 512.0),
        ("512B", 512.0),
        ("400KB", 400_000.0),
        ("400 kb", 400_000.0),
        ("2.5MB", 2_500_000.0),
        ("5M", 5_000_000.0),
        ("1GiB", 1024.0**3),
        ("1KiB", 1024.0),
        ("3TB", 3e12),
        ("1PB", 1e15),
        ("1,000", 1000.0),
        ("2e3", 2000.0),
    ],
)
def test_parse_bytes(text: str, expected: float) -> None:
    assert parse_bytes(text) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["", "MB", "-1KB", "5XB", "1.2.3MB", "nan"])
def test_parse_bytes_rejects_garbage(text: str) -> None:
    with pytest.raises(CalcInputError, match="invalid byte size"):
        parse_bytes(text)


@pytest.mark.parametrize(
    ("value", "decimals", "expected"),
    [
        (5_220_000.0, 2, "5,220,000"),
        (11.574074, 2, "11.57"),
        (2.488425, 3, "2.488"),
        (0.0069, 2, "0.0069"),
        (0.6, 2, "0.6"),
        (0.0, 2, "0"),
        (-0.0, 2, "0"),
        (-1234.5, 1, "-1,234.5"),
        (100.0, 2, "100"),
        (1e-15, 2, "0"),
        (5.6, 0, "6"),
        (1234.0, 0, "1,234"),
    ],
)
def test_fmt_num(value: float, decimals: int, expected: str) -> None:
    assert fmt_num(value, decimals) == expected


def test_fmt_pct_and_money() -> None:
    assert fmt_pct(99.8975025, 7) == "99.8975025%"
    assert fmt_pct(33.3333333) == "33.33%"
    assert fmt_money(5_220_000.0) == "5,220,000"
    assert fmt_money(1234.567) == "1,234.57"


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0.0, "0s"),
        (156_488.76, "1d 19h 28m 8.76s"),
        (31_536.0, "8h 45m 36s"),
        (3_153.6, "52m 33.6s"),
        (0.864, "0.864s"),
        (6.048, "6.048s"),
        (12_960.0, "3h 36m"),
        (60.48, "1m 0.48s"),
        (86_400.0, "1d"),
        (59.9999, "1m"),
        (2_592.0, "43m 12s"),
    ],
)
def test_fmt_duration(seconds: float, expected: str) -> None:
    assert fmt_duration(seconds) == expected


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (0.0, "0 B"),
        (512.0, "512 B"),
        (2_500_000.0, "2.5 MB"),
        (345.6e9, "345.6 GB"),
        (75e12, "75 TB"),
        (6e12, "6 TB"),
        (2e18, "2,000 PB"),
    ],
)
def test_fmt_bytes(n: float, expected: str) -> None:
    assert fmt_bytes(n) == expected
