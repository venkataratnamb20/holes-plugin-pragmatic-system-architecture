"""Unit tests for pragmatic_arch.core.render."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path, PurePosixPath

from pragmatic_arch import __version__
from pragmatic_arch.core.model import AnalyzerResult, Finding, Location, Report, Severity
from pragmatic_arch.core.render import (
    METHOD_CREDIT,
    envelope,
    findings_markdown,
    findings_text,
    format_location,
    report_markdown,
    report_text,
    report_to_dict,
    to_json,
    to_plain,
)


def _finding(
    severity: Severity = Severity.HIGH,
    rule: str = "MOD-CYCLE",
    step: int = 7,
    *,
    path: str = "src/a.py",
    line: int | None = 3,
    evidence: str = "import b",
    message: str = "Modules a and b depend on each other.",
) -> Finding:
    return Finding(
        rule,
        "cyclic-dependency",
        severity,
        message,
        "Break the cycle.",
        step,
        Location(path, line),
        evidence,
    )


def _report(**kw: object) -> Report:
    results = (
        AnalyzerResult(
            "modules",
            (_finding(), _finding(Severity.LOW, "MOD-GOD", 4, line=None)),
            {"module_count": 2},
        ),
        AnalyzerResult("history", (), {}, ("git is not available",)),
    )
    base: dict[str, object] = {
        "root": "/repo",
        "generated_at": "2026-01-15T12:00:00+00:00",
        "version": __version__,
        "results": results,
    }
    base.update(kw)
    return Report(**base)  # type: ignore[arg-type]


class _Colour(Enum):
    RED = "red"


@dataclass(frozen=True)
class _Point:
    x: int
    tags: frozenset[str]


def test_to_plain_handles_common_types() -> None:
    value = {
        "enum": _Colour.RED,
        "severity": Severity.HIGH,
        "path": PurePosixPath("a/b"),
        "when": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "point": _Point(1, frozenset({"b", "a"})),
        "tuple": (1, 2.5),
        "nan": float("nan"),
        "inf": float("inf"),
        3: None,
        "obj": object.__new__(_Opaque),
    }
    plain = to_plain(value)
    assert plain == {
        "enum": "red",
        "severity": "high",
        "path": "a/b",
        "when": "2026-01-01T00:00:00+00:00",
        "point": {"x": 1, "tags": ["a", "b"]},
        "tuple": [1, 2.5],
        "nan": None,
        "inf": None,
        "3": None,
        "obj": "opaque",
    }


class _Opaque:
    def __str__(self) -> str:
        return "opaque"


def test_to_json_is_sorted_and_stable() -> None:
    text = to_json({"b": 1, "a": {"d": 2, "c": [3]}})
    assert text == '{\n  "a": {\n    "c": [\n      3\n    ],\n    "d": 2\n  },\n  "b": 1\n}'
    assert to_json({"b": 1}, indent=None) == '{"b": 1}'


def test_envelope() -> None:
    env = envelope("sla downtime", {"x": Severity.LOW})
    assert env == {
        "tool": "pragmatic-arch",
        "version": __version__,
        "schema_version": 1,
        "command": "sla downtime",
        "result": {"x": "low"},
    }


def test_format_location() -> None:
    assert format_location(Location("a.py", 3)) == "a.py:3"
    assert format_location(Location("a.py")) == "a.py"
    assert format_location(None) == ""


def test_report_to_dict_adds_summary_and_fingerprints() -> None:
    data = report_to_dict(_report(suppressed=4))
    assert data["schema_version"] == 1
    assert data["summary"] == {
        "total": 2,
        "by_severity": {"high": 1, "medium": 0, "low": 1, "info": 0},
        "by_step": {"4": 1, "7": 1},
        "errors": 1,
        "suppressed": 4,
    }
    finding = data["results"][0]["findings"][0]
    assert finding["fingerprint"] == _finding().fingerprint()
    assert finding["location"] == {"path": "src/a.py", "line": 3}
    assert finding["severity"] == "high"
    assert json.loads(to_json(data)) == data


def test_findings_markdown_lists_details_and_escapes_backticks() -> None:
    text = findings_markdown(
        [_finding(evidence="a `tick`"), _finding(path="x.py", line=None, evidence="")]
    )
    assert "**HIGH** `MOD-CYCLE`" in text
    assert "`src/a.py:3`" in text
    assert "`` a `tick` ``" in text
    assert "Remedy: Break the cycle." in text
    assert text.count("Evidence:") == 1
    assert findings_markdown([]) == "_No findings._\n"


def test_findings_markdown_handles_missing_location() -> None:
    f = Finding("HOL-GAP", "holism-gap", Severity.INFO, "No CI.", "Add CI.", 1)
    assert "Step 1" in findings_markdown([f])


def test_report_markdown_has_all_sections() -> None:
    stage = {
        "stage": 2,
        "label": "Maintainability",
        "confidence": "medium",
        "next_actions": ["Add module boundaries"],
    }
    journey = {
        "steps": [
            {"step": 1, "title": "Drivers", "done": True, "missing": []},
            {"step": 2, "title": "Domain", "done": False, "missing": ["docs/architecture/domain/"]},
        ],
        "next_step": {"step": 2, "title": "Domain"},
    }
    text = report_markdown(_report(stage=stage, journey=journey, suppressed=1))
    for fragment in (
        "# Architecture review",
        "## Summary",
        "| 7 | Evolve your architecture | 1 | 0 | 0 | 0 | 1 |",
        "| **All** |  | 1 | 0 | 1 | 0 | 2 |",
        "## Evolution stage",
        "Stage 2 — Maintainability (confidence: medium)",
        "- Add module boundaries",
        "## Journey",
        "- [x] Step 1 — Drivers",
        "- [ ] Step 2 — Domain (missing: docs/architecture/domain/)",
        "Next step: Step 2 — Domain",
        "## Top findings",
        "## Findings by analyzer",
        "### modules (2)",
        "## Analyzer errors",
        "- history: git is not available",
        "1 finding(s) suppressed",
        METHOD_CREDIT,
    ):
        assert fragment in text, fragment


def test_report_markdown_minimal_report() -> None:
    report = Report("/r", "t", "v", ())
    text = report_markdown(report)
    assert "_No findings._" in text
    assert "## Evolution stage" not in text
    assert "## Analyzer errors" not in text


def test_report_markdown_tolerates_unexpected_stage_and_journey_shapes() -> None:
    text = report_markdown(
        _report(stage={"verdict": "odd"}, journey={"next_step": 3, "steps": "bad"})
    )
    assert "Stage ? — " in text
    assert "Next step: Step 3 — Recognise the environment" in text
    text = report_markdown(_report(journey={"next_step": "Write drivers", "steps": ["x", 1]}))
    assert "Next step: Write drivers" in text
    text = report_markdown(_report(journey={"next_step": None}))
    assert "Next step: all steps have artifacts" in text
    text = report_markdown(_report(journey={"steps": []}))
    assert "Next step" not in text


def test_report_markdown_escapes_pipes_in_table_cells() -> None:
    report = Report("/r", "t", "v", (AnalyzerResult("a|b", (), {}, ("x|y",)),))
    assert "- a|b: x|y" in report_markdown(report)


def test_report_text_and_findings_text() -> None:
    text = report_text(
        _report(stage={"stage": 1, "label": "Simplicity"}, journey={"next_step": 4}, suppressed=2)
    )
    assert "Findings: 2 (high 1, medium 0, low 1, info 0); suppressed 2" in text
    assert "Stage: 1 Simplicity" in text
    assert "Next step: Step 4 — Choose deployment strategy" in text
    assert "HIGH    MOD-CYCLE  src/a.py:3  Modules a and b depend on each other." in text
    assert "Errors:\n  history: git is not available" in text
    assert findings_text([]) == "No findings.\n"
    assert "Stage" not in report_text(Report("/r", "t", "v", ()))


def test_path_objects_render_posix(tmp_path: Path) -> None:
    assert to_plain(tmp_path) == tmp_path.as_posix()


def test_plugin_added_rules_are_labelled() -> None:
    import dataclasses

    added = dataclasses.replace(_finding(), added=True)
    assert "(plugin default)" in findings_markdown([added])
    assert "(plugin default)" in findings_text([added])
    assert "(plugin default)" not in findings_text([_finding()])


def test_top_findings_always_include_every_high_security_finding() -> None:
    from pragmatic_arch.core.render import TOP_FINDINGS, top_findings

    noisy = [_finding(rule="MOD-CYCLE", path=f"src/m{i:02}.py") for i in range(15)]
    dump = Finding(
        "SEC-DEBUG-CONFIG",
        "exposed-secret",
        Severity.HIGH,
        "Anonymous /debug/config returns secrets.",
        "Remove the endpoint.",
        8,
        Location("zz/app.py", 9),
        "@app.get('/debug/config')",
        confidence="medium",
    )
    chosen = top_findings([*noisy, dump])
    assert dump in chosen
    assert len(chosen) == TOP_FINDINGS
    assert chosen[:-1] == tuple(noisy[: TOP_FINDINGS - 1])
    many = [
        Finding("SEC-X-Y", "xss", Severity.HIGH, "m", "r", 8, Location(f"s{i:02}.py", 1))
        for i in range(12)
    ]
    assert len(top_findings([*noisy, *many])) == 12
    md = report_markdown(Report("/r", "t", "v", (AnalyzerResult("a", (*noisy, dump), {}),)))
    assert "SEC-DEBUG-CONFIG" in md.split("## Top findings", 1)[1].split("##", 1)[0]
