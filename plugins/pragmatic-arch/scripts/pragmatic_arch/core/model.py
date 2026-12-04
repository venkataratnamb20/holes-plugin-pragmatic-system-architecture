"""Immutable value objects shared by analyzers, the review pipeline, hooks and renderers.

Every analyzer returns an :class:`AnalyzerResult` holding :class:`Finding` objects; the
review Facade aggregates them into a :class:`Report`. All types are frozen dataclasses so
they can be shared freely between pure functions.

Examples:
    >>> f = Finding(
    ...     rule_id="MOD-CYCLE",
    ...     category="cyclic-dependency",
    ...     severity=Severity.HIGH,
    ...     message="Modules a and b import each other.",
    ...     remedy="Invert one dependency through a public contract or an event.",
    ...     step=7,
    ...     location=Location("src/a/api.py", 3),
    ... )
    >>> f.severity.rank
    3
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum


class Severity(str, Enum):
    """How urgently a finding deserves attention.

    Being a ``str`` enum, members compare equal to their lowercase values and serialise
    to plain JSON strings.
    """

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        """Return a sortable rank (``HIGH`` = 3 ... ``INFO`` = 0).

        Returns:
            The numeric rank of the severity; larger means more severe.
        """
        return _SEVERITY_RANK[self]


_SEVERITY_RANK: Mapping[Severity, int] = {
    Severity.HIGH: 3,
    Severity.MEDIUM: 2,
    Severity.LOW: 1,
    Severity.INFO: 0,
}

CATEGORIES: frozenset[str] = frozenset(
    {
        # structure / deployment (Steps 2, 4, 7)
        "boundary-violation",
        "cyclic-dependency",
        "undeclared-dependency",
        "shared-database",
        "distributed-monolith",
        "sync-call-chain",
        "missing-outbox",
        "missing-dlq",
        "over-engineering",
        "anemic-domain-model",
        "god-module",
        # release (Step 5)
        "no-ci",
        "breaking-migration",
        "long-lived-branch",
        "release-cadence",
        "stale-feature-flag",
        "deployment-strategy",
        # testing (Step 6)
        "missing-tests",
        "inverted-test-pyramid",
        "test-shape-mismatch",
        "fake-infrastructure-in-tests",
        "flaky-test-marker",
        # evolution / process (Step 7, Extra 1)
        "no-adr",
        "adr-format",
        "hotspot",
        "knowledge-silo",
        "tech-debt",
        # security (Step 8)
        "idor",
        "dos-exposure",
        "unnecessary-public-endpoint",
        "path-traversal",
        "unencrypted-sensitive-data",
        "sensitive-data-in-logs",
        "supply-chain",
        "xss",
        "sql-injection",
        "infra-misconfiguration",
        "exposed-secret",
        # meta
        "holism-gap",
        "config",
    }
)
"""Closed vocabulary of finding categories; :class:`Finding` rejects anything else."""

CONFIDENCES: frozenset[str] = frozenset({"high", "medium", "low"})
"""Allowed values of :attr:`Finding.confidence`."""

STEP_TITLES: Mapping[int, str] = {
    0: "Extras: metrics, practices and katas",
    1: "Understand architecture",
    2: "Discover the business domain",
    3: "Recognise the environment",
    4: "Choose deployment strategy",
    5: "Define release strategy",
    6: "Focus on testing",
    7: "Evolve your architecture",
    8: "Don't forget about security",
}
"""Short theme of each book step (0 = the book's extra chapters)."""

_RULE_ID = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
_CONFIDENCE_RANK: Mapping[str, int] = {"high": 2, "medium": 1, "low": 0}
_MAX_STEP = 8


@dataclass(frozen=True)
class Location:
    """Where a finding points to.

    Attributes:
        path: POSIX path relative to the repository root.
        line: 1-based line number, or ``None`` for file-level findings.
    """

    path: str
    line: int | None = None


@dataclass(frozen=True)
class Finding:
    """One evidence-backed observation produced by an analyzer or hook.

    Attributes:
        rule_id: UPPER-KEBAB identifier with an analyzer prefix (``MOD-``, ``SEC-`` ...).
        category: One of :data:`CATEGORIES`.
        severity: How urgent the finding is.
        message: One specific sentence describing the problem.
        remedy: One to three sentences with the book-grounded fix.
        step: Book step 1..8, or 0 for the extra chapters.
        location: Optional file/line the finding points to.
        evidence: Short snippet; secrets must already be redacted.
        confidence: ``high``, ``medium`` or ``low``.

    Raises:
        ValueError: On construction, if any field is outside its allowed vocabulary.
    """

    rule_id: str
    category: str
    severity: Severity
    message: str
    remedy: str
    step: int
    location: Location | None = None
    evidence: str = ""
    confidence: str = "high"

    def __post_init__(self) -> None:
        """Validate the closed vocabularies and coerce a plain-string severity.

        Raises:
            ValueError: If rule_id, category, step, confidence or severity is invalid.
        """
        if not isinstance(self.severity, Severity):
            object.__setattr__(self, "severity", Severity(self.severity))
        if not _RULE_ID.match(self.rule_id):
            raise ValueError(f"rule_id {self.rule_id!r} must be UPPER-KEBAB with a prefix")
        if self.category not in CATEGORIES:
            raise ValueError(f"category {self.category!r} is not in CATEGORIES")
        if not 0 <= self.step <= _MAX_STEP:
            raise ValueError(f"step {self.step!r} must be between 0 and {_MAX_STEP}")
        if self.confidence not in CONFIDENCES:
            raise ValueError(f"confidence {self.confidence!r} must be one of {sorted(CONFIDENCES)}")

    def fingerprint(self) -> str:
        """Return a stable, line-independent identity for baselines.

        The hash covers the rule id, the path and the whitespace-normalised evidence, so
        a finding keeps its fingerprint when unrelated edits shift it to another line.

        Returns:
            A 40-character hexadecimal SHA-1 digest.
        """
        path = self.location.path if self.location else ""
        evidence = " ".join(self.evidence.split())
        payload = f"{self.rule_id}|{path}|{evidence}".encode()
        return hashlib.sha1(payload, usedforsecurity=False).hexdigest()


@dataclass(frozen=True)
class AnalyzerResult:
    """Everything one analyzer produced for one repository snapshot.

    Attributes:
        analyzer: Analyzer name (the module name under ``pragmatic_arch.analyzers``).
        findings: Findings in deterministic order.
        metrics: JSON-serialisable metrics (keys documented in SPEC section 4.5).
        errors: Non-fatal problems such as unparseable files or a missing git binary.
    """

    analyzer: str
    findings: tuple[Finding, ...]
    metrics: Mapping[str, object]
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class Report:
    """Aggregated output of a review or scan.

    Attributes:
        root: Absolute POSIX path of the reviewed repository.
        generated_at: ISO-8601 timestamp taken from the injected clock.
        version: pragmatic-arch version that produced the report.
        results: One result per analyzer, in execution order.
        stage: Evolution-stage assessment as a plain mapping, when available.
        journey: Eight-step journey status as a plain mapping, when available.
        suppressed: Number of findings dropped by suppressions and baselines.
    """

    root: str
    generated_at: str
    version: str
    results: tuple[AnalyzerResult, ...]
    stage: Mapping[str, object] | None = None
    journey: Mapping[str, object] | None = None
    suppressed: int = 0

    @property
    def findings(self) -> tuple[Finding, ...]:
        """Return every finding across all analyzer results, in result order.

        Returns:
            The flattened findings.
        """
        return tuple(f for result in self.results for f in result.findings)

    @property
    def errors(self) -> tuple[str, ...]:
        """Return every analyzer error prefixed with the analyzer name.

        Returns:
            Messages such as ``"history: git is not available"``.
        """
        return tuple(f"{r.analyzer}: {e}" for r in self.results for e in r.errors)

    def result(self, analyzer: str) -> AnalyzerResult | None:
        """Look up the result of one analyzer.

        Args:
            analyzer: Analyzer name.

        Returns:
            The matching result, or ``None`` when that analyzer did not run.
        """
        return next((r for r in self.results if r.analyzer == analyzer), None)

    def metrics(self, analyzer: str) -> Mapping[str, object]:
        """Return the metrics of one analyzer (empty when it did not run).

        Args:
            analyzer: Analyzer name.

        Returns:
            The analyzer's metrics mapping.
        """
        found = self.result(analyzer)
        return found.metrics if found else {}


def finding_sort_key(finding: Finding) -> tuple[str, int, str]:
    """Deterministic analyzer ordering key: path, then line, then rule id.

    Args:
        finding: The finding to key.

    Returns:
        A tuple usable with :func:`sorted`; file-level findings sort before line ones.
    """
    location = finding.location
    path = location.path if location else ""
    line = location.line if location and location.line is not None else 0
    return (path, line, finding.rule_id)


def priority_key(finding: Finding) -> tuple[int, int, str, int, str]:
    """Triage ordering key: most severe and most confident first.

    Args:
        finding: The finding to key.

    Returns:
        A tuple usable with :func:`sorted`.
    """
    path, line, rule_id = finding_sort_key(finding)
    return (
        -finding.severity.rank,
        -_CONFIDENCE_RANK[finding.confidence],
        path,
        line,
        rule_id,
    )


def sort_findings(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    """Sort findings with :func:`finding_sort_key`.

    Args:
        findings: Findings in any order.

    Returns:
        A new tuple in deterministic order.
    """
    return tuple(sorted(findings, key=finding_sort_key))


def severity_at_least(severity: Severity, threshold: Severity) -> bool:
    """Tell whether ``severity`` is at or above ``threshold``.

    Args:
        severity: Severity to test.
        threshold: Minimum severity.

    Returns:
        ``True`` when ``severity`` is as severe as or more severe than ``threshold``.
    """
    return severity.rank >= threshold.rank


def severity_counts(findings: Iterable[Finding]) -> dict[str, int]:
    """Tally findings per severity, always including every level.

    Args:
        findings: Findings to tally.

    Returns:
        Mapping from severity value to count, ordered from high to info.
    """
    counts = {s.value: 0 for s in Severity}
    for finding in findings:
        counts[finding.severity.value] += 1
    return counts
