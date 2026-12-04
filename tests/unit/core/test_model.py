"""Unit tests for pragmatic_arch.core.model."""

from __future__ import annotations

import dataclasses

import pytest

from pragmatic_arch.core.model import (
    CATEGORIES,
    CONFIDENCES,
    SEVERITY_RANK,
    STEP_TITLES,
    AnalyzerResult,
    Finding,
    Location,
    Report,
    Severity,
    at_least,
    canonical_category,
    finding_sort_key,
    priority_key,
    severity_at_least,
    severity_counts,
    sort_findings,
)


def _finding(**overrides: object) -> Finding:
    base: dict[str, object] = {
        "rule_id": "MOD-CYCLE",
        "category": "cyclic-dependency",
        "severity": Severity.HIGH,
        "message": "Modules a and b depend on each other.",
        "remedy": "Break the cycle with an event or a public contract.",
        "step": 7,
        "location": Location("src/a.py", 3),
        "evidence": "import b",
    }
    base.update(overrides)
    return Finding(**base)  # type: ignore[arg-type]


def test_severity_values_are_lowercase_strings() -> None:
    assert [s.value for s in Severity] == ["high", "medium", "low", "info"]
    assert Severity("high") is Severity.HIGH
    assert Severity.HIGH == "high"


def test_severity_rank_orders_high_above_info() -> None:
    assert Severity.HIGH.rank > Severity.MEDIUM.rank > Severity.LOW.rank > Severity.INFO.rank


def test_categories_contain_every_spec_category() -> None:
    expected = {
        "boundary-violation",
        "cyclic-dependency",
        "exposed-secret",
        "holism-gap",
        "config",
        "missing-dlq",
        "stale-feature-flag",
    }
    assert expected <= CATEGORIES
    assert isinstance(CATEGORIES, frozenset)
    assert len(CATEGORIES) == 45
    assert {
        "release-strategy",
        "missing-idempotency",
        "change-coupling",
        "password-storage",
        "security-other",
    } <= CATEGORIES
    assert "deployment-strategy" not in CATEGORIES


def test_domain_discovery_category_files_workshop_lint_findings() -> None:
    # Book Step 2: Event Storming boards and domain stories are discovery artifacts, not
    # configuration; their lint findings get their own category.
    assert "domain-discovery" in CATEGORIES
    finding = _finding(rule_id="ES-NOT-PAST-TENSE", category="domain-discovery", step=2)
    assert finding.category == "domain-discovery"


def test_step_titles_cover_steps_zero_to_eight() -> None:
    assert sorted(STEP_TITLES) == list(range(9))


def test_confidences() -> None:
    assert frozenset({"high", "medium", "low"}) == CONFIDENCES


def test_finding_is_frozen() -> None:
    finding = _finding()
    with pytest.raises(dataclasses.FrozenInstanceError):
        finding.message = "x"  # type: ignore[misc]


def test_finding_coerces_string_severity() -> None:
    finding = _finding(severity="medium")
    assert finding.severity is Severity.MEDIUM


