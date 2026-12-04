"""Rules as data: every finding is built from a :class:`Rule` through :meth:`Rule.at`.

Keeping rule metadata (category, severity, step, remedy, book scenario and the common
misconception) in one immutable record gives a single construction path for findings,
makes rule catalogues reviewable and lets reports mark plugin additions ("plugin
default") separately from the book's own guidance.

Examples:
    >>> rule = Rule("MOD-CYCLE", "cyclic-dependency", Severity.HIGH, 7,
    ...             "Modules depend on each other.", "Invert one dependency.")
    >>> rule.at("src/billing/api.py", 3, key="billing->catalog").location.line
    3
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from pragmatic_arch.core.model import (
    Confidence,
    Finding,
    Location,
    Severity,
    canonical_category,
    validate_rule_fields,
)
from pragmatic_arch.core.textutil import safe_evidence


@dataclass(frozen=True)
class Rule:
    """Static description of one detectable problem.

    Attributes:
        id: UPPER-KEBAB id with the analyzer prefix (SemVer-major surface).
        category: One of ``model.CATEGORIES``.
        severity: Default severity.
        step: Book step 1..8 (0 for the extra chapters).
        message: Default one-sentence description.
        remedy: Book-grounded fix in one to three sentences.
        confidence: How reliable a match is.
        scenario: Paraphrased attack or failure scenario (security rules).
        misconception: Paraphrased common misconception the book corrects.
        added: ``True`` when the rule or its threshold is a plugin addition.
        needles: Cheap substrings; the expensive check runs only after one is found.

    Raises:
        ValueError: On construction, for an invalid id, category, step or confidence.
    """

    id: str
    category: str
    severity: Severity
    step: int
    message: str
    remedy: str
    confidence: Confidence = "high"
    scenario: str = ""
    misconception: str = ""
    added: bool = False
    needles: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate vocabularies; coerce a string severity and retired categories.

        Raises:
            ValueError: If any field is outside its vocabulary.
        """
        if not isinstance(self.severity, Severity):
            object.__setattr__(self, "severity", Severity(self.severity))
        object.__setattr__(self, "category", canonical_category(self.category))
        validate_rule_fields(self.id, self.category, self.step, self.confidence)

    def at(  # noqa: PLR0913 - signature fixed by SPEC v1.1 section B
        self,
        path: str | None,
        line: int | None = None,
        *,
        evidence: str = "",
        key: str = "",
        message: str | None = None,
        severity: Severity | None = None,
    ) -> Finding:
        """Create a finding of this rule (evidence is redacted and capped).

        Args:
            path: Repository-relative POSIX path, or ``None``/``""`` for repo-level
                findings.
            line: 1-based line, if known.
            evidence: Raw snippet; secrets are masked here.
            key: Disambiguator for several findings of this rule in one file.
            message: Specific message replacing the default one.
            severity: Severity replacing the default one.

        Returns:
            The finding.
        """
        return Finding(
            rule_id=self.id,
            category=self.category,
            severity=severity or self.severity,
            message=message or self.message,
            remedy=self.remedy,
            step=self.step,
            location=Location(path, line) if path else None,
            evidence=safe_evidence(evidence) if evidence else "",
            confidence=self.confidence,
            key=key,
            added=self.added,
        )

    def might_match(self, text: str) -> bool:
        """Cheap prefilter: does the text contain any needle (or are there none)?

        Args:
            text: File content or line.

        Returns:
            ``True`` when the full check should run.
        """
        return not self.needles or any(needle in text for needle in self.needles)


def rule_table(rules: Iterable[Rule]) -> Mapping[str, Rule]:
    """Index rules by id, rejecting duplicates.

    Args:
        rules: Rules of one or more analyzers.

    Returns:
        Read-only mapping from rule id to rule.

    Raises:
        ValueError: When two rules share an id.
    """
    table: dict[str, Rule] = {}
    for rule in rules:
        if rule.id in table:
            raise ValueError(f"duplicate rule id {rule.id}")
        table[rule.id] = rule
    return MappingProxyType(table)
