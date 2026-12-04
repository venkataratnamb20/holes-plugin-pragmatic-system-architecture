"""Unit tests for pragmatic_arch.core.rules."""

from __future__ import annotations

import dataclasses

import pytest

from pragmatic_arch.core.model import Finding, Location, Severity
from pragmatic_arch.core.rules import Rule, rule_table

SQLI = Rule(
    id="SEC-SQLI-001",
    category="sql-injection",
    severity=Severity.HIGH,
    step=8,
    message="SQL text is built from request data.",
    remedy="Pass values as query parameters.",
    scenario="An attacker appends OR 1=1 to read every row.",
    misconception="Escaping quotes by hand is enough.",
    needles=("execute(", "raw("),
)


def test_at_builds_a_complete_finding_and_redacts_evidence() -> None:
    finding = SQLI.at("app/db.py", 12, evidence="  execute(q) # password=hunter2hunter2  ")
    assert finding == Finding(
        rule_id="SEC-SQLI-001",
        category="sql-injection",
        severity=Severity.HIGH,
        message="SQL text is built from request data.",
        remedy="Pass values as query parameters.",
        step=8,
        location=Location("app/db.py", 12),
        evidence="execute(q) # password=hunt****",
        confidence="high",
        key="",
        added=False,
    )


def test_at_overrides_and_repo_level_findings() -> None:
    finding = SQLI.at(None, message="Custom.", severity=Severity.LOW, key="orders")
    assert finding.location is None
    assert (finding.message, finding.severity, finding.key) == ("Custom.", Severity.LOW, "orders")
    assert SQLI.at("").location is None
    assert SQLI.at("a.py").location == Location("a.py", None)


def test_added_and_confidence_flow_into_findings() -> None:
    rule = dataclasses.replace(SQLI, id="SEC-X", added=True, confidence="low")
    finding = rule.at("a.py", 1)
    assert finding.added is True
    assert finding.confidence == "low"


@pytest.mark.parametrize(
    ("field", "value", "fragment"),
    [
        ("id", "bad_id", "rule_id"),
        ("category", "nope", "category"),
        ("step", 11, "step"),
        ("confidence", "sure", "confidence"),
    ],
)
def test_rule_validates_vocabulary(field: str, value: object, fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        dataclasses.replace(SQLI, **{field: value})


def test_rule_coerces_string_severity_and_alias_category() -> None:
    rule = dataclasses.replace(SQLI, severity="medium", category="deployment-strategy")  # type: ignore[arg-type]
    assert rule.severity is Severity.MEDIUM
    assert rule.category == "release-strategy"


def test_needles_prefilter() -> None:
    assert SQLI.might_match("cursor.execute(sql)")
    assert not SQLI.might_match("print('hello')")
    assert dataclasses.replace(SQLI, needles=()).might_match("anything")


def test_rule_table_indexes_and_rejects_duplicates() -> None:
    other = dataclasses.replace(SQLI, id="SEC-XSS-001", category="xss")
    table = rule_table([SQLI, other])
    assert table["SEC-XSS-001"] is other
    with pytest.raises(ValueError, match="duplicate rule id SEC-SQLI-001"):
        rule_table([SQLI, SQLI])
