"""Integration tests: ``pa context-map`` and ``pa board`` through ``cli.main``."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import cli
from pragmatic_arch.domain.mermaid import lint_flowchart

MakeRepo = Callable[..., Path]

CLEAN_MAP = {
    "processes": [{"name": "Treatment", "criticality": "critical"}],
    "subdomains": [
        {
            "name": "Treatment",
            "classification": "core",
            "decision": "build",
            "chart": {
                "current": {"differentiation": "high", "complexity": "high"},
                "predicted": {"differentiation": "high", "complexity": "high"},
            },
        }
    ],
    "contexts": [
        {
            "name": "Treatment",
            "subdomain": "Treatment",
            "complexity": "complex",
            "canvas": {"purpose": "Treat patients"},
            "team": "clinical",
        },
    ],
    "relations": [],
}

BROKEN_MAP = {
    "processes": [],
    "subdomains": [],
    "contexts": [{"name": "A"}, {"name": "B"}],
    "relations": [{"upstream": "A", "downstream": "B", "pattern": ["ACL", "CF"]}],
}

STORY = """\
## Processes
- Appointment scheduling
- Drug prescription
## Group: Appointment Scheduling
1. Patient makes a call to the Front desk
2. Front desk schedules an appointment
"""

BOARD = """\
Level: process
## Lane: Appointment Scheduling
A: Front desk
C: Schedule appointment
E: Appointment scheduled
"""


def _run(
    *argv: str, cwd: Path | None = None, monkeypatch: pytest.MonkeyPatch | None = None
) -> tuple[int, str, str]:
    if cwd is not None and monkeypatch is not None:
        monkeypatch.chdir(cwd)
    out, err = io.StringIO(), io.StringIO()
    status = cli.main(list(argv), stdout=out, stderr=err)
    return status, out.getvalue(), err.getvalue()


def test_validate_clean_map_from_default_location(make_repo: MakeRepo) -> None:
    root = make_repo({"docs/architecture/domain/context-map.json": json.dumps(CLEAN_MAP, indent=2)})
    status, out, _ = _run("context-map", "validate", "--path", str(root))
    assert status == 0
    assert "# Context map validation: `docs/architecture/domain/context-map.json`" in out
    assert "_No findings._" in out


def test_validate_reports_and_fails_on_medium(make_repo: MakeRepo) -> None:
    root = make_repo({"map.json": json.dumps(BROKEN_MAP, indent=2)})
    file = str(root / "map.json")
    status, out, _ = _run("context-map", "validate", "--file", file, "--format", "text")
    assert status == 1
    assert "CTX-ACL-AND-CONFORMIST" in out
    status, _, _ = _run("context-map", "validate", "--file", file, "--fail-on", "high")
    assert status == 0
    status, out, _ = _run("context-map", "validate", "--file", file, "--format", "json")
    envelope = json.loads(out)
    assert envelope["command"] == "context-map validate"
    assert envelope["result"]["summary"]["contexts"] == 2
    assert envelope["result"]["map"]["relations"][0]["pattern"] == [
        "anticorruption-layer",
        "conformist",
    ]
    status, _, _ = _run("context-map", "validate", "--file", file, "--fail-on", "none")
    assert status == 0


def test_validate_invalid_json_and_markdown_block(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "bad.json": "{nope",
            "none.md": "# No block here\n",
            "broken.md": "```pragmatic-arch domain\n{oops\n```\n",
            "good.md": "# Map\n\n```pragmatic-arch domain\n"
            + json.dumps(BROKEN_MAP, indent=2)
            + "\n```\n",
        }
    )
    status, out, _ = _run(
        "context-map", "validate", "--file", str(root / "bad.json"), "--format", "text"
    )
    assert status == 1
    assert "invalid JSON" in out
    status, out, _ = _run(
        "context-map", "validate", "--file", str(root / "none.md"), "--format", "text"
    )
    assert status == 1
    assert "no 'pragmatic-arch domain' block" in out
    status, out, _ = _run(
        "context-map", "validate", "--file", str(root / "broken.md"), "--format", "text"
    )
    assert status == 1
    assert "invalid JSON" in out
    status, out, _ = _run(
        "context-map", "validate", "--file", str(root / "good.md"), "--format", "text"
    )
    assert status == 1
    line = next(ln for ln in out.splitlines() if "CTX-ACL-AND-CONFORMIST" in ln)
    assert "good.md:" in line


def test_validate_discovers_domain_block_under_docs(make_repo: MakeRepo) -> None:
    block = "```pragmatic-arch domain\n" + json.dumps(CLEAN_MAP) + "\n```\n"
    root = make_repo(
        {
            "docs/architecture/domain/map.md": block,
            "docs/architecture/a-broken.md": "```pragmatic-arch domain\n{oops\n```\n",
            "docs/architecture/x.md": "no block\n",
        }
    )
    status, out, _ = _run("context-map", "validate", "--path", str(root), "--format", "text")
    assert status == 0
    assert "docs/architecture/domain/map.md" in out


def test_validate_uses_configured_docs_dir(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            ".pragmatic-arch.json": json.dumps({"docs_dir": "arch"}),
            "arch/context-map.json": json.dumps(CLEAN_MAP),
        }
    )
    status, out, _ = _run("context-map", "validate", "--path", str(root), "--format", "text")
    assert status == 0
    assert "arch/context-map.json" in out


def test_context_map_usage_errors(make_repo: MakeRepo, tmp_path: Path) -> None:
    root = make_repo({"README.md": "x\n"})
    status, _, err = _run("context-map", "validate", "--path", str(root))
    assert status == 2
    assert "no context map found" in err
    status, _, err = _run("context-map", "validate", "--path", str(tmp_path / "missing"))
    assert status == 2
    assert "is not a directory" in err
    status, _, err = _run("context-map", "validate", "--file", str(tmp_path / "nope.json"))
    assert status == 2
    assert "is not a file" in err
    status, _, err = _run("context-map")
    assert status == 2
    assert "validate" in err


def test_render_formats(make_repo: MakeRepo) -> None:
    root = make_repo(
        {"map.json": json.dumps(BROKEN_MAP), "clean.json": json.dumps(CLEAN_MAP), "bad.json": "x"}
    )
    status, out, _ = _run("context-map", "render", "--file", str(root / "map.json"))
    assert status == 0
    assert out.startswith("## Context map\n")
    assert "```mermaid" in out
    assert "reports 1 problem(s)" in out
    status, out, _ = _run("context-map", "render", "--file", str(root / "clean.json"))
    assert "reports" not in out
    status, out, _ = _run(
        "context-map", "render", "--file", str(root / "map.json"), "--format", "text"
    )
    assert lint_flowchart(out) == ()
    status, out, _ = _run(
        "context-map", "render", "--file", str(root / "map.json"), "--format", "json"
    )
    result = json.loads(out)["result"]
    assert result["problems"] == 1
    assert result["mermaid"].startswith("flowchart LR")
    status, _, err = _run("context-map", "render", "--file", str(root / "bad.json"))
    assert status == 2
    assert "invalid JSON" in err


def test_board_lint_story_with_companion_case_profile(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "docs/architecture/domain/case-profile.md": (
                "## Processes\n- Invoicing\n- Appointment scheduling\n"
            ),
            "docs/architecture/domain/stories/visit.story.md": "## Group: Appointment Scheduling\n"
            "1. Patient makes a call to the Front desk\n",
        }
    )
    story = root / "docs/architecture/domain/stories/visit.story.md"
    status, out, _ = _run("board", "lint", str(story), "--format", "json")
    assert status == 0
    result = json.loads(out)["result"]
    assert result["kind"] == "story"
    assert result["coverage"]["source"].endswith("case-profile.md")
    assert [u["process"] for u in result["coverage"]["uncovered"]] == ["Invoicing"]
    status, _, _ = _run("board", "lint", str(story), "--fail-on", "medium")
    assert status == 1


def test_board_lint_own_section_explicit_processes_and_text(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "s.story.md": STORY,
            "b.board.md": BOARD,
            "procs.md": "## Processes\n- Appointment scheduling\n- Billing\n",
        }
    )
    status, out, _ = _run("board", "lint", str(root / "s.story.md"), "--format", "text")
    assert status == 0
    assert "DS-COVERAGE-GAP" in out
    assert "Drug prescription" in out
    status, out, _ = _run(
        "board", "lint", str(root / "b.board.md"), "--processes", str(root / "procs.md")
    )
    assert status == 0
    assert "ES-COMMAND-ECHO" in out
    assert "Billing" in out
    status, out, _ = _run("board", "lint", str(root / "b.board.md"), "--format", "text")
    assert "ES-COVERAGE-UNKNOWN" in out
    status, _, err = _run("board", "lint", str(root / "missing.board.md"))
    assert status == 2
    assert "is not a file" in err
    status, _, err = _run(
        "board", "lint", str(root / "b.board.md"), "--processes", str(root / "nope.md")
    )
    assert status == 2
    assert "--processes" in err


def test_board_render(make_repo: MakeRepo) -> None:
    root = make_repo({"b.board.md": BOARD, "s.story.md": STORY})
    status, out, _ = _run("board", "render", str(root / "b.board.md"))
    assert status == 0
    assert out.startswith("```mermaid\nflowchart LR\n")
    status, out, _ = _run("board", "render", str(root / "s.story.md"), "--format", "text")
    assert lint_flowchart(out) == ()
    status, out, _ = _run(
        "board", "render", str(root / "s.story.md"), "--format", "json", "--kind", "story"
    )
    assert json.loads(out)["result"]["kind"] == "story"


def test_help_documents_the_formats() -> None:
    status, out, _ = _run("board", "lint", "--help")
    assert status == 0
    assert "HS: hot spot" in out
    assert "## Group: <name>" in out
    status, out, _ = _run("--help")
    assert "context-map" in out
    assert "board" in out
