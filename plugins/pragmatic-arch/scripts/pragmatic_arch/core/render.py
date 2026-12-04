"""Stable JSON and human-readable (Markdown / plain text) rendering.

:func:`to_plain` converts dataclasses, enums, mappings, paths and datetimes into JSON
values; :func:`to_json` dumps them with sorted keys so output is byte-for-byte stable.
:func:`envelope` wraps every CLI result as
``{"tool": "pragmatic-arch", "version": ..., "command": ..., "result": ...}``.

Stage and journey sections are rendered defensively from plain mappings because they
are produced by separately-owned modules (``stage.py``, ``journey.py``).

Examples:
    >>> to_json({"b": 1, "a": Severity.HIGH}, indent=None)
    '{"a": "high", "b": 1}'
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime
from enum import Enum
from pathlib import PurePath
from typing import Any

from pragmatic_arch.core.model import (
    STEP_TITLES,
    Finding,
    Location,
    Report,
    Severity,
    priority_key,
    severity_counts,
)
from pragmatic_arch.core.version import __version__

TOOL_NAME = "pragmatic-arch"
SCHEMA_VERSION = 1
"""Version of every JSON document we emit (envelope, report, cache); SemVer-major surface."""
PLUGIN_DEFAULT = "(plugin default)"
"""Label for findings whose rule or threshold is a plugin addition, not the book's."""
METHOD_CREDIT = (
    "Method: *Master Software Architecture: A Pragmatic Guide* by Maciej 'MJ' Jedrzejewski."
)
TOP_FINDINGS = 10
SECURITY_STEP = 8
_STEP_ORDER = (1, 2, 3, 4, 5, 6, 7, 8, 0)


def _plain_float(value: float) -> float | None:
    """Keep finite floats; JSON has no NaN or infinity.

    Args:
        value: Float.

    Returns:
        The value, or ``None`` when not finite.
    """
    return value if math.isfinite(value) else None


def _plain_set(values: Iterable[object]) -> list[object]:
    """Convert a set into a deterministically sorted list.

    Args:
        values: Set members.

    Returns:
        Plain members sorted by their JSON text.
    """
    return sorted((to_plain(v) for v in values), key=lambda v: json.dumps(v, sort_keys=True))


_CONVERTERS: tuple[tuple[type | tuple[type, ...], Callable[[Any], object]], ...] = (
    (Enum, lambda o: to_plain(o.value)),
    ((bool, int, str, type(None)), lambda o: o),
    (float, _plain_float),
    (Mapping, lambda o: {str(k): to_plain(v) for k, v in o.items()}),
    ((list, tuple), lambda o: [to_plain(v) for v in o]),
    ((set, frozenset), _plain_set),
    (PurePath, lambda o: o.as_posix()),
    ((datetime, date), lambda o: o.isoformat()),
)


