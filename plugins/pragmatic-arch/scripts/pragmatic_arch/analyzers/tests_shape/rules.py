"""Rule catalogue of the ``tests_shape`` analyzer (Book Step 6: Focus on testing).

Rules are data (Registry pattern): every finding of the analyzer and of :func:`pitfalls`
is built through one of these records with :meth:`~pragmatic_arch.core.rules.Rule.at`.
Remedies paraphrase the book's guidance; ``added=True`` marks rules whose thresholds are
plugin defaults rather than book numbers (the book gives only relative orderings).
"""

from __future__ import annotations

from pragmatic_arch.core.model import Severity
from pragmatic_arch.core.rules import Rule

STEP = 6
"""Book step every rule of this analyzer belongs to."""

TST_NONE = Rule(
    "TST-NONE",
    "missing-tests",
    Severity.HIGH,
    STEP,
    "No automated tests were found.",
    "Make tests part of every change (shift-left): cover business rules with unit tests "
    "and key processes with integration tests through their entry points, and run both "
    "in CI on every push.",
)

TST_INVERTED = Rule(
    "TST-INVERTED",
    "inverted-test-pyramid",
    Severity.MEDIUM,
    STEP,
    "End-to-end tests outnumber the other test types (inverted pyramid).",
    "Outside legacy code, rebuild the unit and integration layers and keep E2E to smoke "
    "tests of business-critical processes. In legacy code an E2E safety net is acceptable "
    "while refactoring, but plan the move toward a pyramid or diamond.",
)

TST_SHAPE_MISMATCH = Rule(
    "TST-SHAPE-MISMATCH",
    "test-shape-mismatch",
    Severity.LOW,
    STEP,
    "The test shape does not fit the code's complexity.",
    "CRUD and API-centric code suits a diamond (integration tests dominate, thin unit "
    "layer); complicated or complex modules need unit tests comparable to or above "
    "integration tests; E2E stays a few smoke tests of critical processes.",
    confidence="medium",
    added=True,
)

TST_FAKE_INFRA = Rule(
    "TST-FAKE-INFRA",
    "fake-infrastructure-in-tests",
    Severity.MEDIUM,
    STEP,
    "An integration test runs against a fake or in-memory stand-in for real infrastructure.",
    "Run integration tests against the same database and broker technology as production, "
    "ideally in throwaway containers (Testcontainers); keep fakes for unit tests.",
)

TST_FLAKY_MARKER = Rule(
    "TST-FLAKY-MARKER",
    "flaky-test-marker",
    Severity.LOW,
    STEP,
    "A retry, skip or ordering marker hides non-deterministic or order-dependent tests.",
    "Remove the cause instead of re-running: isolate test data, let each test set up its "
    "own state, repair or delete skipped tests, and cut flaky E2E tests down to the "
    "business-critical processes.",
)

RULES: tuple[Rule, ...] = (
    TST_NONE,
    TST_INVERTED,
    TST_SHAPE_MISMATCH,
    TST_FAKE_INFRA,
    TST_FLAKY_MARKER,
)
"""Every rule the analyzer can report, in documentation order."""