@pytest.mark.parametrize(
    ("field", "value", "fragment"),
    [
        ("category", "made-up", "category"),
        ("step", 9, "step"),
        ("step", -1, "step"),
        ("confidence", "certain", "confidence"),
        ("rule_id", "mod_cycle", "rule_id"),
        ("rule_id", "MOD", "rule_id"),
        ("severity", "critical", "critical"),
    ],
)
def test_finding_rejects_invalid_values(field: str, value: object, fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        _finding(**{field: value})


def test_fingerprint_is_line_independent() -> None:
    first = _finding(location=Location("src/a.py", 3))
    second = _finding(location=Location("src/a.py", 300), message="Different wording.")
    assert first.fingerprint() == second.fingerprint()
    assert len(first.fingerprint()) == 40


def test_fingerprint_normalises_whitespace_in_evidence() -> None:
    first = _finding(evidence="import   b")
    second = _finding(evidence="  import b\n")
    assert first.fingerprint() == second.fingerprint()


def test_fingerprint_differs_by_rule_path_and_evidence() -> None:
    base = _finding()
    assert base.fingerprint() != _finding(rule_id="MOD-OTHER").fingerprint()
    assert base.fingerprint() != _finding(location=Location("src/b.py", 3)).fingerprint()
    assert base.fingerprint() != _finding(evidence="import c").fingerprint()


def test_fingerprint_without_location() -> None:
    assert _finding(location=None).fingerprint() != _finding().fingerprint()


def test_finding_sort_key_orders_by_path_line_rule() -> None:
    items = [
        _finding(location=Location("b.py", 1)),
        _finding(location=Location("a.py", 9), rule_id="MOD-Z"),
        _finding(location=Location("a.py", 9), rule_id="MOD-A"),
        _finding(location=Location("a.py", None)),
        _finding(location=None),
    ]
    ordered = sorted(items, key=finding_sort_key)
    keys = [(f.location.path if f.location else "", f.rule_id) for f in ordered]
    assert keys == [
        ("", "MOD-CYCLE"),
        ("a.py", "MOD-CYCLE"),
        ("a.py", "MOD-A"),
        ("a.py", "MOD-Z"),
        ("b.py", "MOD-CYCLE"),
    ]
    assert sort_findings(items) == tuple(ordered)


def test_priority_key_puts_high_confidence_high_severity_first() -> None:
    low = _finding(severity=Severity.LOW)
    high_low_conf = _finding(confidence="low")
    high = _finding()
    assert sorted([low, high_low_conf, high], key=priority_key) == [high, high_low_conf, low]


def test_severity_at_least() -> None:
    assert severity_at_least(Severity.HIGH, Severity.MEDIUM)
    assert severity_at_least(Severity.MEDIUM, Severity.MEDIUM)
    assert not severity_at_least(Severity.LOW, Severity.MEDIUM)


def test_severity_counts_includes_every_level() -> None:
    counts = severity_counts([_finding(), _finding(severity=Severity.INFO)])
    assert counts == {"high": 1, "medium": 0, "low": 0, "info": 1}


def test_report_flattens_findings_and_errors() -> None:
    first = AnalyzerResult("modules", (_finding(),), {"module_count": 2})
    second = AnalyzerResult("history", (), {}, ("git missing",))
    report = Report("/repo", "2026-01-01T00:00:00+00:00", "0.1.0", (first, second))
    assert report.findings == (first.findings[0],)
    assert report.errors == ("history: git missing",)
    assert report.result("modules") is first
    assert report.result("nope") is None
    assert report.metrics("modules") == {"module_count": 2}
    assert report.metrics("nope") == {}
    assert report.stage is None
    assert report.journey is None
    assert report.suppressed == 0


def test_fingerprint_uses_key_to_separate_findings_in_one_file() -> None:
    first = _finding(evidence="", key="orders")
    second = _finding(evidence="", key="invoices")
    assert first.fingerprint() != second.fingerprint()
    assert (
        first.fingerprint()
        == _finding(evidence="", key="orders", location=Location("src/a.py", 99)).fingerprint()
    )


def test_fingerprint_ignores_crlf_and_is_pinned() -> None:
    crlf = _finding(evidence="import b\r\n  # x")
    lf = _finding(evidence="import b\n# x")
    assert crlf.fingerprint() == lf.fingerprint()
    # Pinned: the algorithm is a SemVer-major surface (sha1 of rule|path|key|evidence).
    import hashlib

    expected = hashlib.sha1(b"MOD-CYCLE|src/a.py||import b", usedforsecurity=False).hexdigest()
    assert _finding().fingerprint() == expected


def test_retired_category_alias_is_mapped() -> None:
    assert canonical_category("deployment-strategy") == "release-strategy"
    assert canonical_category("xss") == "xss"
    assert _finding(category="deployment-strategy").category == "release-strategy"


def test_finding_defaults_for_new_fields() -> None:
    finding = _finding()
    assert (finding.key, finding.added) == ("", False)


def test_at_least_accepts_enums_and_values() -> None:
    assert at_least("high", Severity.LOW)
    assert not at_least(Severity.INFO, "low")
    assert SEVERITY_RANK[Severity.MEDIUM] == 2
