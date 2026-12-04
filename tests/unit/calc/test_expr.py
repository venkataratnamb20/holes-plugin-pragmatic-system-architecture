"""Unit tests for the composite-availability mini-language (pragmatic_arch.calc.expr)."""

from __future__ import annotations

from fractions import Fraction

import pytest

from pragmatic_arch.calc.common import CalcInputError
from pragmatic_arch.calc.expr import (
    MAX_DEPTH,
    MAX_EXPRESSION_CHARS,
    Component,
    Group,
    availability,
    components,
    decimal_text,
    explain,
    parallel,
    parse,
    serial,
    to_text,
    tokenize,
)


def test_parse_nested_expression() -> None:
    node = parse("serial(99.9, parallel(99.5, 99.5), 99.95)")
    assert node == Group(
        "serial",
        (
            Component(Fraction("99.9")),
            Group("parallel", (Component(Fraction("99.5")), Component(Fraction("99.5")))),
            Component(Fraction("99.95")),
        ),
    )


def test_parse_is_case_and_whitespace_insensitive_and_accepts_percent_signs() -> None:
    assert parse("  SERIAL ( 99.9% ,Parallel(99.5%,99.99) )  ") == parse(
        "serial(99.9, parallel(99.5, 99.99))"
    )


def test_parse_labels_and_bare_number() -> None:
    assert parse("api:99.95") == Component(Fraction("99.95"), "api")
    assert parse("100") == Component(Fraction(100))
    node = parse("serial(app-1:99.9, db.primary:99.5)")
    assert isinstance(node, Group)
    assert [c.label for c in components(node)] == ["app-1", "db.primary"]
    # A label may reuse an operator name: the colon disambiguates it.
    assert parse("serial:99") == Component(Fraction(99), "serial")


def test_single_child_groups_are_allowed() -> None:
    assert availability(parse("parallel(99)")) == Fraction(99, 100)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", r"expected a percentage, serial\(\.\.\.\) or parallel\(\.\.\.\) at column 1"),
        ("serial()", r"at column 8"),
        ("serial(99.9", r"expected ',' or '\)' at column 12"),
        ("serial(99.9 99)", r"expected ',' or '\)' at column 13"),
        ("max(99, 98)", r"unknown function 'max' at column 1"),
        ("db 99", r"expected '\(' or ':' at column 4"),
        ("db:serial(99)", r"expected a percentage at column 4"),
        ("99.9)", r"unexpected '\)' at column 5"),
        ("serial(99, 101)", r"101% at column 12 is above 100%"),
        ("serial(99; 98)", r"unexpected character ';' at column 10"),
        ("__import__(os)", r"unknown function '__import__'"),
        ("__import__('os')", r"unexpected character \"'\" at column 12"),
        ("-5", r"unexpected character '-' at column 1"),
    ],
)
def test_parse_errors_are_clear(text: str, message: str) -> None:
    with pytest.raises(CalcInputError, match=message):
        parse(text)


def test_parse_limits_length_and_depth() -> None:
    with pytest.raises(CalcInputError, match="longer than"):
        parse("9" * (MAX_EXPRESSION_CHARS + 1))
    deep = "serial(" * (MAX_DEPTH + 1) + "99" + ")" * (MAX_DEPTH + 1)
    with pytest.raises(CalcInputError, match="nests deeper"):
        parse(deep)
    ok = "serial(" * MAX_DEPTH + "99" + ")" * MAX_DEPTH
    assert availability(parse(ok)) == Fraction(99, 100)


def test_tokenize_reports_columns() -> None:
    tokens = tokenize("a:1%")
    assert [(t.kind, t.text, t.column) for t in tokens] == [
        ("ident", "a", 1),
        ("punct", ":", 2),
        ("number", "1", 3),
        ("punct", "%", 4),
        ("end", "", 5),
    ]


def test_to_text_is_canonical() -> None:
    node = parse("SERIAL( 99.90 ,parallel(db:99.5%, 99.5))")
    assert to_text(node) == "serial(99.9, parallel(db:99.5, 99.5))"
    assert parse(to_text(node)) == node


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Fraction(999, 1000), "0.999"),
        (Fraction(100), "100"),
        (Fraction(0), "0"),
        (Fraction(1, 3), "0.333333333333"),
        (Fraction(998975025, 10**9), "0.998975025"),
    ],
)
def test_decimal_text(value: Fraction, expected: str) -> None:
    assert decimal_text(value) == expected


def test_decimal_text_caps_places() -> None:
    assert decimal_text(Fraction(1, 2**20), max_places=10) == "0.0000009537"
    assert decimal_text(Fraction(-1, 4)) == "-0.25"


def test_serial_and_parallel_book_vectors() -> None:
    # Book Step 3, F3/F4 (test vectors 6-8).
    assert serial([0.999, 0.995]) == Fraction("0.994005")
    fallback = parallel([0.995, 0.9999])
    assert fallback == Fraction("0.9999995")
    assert serial([0.999, fallback]) == Fraction("0.9989995005")
    failover = parallel([0.995, 0.995])
    assert failover == Fraction("0.999975")
    assert serial([0.999, failover]) == Fraction("0.998975025")
    assert serial([]) == 1
    assert parallel([]) == 0


def test_availability_of_parsed_book_case() -> None:
    assert availability(parse("serial(99.9, parallel(99.5, 99.5))")) == Fraction("0.998975025")


def test_explain_shows_working() -> None:
    step = explain(parse("serial(app:99.9, parallel(99.5, 99.5))"))
    assert step.kind == "serial"
    assert step.availability_pct == pytest.approx(99.8975025)
    assert step.formula == "99.9% \u00d7 99.9975%"
    assert step.expression == "serial(app:99.9, parallel(99.5, 99.5))"
    first, second = step.children
    assert (first.kind, first.label, first.formula) == ("component", "app", "99.9%")
    assert second.formula == "1 \u2212 (1 \u2212 99.5%) \u00d7 (1 \u2212 99.5%)"
    assert second.availability_pct == pytest.approx(99.9975)
    assert [c.kind for c in second.children] == ["component", "component"]
