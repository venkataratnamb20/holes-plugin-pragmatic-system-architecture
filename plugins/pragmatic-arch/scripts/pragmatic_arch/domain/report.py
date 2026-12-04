"""Shared result type and renderers for the workshop linters (boards and stories).

Examples:
    >>> report = LintReport("board", "b.board.md", {"lanes": ["A"]}, ())
    >>> report_text(report).splitlines()[0]
    'Event Storming board b.board.md: lanes: A'
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from pragmatic_arch.core.model import Finding
from pragmatic_arch.core.render import (
    METHOD_CREDIT,
    finding_to_dict,
    findings_markdown,
    findings_text,
)
from pragmatic_arch.domain.coverage import Coverage, coverage_markdown, coverage_to_dict

TITLES: Mapping[str, str] = {"board": "Event Storming board", "story": "Domain story"}
"""Display name per artifact kind."""


@dataclass(frozen=True)
class LintReport:
    """Outcome of linting one workshop artifact.

    Attributes:
        kind: ``board`` or ``story``.
        path: Path as given to the linter.
        summary: JSON-compatible facts (level, counts, lanes or groups ...).
        findings: Findings, most severe first.
        coverage: Discovery coverage, when a process list was available.
    """

    kind: str
    path: str
    summary: Mapping[str, object]
    findings: tuple[Finding, ...]
    coverage: Coverage | None = None


def _value(value: object) -> str:
    """Format a summary value compactly.

    Args:
        value: Scalar, list or mapping.

    Returns:
        Display text.
    """
    if isinstance(value, Mapping):
        return ", ".join(f"{k} {v}" for k, v in value.items()) or "none"
    if isinstance(value, (list, tuple)):
        return ", ".join(map(str, value)) or "none"
    return "unknown" if value is None else str(value)


def summary_line(report: LintReport) -> str:
    """Render the summary as one line.

    Args:
        report: Lint report.

    Returns:
        ``key: value; key: value`` text.
    """
    return "; ".join(f"{key.replace('_', ' ')}: {_value(v)}" for key, v in report.summary.items())


def report_to_dict(report: LintReport) -> dict[str, object]:
    """Convert a report into the JSON result of ``pa board lint``.

    Args:
        report: Lint report.

    Returns:
        ``{"kind", "path", "summary", "coverage", "findings"}``.
    """
    return {
        "kind": report.kind,
        "path": report.path,
        "summary": dict(report.summary),
        "coverage": coverage_to_dict(report.coverage) if report.coverage else None,
        "findings": [finding_to_dict(f) for f in report.findings],
    }


def report_markdown(report: LintReport) -> str:
    """Render a report as Markdown (summary, findings, coverage, credit).

    Args:
        report: Lint report.

    Returns:
        Markdown ending with a newline.
    """
    lines = [f"# {TITLES[report.kind]} lint: `{report.path or '-'}`", ""]
    lines += [f"- **{k.replace('_', ' ')}**: {_value(v)}" for k, v in report.summary.items()]
    lines += ["", "## Findings", "", findings_markdown(report.findings).rstrip("\n")]
    if report.coverage is not None:
        lines += ["", coverage_markdown(report.coverage).rstrip("\n")]
    lines += ["", "---", "", METHOD_CREDIT]
    return "\n".join(lines) + "\n"


def report_text(report: LintReport) -> str:
    """Render a report as plain text.

    Args:
        report: Lint report.

    Returns:
        Text ending with a newline.
    """
    text = f"{TITLES[report.kind]} {report.path or '-'}: {summary_line(report)}\n"
    text += findings_text(report.findings)
    if report.coverage is not None and report.coverage.uncovered:
        text += "Uncovered processes:\n"
        for item in report.coverage.uncovered:
            text += f"  - {item.process}: {item.questions[0]}\n"
    return text