def to_plain(obj: object) -> object:
    """Convert a value into JSON-compatible primitives (deterministically).

    Converters are tried in order (Chain of Responsibility); dataclass instances map to
    dicts of their fields.

    Args:
        obj: Dataclass, enum, mapping, sequence, set, path, datetime or primitive.

    Returns:
        Plain JSON data: sets become sorted lists, non-finite floats become ``None``,
        mapping keys become strings, and unknown objects become ``str(obj)``.
    """
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_plain(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    for kinds, convert in _CONVERTERS:
        if isinstance(obj, kinds):
            return convert(obj)
    return str(obj)


def to_json(obj: object, *, indent: int | None = 2) -> str:
    """Serialise any supported value as stable JSON (sorted keys, UTF-8 friendly).

    Args:
        obj: Value accepted by :func:`to_plain`.
        indent: Indentation, or ``None`` for a compact single line.

    Returns:
        JSON text without a trailing newline.
    """
    return json.dumps(to_plain(obj), sort_keys=True, indent=indent, ensure_ascii=False)


def envelope(command: str, result: object) -> dict[str, object]:
    """Wrap a command result in the CLI's JSON envelope.

    Args:
        command: Space-separated sub-command path, e.g. ``"sla downtime"``.
        result: Command result (converted with :func:`to_plain`).

    Returns:
        ``{"tool", "version", "schema_version", "command", "result"}``.
    """
    return {
        "tool": TOOL_NAME,
        "version": __version__,
        "schema_version": SCHEMA_VERSION,
        "command": command,
        "result": to_plain(result),
    }


def format_location(location: Location | None) -> str:
    """Render ``path:line`` (or just ``path``).

    Args:
        location: Location or ``None``.

    Returns:
        Display text, empty for ``None``.
    """
    if location is None:
        return ""
    return location.path if location.line is None else f"{location.path}:{location.line}"


def finding_to_dict(finding: Finding) -> dict[str, object]:
    """Convert a finding to plain data including its fingerprint.

    Args:
        finding: Finding.

    Returns:
        JSON-compatible mapping.
    """
    data = {f.name: to_plain(getattr(finding, f.name)) for f in dataclasses.fields(finding)}
    data["fingerprint"] = finding.fingerprint()
    return data


def report_to_dict(report: Report) -> dict[str, object]:
    """Convert a report to the JSON document used by ``--format json`` and the cache.

    The layout is the dataclass layout (``root``, ``generated_at``, ``version``,
    ``results[].{analyzer, findings, metrics, errors}``, ``stage``, ``journey``,
    ``suppressed``) plus a ``summary`` block and a ``fingerprint`` per finding.

    Args:
        report: Report.

    Returns:
        JSON-compatible mapping.
    """
    findings = report.findings
    by_step = Counter(str(f.step) for f in findings)
    return {
        "schema_version": SCHEMA_VERSION,
        "root": report.root,
        "generated_at": report.generated_at,
        "version": report.version,
        "summary": {
            "total": len(findings),
            "by_severity": severity_counts(findings),
            "by_step": dict(sorted(by_step.items())),
            "errors": len(report.errors),
            "suppressed": report.suppressed,
        },
        "results": [
            {
                "analyzer": r.analyzer,
                "findings": [finding_to_dict(f) for f in r.findings],
                "metrics": to_plain(r.metrics),
                "errors": list(r.errors),
            }
            for r in report.results
        ],
        "stage": to_plain(report.stage),
        "journey": to_plain(report.journey),
        "suppressed": report.suppressed,
    }


def _code(text: str) -> str:
    """Wrap text in a Markdown code span that survives embedded backticks.

    Args:
        text: Raw text.

    Returns:
        Code span.
    """
    return f"`` {text} ``" if "`" in text else f"`{text}`"


def _finding_item(finding: Finding) -> list[str]:
    """Render one finding as a Markdown list item.

    Args:
        finding: Finding.

    Returns:
        Lines of the item.
    """
    where = format_location(finding.location)
    head = (
        f"- **{finding.severity.value.upper()}** {_code(finding.rule_id)} · {finding.category}"
        f" · Step {finding.step}" + (f" · {_code(where)}" if where else "")
    )
    lines = [head, f"  {finding.message}" + (f" {PLUGIN_DEFAULT}" if finding.added else "")]
    if finding.evidence:
        lines.append(f"  Evidence: {_code(finding.evidence)}")
    lines.append(f"  Remedy: {finding.remedy}")
    return lines


def findings_markdown(findings: Iterable[Finding]) -> str:
    """Render findings as a Markdown list in triage order.

    Args:
        findings: Findings.

    Returns:
        Markdown text ending in a newline.
    """
    ordered = sorted(findings, key=priority_key)
    if not ordered:
        return "_No findings._\n"
    return "\n".join(line for f in ordered for line in _finding_item(f)) + "\n"


def _summary_table(findings: Sequence[Finding]) -> list[str]:
    """Build the step x severity summary table.

    Args:
        findings: All findings.

    Returns:
        Markdown table lines.
    """
    levels = list(Severity)
    header = "| Step | Theme | High | Medium | Low | Info | Total |"
    lines = [header, "|---|---|---|---|---|---|---|"]
    for step in _STEP_ORDER:
        counts = severity_counts(f for f in findings if f.step == step)
        cells = " | ".join(str(counts[s.value]) for s in levels)
        lines.append(f"| {step} | {STEP_TITLES[step]} | {cells} | {sum(counts.values())} |")
    totals = severity_counts(findings)
    cells = " | ".join(str(totals[s.value]) for s in levels)
    lines.append(f"| **All** |  | {cells} | {len(findings)} |")
    return lines


def _stage_lines(stage: Mapping[str, object]) -> list[str]:
    """Render the evolution-stage section from a plain mapping.

    Args:
        stage: Stage assessment mapping.

    Returns:
        Markdown lines.
    """
    confidence = stage.get("confidence")
    line = f"Stage {stage.get('stage', '?')} — {stage.get('label', '')}"
    lines = [line + (f" (confidence: {confidence})" if confidence else "")]
    actions = stage.get("next_actions")
    if isinstance(actions, list):
        lines += ["", *(f"- {a}" for a in actions)]
    return lines


def _next_step_text(value: object) -> str:
    """Describe the journey's next step whatever shape it has.

    Args:
        value: Mapping with ``step``/``title``, a step number, free text or ``None``.

    Returns:
        Human-readable next step.
    """
    if value is None:
        return "all steps have artifacts"
    if isinstance(value, Mapping):
        return f"Step {value.get('step', '?')} — {value.get('title', '')}"
    if isinstance(value, int) and value in STEP_TITLES:
        return f"Step {value} — {STEP_TITLES[value]}"
    return str(value)


def _journey_lines(journey: Mapping[str, object]) -> list[str]:
    """Render the journey checklist from a plain mapping.

    Args:
        journey: Journey status mapping.

    Returns:
        Markdown lines.
    """
    lines = []
    steps = journey.get("steps")
    for item in steps if isinstance(steps, list) else []:
        if not isinstance(item, Mapping):
            continue
        mark = "x" if item.get("done") else " "
        missing = item.get("missing")
        suffix = f" (missing: {', '.join(map(str, missing))})" if missing else ""
        lines.append(f"- [{mark}] Step {item.get('step', '?')} — {item.get('title', '')}{suffix}")
    if "next_step" in journey:
        lines += ["", f"Next step: {_next_step_text(journey['next_step'])}"]
    return lines


def top_findings(findings: Iterable[Finding], limit: int = TOP_FINDINGS) -> tuple[Finding, ...]:
    """Pick the findings worth reading first, never dropping a HIGH security finding.

    Plain triage order (:func:`~pragmatic_arch.core.model.priority_key`) ranks confidence
    before path, so a medium-confidence HIGH security finding (an anonymous endpoint
    dumping secrets) could fall behind ten high-confidence structural ones. Book Step 8
    findings at HIGH severity are therefore always kept; the rest fill the remaining
    slots, and the result stays in triage order.

    Args:
        findings: All findings.
        limit: Number of slots (exceeded only when there are more HIGH security findings).

    Returns:
        The chosen findings in triage order.
    """
    ordered = sorted(findings, key=priority_key)
    must = {
        i for i, f in enumerate(ordered) if f.severity == Severity.HIGH and f.step == SECURITY_STEP
    }
    room = max(limit - len(must), 0)
    rest = [i for i in range(len(ordered)) if i not in must][:room]
    chosen = must.union(rest)
    return tuple(f for i, f in enumerate(ordered) if i in chosen)


def top_findings_lines(findings: Iterable[Finding]) -> list[str]:
    """Render :func:`top_findings` as a numbered Markdown list.

    Args:
        findings: All findings.

    Returns:
        List lines, or a single "no findings" line.
    """
    return [
        f"{i}. **{f.severity.value.upper()}** {_code(f.rule_id)} — {f.message}"
        + (f" ({_code(format_location(f.location))})" if f.location else "")
        for i, f in enumerate(top_findings(findings), 1)
    ] or ["_No findings._"]


def report_markdown(report: Report) -> str:
    """Render a full review report as Markdown.

    Sections: summary table by step and severity, evolution stage, journey, top
    findings, findings per analyzer, analyzer errors, and the method credit.

    Args:
        report: Report.

    Returns:
        Markdown document ending in a newline.
    """
    findings = report.findings
    lines = [
        "# Architecture review",
        "",
        f"Generated {report.generated_at} by pragmatic-arch {report.version} for "
        f"{_code(report.root)}.",
        "",
        "## Summary",
        "",
        *_summary_table(findings),
    ]
    if report.suppressed:
        lines += ["", f"{report.suppressed} finding(s) suppressed (inline, config or baseline)."]
    if report.stage is not None:
        lines += ["", "## Evolution stage", "", *_stage_lines(report.stage)]
    if report.journey is not None:
        lines += ["", "## Journey", "", *_journey_lines(report.journey)]
    lines += ["", "## Top findings", "", *top_findings_lines(findings)]
    sections = [r for r in report.results if r.findings]
    if sections:
        lines += ["", "## Findings by analyzer"]
        for result in sections:
            lines += [
                "",
                f"### {result.analyzer} ({len(result.findings)})",
                "",
                findings_markdown(result.findings).rstrip("\n"),
            ]
    if report.errors:
        lines += ["", "## Analyzer errors", "", *(f"- {e}" for e in report.errors)]
    lines += ["", "---", "", METHOD_CREDIT]
    return "\n".join(lines) + "\n"


def findings_text(findings: Iterable[Finding]) -> str:
    """Render findings as aligned plain-text lines in triage order.

    Args:
        findings: Findings.

    Returns:
        Text ending in a newline.
    """
    ordered = sorted(findings, key=priority_key)
    if not ordered:
        return "No findings.\n"
    return "".join(
        f"{f.severity.value.upper():<7} {f.rule_id}  {format_location(f.location)}  {f.message}"
        + (f" {PLUGIN_DEFAULT}" if f.added else "")
        + "\n"
        for f in ordered
    )


def report_text(report: Report) -> str:
    """Render a compact plain-text report.

    Args:
        report: Report.

    Returns:
        Text ending in a newline.
    """
    counts = severity_counts(report.findings)
    tally = ", ".join(f"{k} {v}" for k, v in counts.items())
    lines = [
        f"pragmatic-arch {report.version} review of {report.root} ({report.generated_at})",
        f"Findings: {len(report.findings)} ({tally}); suppressed {report.suppressed}",
    ]
    if report.stage is not None:
        lines.append(
            f"Stage: {report.stage.get('stage', '?')} {report.stage.get('label', '')}".rstrip()
        )
    if report.journey is not None and "next_step" in report.journey:
        lines.append(f"Next step: {_next_step_text(report.journey['next_step'])}")
    text = "\n".join(lines) + "\n\n" + findings_text(report.findings)
    if report.errors:
        text += "\nErrors:\n" + "".join(f"  {e}\n" for e in report.errors)
    return text
