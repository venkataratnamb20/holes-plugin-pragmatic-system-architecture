"""Fixtures shared by the stage unit tests: ``make_report`` and ``make_finding`` builders."""

from __future__ import annotations

from collections.abc import Callable, Mapping

import pytest

from pragmatic_arch.core.model import AnalyzerResult, Finding, Location, Report, Severity

CATEGORY = {
    "DEP-OVERENGINEERING": "over-engineering",
    "DEP-DISTRIBUTED-MONOLITH": "distributed-monolith",
    "DEP-SYNC-CHAIN": "sync-call-chain",
    "MOD-SELF-HTTP": "sync-call-chain",
    "MOD-INTERNAL-IMPORT": "boundary-violation",
    "MOD-UNDECLARED-DEP": "undeclared-dependency",
    "MOD-GOD-MODULE": "god-module",
    "MOD-CYCLE": "cyclic-dependency",
    "HIS-COCHANGE": "change-coupling",
    "HIS-SILO": "knowledge-silo",
    "HIS-HOTSPOT": "hotspot",
    "MSG-DUAL-WRITE": "missing-outbox",
    "MSG-NO-IDEMPOTENCY": "missing-idempotency",
    "DOM-COMPLEX-METHOD": "tech-debt",
    "DOM-ANEMIC": "anemic-domain-model",
    "DOM-MULTI-AGGREGATE-TX": "anemic-domain-model",
    "TST-NONE": "missing-tests",
    "TST-INVERTED": "inverted-test-pyramid",
    "HIS-CADENCE": "release-cadence",
    "REL-NO-CI": "no-ci",
    "HOL-NO-ADR": "no-adr",
}


def finding(rule: str, path: str | None = None, *, key: str = "") -> Finding:
    """Build a finding of a known rule.

    Args:
        rule: Rule id (see ``CATEGORY``).
        path: Optional location path.
        key: Optional key.

    Returns:
        The finding.
    """
    return Finding(
        rule,
        CATEGORY[rule],
        Severity.MEDIUM,
        "message",
        "remedy",
        7,
        Location(path) if path else None,
        key=key,
    )


def report(
    metrics: Mapping[str, Mapping[str, object]] | None = None,
    findings: tuple[Finding, ...] = (),
    *,
    root: str = "/nonexistent-root",
) -> Report:
    """Build a report from per-analyzer metrics plus findings (under ``holism``).

    Args:
        metrics: Analyzer → metrics.
        findings: Findings attached to an extra result.
        root: Report root.

    Returns:
        The report.
    """
    results = [AnalyzerResult(name, (), m) for name, m in (metrics or {}).items()]
    results.append(AnalyzerResult("misc", findings, {}))
    return Report(
        root=root,
        generated_at="2026-01-15T12:00:00+00:00",
        version="0.1.0",
        results=tuple(results),
    )


@pytest.fixture
def make_finding() -> Callable[..., Finding]:
    """Return the :func:`finding` builder."""
    return finding


@pytest.fixture
def make_report() -> Callable[..., Report]:
    """Return the :func:`report` builder."""
    return report
