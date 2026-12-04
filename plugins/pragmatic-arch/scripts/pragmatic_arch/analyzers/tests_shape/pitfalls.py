r"""Test pitfalls found in a single file: flaky-test markers and fake infrastructure.

Book Step 6 diary lessons: flaky E2E suites end in rerun loops and distrust, tests that
rely on each other's order break randomly, and integration tests must use the real
database and broker technology. :func:`pitfalls` is pure and fast so the PostToolUse
hook can call it on every edited file; the analyzer calls it with the production
database technologies it found, which lets it judge in-memory SQLite/H2 too.

Examples:
    >>> text = "@pytest.mark.flaky\ndef test_a(): pass\n"
    >>> [f.rule_id for f in pitfalls("tests/test_a.py", text)]
    ['TST-FLAKY-MARKER']
"""

from __future__ import annotations

from collections.abc import Iterable

from pragmatic_arch.core.model import Finding, finding_sort_key
from pragmatic_arch.core.textutil import evidence_at, line_index

from .classify import classify, family_of
from .rules import TST_FAKE_INFRA, TST_FLAKY_MARKER
from .signals import (
    FAKE_TECHS,
    FLAKY_MARKERS,
    INTEGRATION,
    NOT_A_TEST,
    RELATIONAL,
    RUNNER_CONFIG,
    FakeTech,
)

_MESSAGES = {
    "retry": "Failing tests are re-run automatically ({n} marker(s)), which hides "
    "non-deterministic failures.",
    "order": "Tests depend on execution order ({n} marker(s)); each test should set up "
    "its own state.",
    "skip": "{n} test(s) are skipped unconditionally; skipped tests accumulate and erode "
    "trust in the suite.",
}


def flaky_findings(path: str, text: str, family: str) -> tuple[Finding, ...]:
    """Report retry, ordering and skip markers, one finding per kind and file.

    The registry holds one row per (kind, family), so each row yields at most one
    finding: at the first occurrence, with the occurrence count in the message.

    Args:
        path: Repository-relative path.
        text: File content.
        family: Language family of a test file, or ``config`` for runner configuration.

    Returns:
        Findings in registry order.
    """
    findings = []
    to_line = line_index(text)
    for marker in FLAKY_MARKERS:
        if family not in marker.families:
            continue
        matches = [m.start() for m in marker.pattern.finditer(text)]
        if not matches:
            continue
        line = to_line(matches[0])
        findings.append(
            TST_FLAKY_MARKER.at(
                path,
                line,
                evidence=evidence_at(text, line),
                key=marker.kind,
                message=_MESSAGES[marker.kind].format(n=len(matches)),
                severity=marker.severity,
            )
        )
    return tuple(findings)


def _fake_applies(tech: FakeTech, prod_dbs: frozenset[str] | None) -> str | None:
    """Decide whether a stand-in is a fake for this project, and against what.

    Args:
        tech: The stand-in technology.
        prod_dbs: Production database technologies, or ``None`` when unknown (hooks).

    Returns:
        Text naming what it replaces, or ``None`` when it is not a finding.
    """
    if not tech.conditional:
        return "the real service"
    if prod_dbs is None:
        return None  # in-memory SQLite/H2 is the real engine unless production differs
    real = sorted(prod_dbs & RELATIONAL)
    return f"production {'/'.join(real)}" if real else None


def fake_findings(
    path: str, text: str, family: str, prod_dbs: frozenset[str] | None
) -> tuple[Finding, ...]:
    """Report in-memory or mocked infrastructure in an integration test.

    Args:
        path: Repository-relative path of an integration test.
        text: File content.
        family: Language family.
        prod_dbs: Production database technologies (``None`` when unknown).

    Returns:
        One finding per stand-in technology.
    """
    findings = []
    to_line = line_index(text)
    for tech in FAKE_TECHS:
        if tech.families and family not in tech.families:
            continue
        match = tech.pattern.search(text)
        target = _fake_applies(tech, prod_dbs) if match else None
        if match is None or target is None:
            continue
        line = to_line(match.start())
        findings.append(
            TST_FAKE_INFRA.at(
                path,
                line,
                evidence=evidence_at(text, line),
                key=tech.name,
                message=f"Integration test uses {tech.name} instead of {target}.",
                severity=tech.severity,
            )
        )
    return tuple(findings)


def _sorted(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    """Sort findings deterministically.

    Args:
        findings: Findings.

    Returns:
        Findings ordered by path, line and rule id.
    """
    return tuple(sorted(findings, key=finding_sort_key))


def pitfalls(
    path: str,
    text: str,
    *,
    prod_dbs: frozenset[str] | None = None,
    label: str | None = None,
) -> tuple[Finding, ...]:
    """Find test pitfalls in one file (hook helper; pure and fast).

    Covers retries (``@flaky``, ``--reruns``, Playwright/Cypress ``retries``), ordering
    annotations, unconditional skips, and in-memory or mocked infrastructure inside
    integration tests. Test-runner configuration files are checked for retry settings.

    Args:
        path: Repository-relative POSIX path.
        text: File content.
        prod_dbs: Production database technologies; when ``None`` (hooks), in-memory
            SQLite/H2 are not judged because they may be the production engine.
        label: Known classification (skips re-classifying).

    Returns:
        Findings sorted by line; empty for files that are neither tests nor runner
        configuration.
    """
    found: list[Finding] = []
    if RUNNER_CONFIG.search(path):
        found.extend(flaky_findings(path, text, "config"))
    family = family_of(path)
    if family is None:
        return _sorted(found)
    kind = label or classify(path, text).label
    if kind == NOT_A_TEST:
        return _sorted(found)
    found.extend(flaky_findings(path, text, family))
    if kind == INTEGRATION:
        found.extend(fake_findings(path, text, family, prod_dbs))
    return _sorted(found)
