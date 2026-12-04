"""Unit tests for the security analyzer Facade and its hook helpers (``__init__.py``)."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from pragmatic_arch.analyzers import load_analyzers_with_errors, security
from pragmatic_arch.analyzers.security import ANALYZER, is_secret_finding, scan_text
from pragmatic_arch.analyzers.security.rules import RULES, SECRET_RULE_IDS
from pragmatic_arch.core.config import Config
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import CATEGORIES, Location
from pragmatic_arch.core.registry import Context

SECRET = "Wh1sk" + "ers&Paws2019"
"""A realistic password built from fragments (never written to disk whole)."""


def test_analyzer_spec_loads_with_unique_step8_rules() -> None:
    loaded, errors = load_analyzers_with_errors(["security"], strict=False)
    assert [spec.name for spec in loaded] == ["security"]
    assert errors == ()
    assert ANALYZER.steps == (8,)
    ids = [rule.id for rule in ANALYZER.rules]
    assert len(ids) == len(set(ids)) == len(RULES)
    assert all(rule.step == 8 for rule in ANALYZER.rules)
    assert {rule.category for rule in ANALYZER.rules} <= CATEGORIES


def test_run_scans_text_files_and_counts_categories(context: Context) -> None:
    snap = snapshot_from_texts(
        {
            "app.py": "app.run(debug=True)\n",
            "config.py": f'DB_PASSWORD = "{SECRET}"\n',
            "yarn.lock": "curl x | sh\n",
            "README.md": "hello\n",
        }
    )
    result = ANALYZER(snap, Config(), context)
    assert result.analyzer == "security"
    assert result.errors == ()
    assert [f.rule_id for f in result.findings] == ["SEC-INFRA-010", "SEC-SECRET-011"]
    assert result.metrics == {
        "findings_by_category": {"exposed-secret": 1, "infra-misconfiguration": 1},
        "files_scanned": 3,
    }
    assert all(SECRET[2:-2] not in f.evidence for f in result.findings)


def test_run_stops_at_the_deadline(context: Context) -> None:
    expired = dataclasses.replace(context, deadline=0.0, clock=lambda: 1.0)
    result = ANALYZER(snapshot_from_texts({"a.py": "eval(x)\n"}), Config(), expired)
    assert result.metrics["partial"] is True
    assert result.metrics["files_scanned"] == 0
    assert result.errors == ("deadline reached after 0 of 1 files",)


def test_run_survives_broken_detectors_and_posture(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("detector bug")

    monkeypatch.setattr(security, "scan", boom)
    monkeypatch.setattr(security, "posture_findings", boom)
    result = ANALYZER(snapshot_from_texts({"a.py": "x = 1\n"}), Config(), context)
    assert result.findings == ()
    assert result.errors == ("a.py: RuntimeError", "posture: RuntimeError")
    assert result.metrics["files_scanned"] == 0


def test_scan_text_defaults_to_high_precision_rules() -> None:
    text = "logging.basicConfig(level=logging.DEBUG)\napp.run(debug=True)\n"
    assert [f.rule_id for f in scan_text("app.py", text)] == ["SEC-INFRA-010"]
    assert {f.rule_id for f in scan_text("app.py", text, min_precision="L")} == {
        "SEC-LOG-006",
        "SEC-INFRA-010",
    }


def test_scan_text_rejects_unknown_precision() -> None:
    with pytest.raises(ValueError, match="precision"):
        scan_text("app.py", "x = 1\n", min_precision="X")


def test_scan_text_honours_inline_suppressions() -> None:
    covered = "app.run(debug=True)  # pa-ignore[SEC-INFRA-010]: local tool\n"
    assert scan_text("app.py", covered) == ()
    other_rule = "app.run(debug=True)  # pa-ignore[SEC-XSS-001]\n"
    assert [f.rule_id for f in scan_text("app.py", other_rule)] == ["SEC-INFRA-010"]


def test_scan_text_keeps_findings_without_a_line(monkeypatch: pytest.MonkeyPatch) -> None:
    (base,) = scan_text("app.py", "app.run(debug=True)\n")
    file_level = dataclasses.replace(base, location=Location("app.py"))
    repo_level = dataclasses.replace(base, location=None)
    monkeypatch.setattr(security, "scan", lambda *_a, **_k: (file_level, repo_level))
    text = "# pa-ignore[SEC-INFRA-010]\napp.run(debug=True)\n"
    assert scan_text("app.py", text) == (file_level, repo_level)


def test_is_secret_finding_selects_secret_material_only() -> None:
    findings = scan_text("config.py", f'DB_PASSWORD = "{SECRET}"\napp.run(debug=True)\n')
    assert {f.rule_id: is_secret_finding(f) for f in findings} == {
        "SEC-SECRET-011": True,
        "SEC-INFRA-010": False,
    }
    assert "SEC-SECRET-014" not in SECRET_RULE_IDS
