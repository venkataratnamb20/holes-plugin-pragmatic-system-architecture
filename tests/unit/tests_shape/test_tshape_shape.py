"""Unit tests for shape labels, recommendations, module judgements and coverage."""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.tests_shape.shape import (
    UNKNOWN,
    Mix,
    case_titles,
    composition,
    judge_module,
    process_coverage,
    recommended_shape,
    shape_of,
)
from pragmatic_arch.core.model import Severity


@pytest.mark.parametrize(
    ("mix", "label"),
    [
        ((0, 0, 0), "none"),
        ((5, 0, 0), "unit-only"),
        ((0, 5, 0), "integration-only"),
        ((0, 0, 5), "inverted"),
        ((1, 58, 61), "inverted"),
        ((3, 3, 3), "diamond"),
        ((0, 5, 3), "diamond"),
        ((38, 17, 2), "pyramid"),
        ((10, 4, 5), "pyramid"),
        ((10, 2, 9), "hourglass"),
        ((5, 0, 3), "hourglass"),
    ],
)
def test_composition(mix: tuple[int, int, int], label: str) -> None:
    assert composition(*mix) == label


def test_shape_of_requires_a_minimum_sample() -> None:
    assert shape_of(0, 0, 0) == "none"
    assert shape_of(0, 0, 2) == "insufficient-data"
    assert shape_of(38, 17, 2) == "pyramid"
    assert shape_of(3, 0, 0, min_cases=3) == "unit-only"


@pytest.mark.parametrize(
    ("kwargs", "shape"),
    [
        ({"target": "diamond", "legacy": True}, "diamond"),
        ({"target": "bogus", "legacy": True}, "inverted"),
        ({"complexities": ["crud", "crud"]}, "diamond"),
        ({"complexities": ["complex", "complicated"]}, "pyramid"),
        ({"complexities": ["crud", "complex", "unknown"]}, "per-module"),
        ({"complexities": ["unknown"], "api_centric": True}, "diamond"),
        ({"distributed": True}, "diamond"),
        ({}, "pyramid"),
    ],
)
def test_recommended_shape(kwargs: dict[str, object], shape: str) -> None:
    rec = recommended_shape(**kwargs)  # type: ignore[arg-type]
    assert rec.shape == shape
    assert rec.reason


@pytest.mark.parametrize(
    ("complexity", "mix", "verdict", "severity"),
    [
        (None, Mix(1, 50, 0), "unknown", None),
        ("crud", Mix(1, 2, 0), "unknown", None),
        ("crud", Mix(0, 0, 9), "mismatch", Severity.MEDIUM),
        ("crud", Mix(9, 0, 1), "mismatch", Severity.MEDIUM),
        ("crud", Mix(1, 9, 0), "match", None),
        ("crud", Mix(0, 9, 0), "match", None),
        ("crud", Mix(9, 3, 0), "acceptable", None),
        ("complex", Mix(1, 9, 0), "mismatch", Severity.MEDIUM),
        ("complicated", Mix(9, 0, 0), "mismatch", Severity.LOW),
        ("complex", Mix(4, 5, 0), "acceptable", None),
        ("complex", Mix(9, 4, 1), "match", None),
    ],
)
def test_judge_module(
    complexity: str | None, mix: Mix, verdict: str, severity: Severity | None
) -> None:
    judged = judge_module(complexity, mix)
    assert (judged.verdict, judged.severity) == (verdict, severity)
    assert bool(judged.problem) == (verdict == "mismatch")


def test_judge_module_unknown_constant() -> None:
    assert judge_module("weird", Mix(9, 9, 9)) is UNKNOWN


def test_case_titles_cover_frameworks() -> None:
    text = (
        "test('places an order', async () => {})\n"
        "def test_cancel_booking(): pass\n"
        "public async Task PaysInvoice() {}\n"
        "fun `ships parcel`() {}\n"
        "  Scenario: Customer pays\n"
    )
    assert case_titles(text) == (
        "places an order",
        "test_cancel_booking",
        "PaysInvoice",
        "ships parcel",
        " Customer pays",
    )


def test_process_coverage_matches_word_stems() -> None:
    result = process_coverage(
        ["Place an order", "Pay", "Write a review", "of the"],
        {"e2e/checkout.spec.ts": "placing orders end to end", "e2e/pay.spec.ts": "payment"},
    )
    assert result == {"covered": ["Place an order", "Pay"], "missing": ["Write a review", "of the"]}
