"""Unit tests for pragmatic_arch.decide.common."""

from __future__ import annotations

import pytest

from pragmatic_arch.decide.common import (
    Reason,
    Threshold,
    format_duration,
    majority,
    score_and_evidence,
)


@pytest.mark.parametrize(
    ("competent", "members", "expected"),
    [(4, 5, True), (3, 5, True), (2, 5, False), (2, 4, False), (3, 4, True), (0, 1, False)],
)
def test_majority_rule_matches_step3_competency_matrix(
    competent: int, members: int, expected: bool
) -> None:
    assert majority(competent, members) is expected


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "0s"),
        (0.4, "0.4s"),
        (86.4, "1m 26.4s"),
        (31_536, "8h 45m 36s"),
        (157_680, "1d 19h 48m"),
        (3600, "1h"),
        (90061, "1d 1h 1m 1s"),
    ],
)
def test_format_duration(seconds: float, text: str) -> None:
    assert format_duration(seconds) == text


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (2, (2, "")),
        ({"score": 1, "evidence": " churn "}, (1, "churn")),
        ({"score": 0}, (0, "")),
        (True, (1, "")),
        ({"pass": False, "evidence": "x"}, (0, "x")),
        (None, (0, "")),
        ("2", (0, "")),
    ],
)
def test_score_and_evidence_accepts_both_answer_forms(
    value: object, expected: tuple[int, str]
) -> None:
    assert score_and_evidence(value) == expected


def test_value_objects_are_frozen_and_validate_source() -> None:
    reason = Reason("x")
    assert reason.source == "book"
    with pytest.raises(ValueError, match="source"):
        Reason("x", "folklore")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="source"):
        Threshold("t", "d", "1", "rumour")  # type: ignore[arg-type]
    assert Threshold("t", "d", "1", "plugin-default").source == "plugin-default"
