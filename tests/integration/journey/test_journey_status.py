"""Integration tests: ``journey.status`` on real trees and ``pa journey`` through the CLI."""

from __future__ import annotations

import io
import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import cli, journey
from pragmatic_arch.core.artifacts import render_block
from pragmatic_arch.core.config import Config, parse_config
from pragmatic_arch.core.errors import ConfigError

MakeRepo = Callable[..., Path]

DRIVERS_MD = "# Drivers\n\n" + render_block(
    "drivers", {"drivers": [{"id": "QA-1", "type": "QA", "statement": "fast", "key": True}]}
)
STAGE_MD = "# Evolution\n\n" + render_block(
    "stage",
    {"stage": 2, "date": "2026-01-10", "problems": [{"problem": "x", "category": "Performance"}]},
)


def _run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(argv, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def test_given_brownfield_repo_with_docs_when_status_then_steps_and_log(
    make_repo: MakeRepo,
) -> None:
    root = make_repo(
        {
            "src/app.py": "print(1)\n",
            "docs/architecture/drivers.md": DRIVERS_MD,
            "docs/architecture/evolution.md": STAGE_MD,
            "architecture-decision-log/0001-record-architecture-decisions.md": "# 1. Record\n",
            "architecture-decision-log/0002-use-modular-monolith.adoc": "= 2. Modular monolith\n",
            "architecture-decision-log/README.md": "index\n",
        }
    )
    result = journey.status(root, Config())
    assert result.mode == "brownfield"
    assert result.opted_in
    assert result.root == root.resolve().as_posix()
    assert result.decision_log == journey.DecisionLog("architecture-decision-log", True, 2)
    steps = {s.step: s for s in result.steps}
    assert steps[1].done
    assert steps[4].status == journey.PARTIAL
    assert steps[7].status == journey.DONE
    assert [lp.to_step for lp in result.loops] == [3]
    assert result.next_step is not None
    assert result.next_step.step == 2


def test_given_empty_dir_when_status_then_greenfield_not_opted_in(make_repo: MakeRepo) -> None:
    root = make_repo({"README.md": "# idea\n"})
    result = journey.status(root, Config())
    assert result.mode == "greenfield"
    assert not result.opted_in
    assert result.decision_log.exists is False
    assert result.decision_log.path == "architecture-decision-log"


def test_given_config_file_only_when_opted_in_checked_then_true(make_repo: MakeRepo) -> None:
    root = make_repo({".pragmatic-arch.json": "{}"})
    assert journey.is_opted_in(root, Config())


def test_given_adr_dir_outside_repo_when_status_then_absolute_path_reported(
    make_repo: MakeRepo, tmp_path: Path
) -> None:
    root = make_repo({"a.txt": "x"})
    outside = tmp_path / "shared-adl"
    outside.mkdir()
    (outside / "0001-x.md").write_text("# 1. X\n", encoding="utf-8")
    # A repository's own config may not point outside it any more ...
    with pytest.raises(ConfigError, match="inside the repository"):
        parse_config({"adr_dir": str(outside)})
    # ... but a Config built in code (no validation) is still reported, not crashed on.
    result = journey.status(root, Config(adr_dir=str(outside)))
    assert result.decision_log.path == outside.as_posix()
    assert result.decision_log.adr_count == 1


def test_given_unlistable_adr_dir_when_status_then_counted_as_empty(
    make_repo: MakeRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_repo({"architecture-decision-log/0001-x.md": "# 1. X\n"})

    def broken(path: object) -> object:
        raise PermissionError("denied")

    monkeypatch.setattr(journey.os, "scandir", broken)
    result = journey.status(root, Config())
    assert result.decision_log == journey.DecisionLog("architecture-decision-log", True, 0)


def test_given_repo_when_cli_journey_json_then_envelope(make_repo: MakeRepo) -> None:
    root = make_repo({"docs/architecture/drivers.md": DRIVERS_MD})
    code, out, _ = _run(["journey", "--path", str(root), "--format", "json"])
    assert code == 0
    doc = json.loads(out)
    assert doc["command"] == "journey"
    assert doc["result"]["steps"][0]["done"] is True
    assert doc["result"]["next_step"]["step"] == 2


def test_given_repo_when_cli_journey_text_and_md_then_rendered(make_repo: MakeRepo) -> None:
    root = make_repo({"docs/architecture/drivers.md": DRIVERS_MD})
    code, out, _ = _run(["journey", "--path", str(root)])
    assert code == 0
    assert out.startswith("Architecture journey (greenfield, opted in)")
    code, md, _ = _run(["--format", "md", "journey", "--path", str(root)])
    assert code == 0
    assert md.startswith("# Architecture journey")


def test_given_missing_path_when_cli_journey_then_usage_error(tmp_path: Path) -> None:
    code, out, err = _run(["journey", "--path", str(tmp_path / "nope")])
    assert code == 2
    assert out == ""
    assert "is not a directory" in err


def test_given_invalid_config_when_cli_journey_then_usage_error(make_repo: MakeRepo) -> None:
    root = make_repo({".pragmatic-arch.json": "{not json"})
    code, _, err = _run(["journey", "--path", str(root)])
    assert code == 2
    assert ".pragmatic-arch.json" in err


def test_given_cwd_default_when_cli_journey_then_current_dir_used(
    make_repo: MakeRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_repo({"docs/architecture/security.md": "# Security\n"})
    monkeypatch.chdir(root)
    code, out, _ = _run(["journey", "--format", "json"])
    assert code == 0
    steps = json.loads(out)["result"]["steps"]
    assert steps[7]["step"] == 8
    assert steps[7]["done"] is True
    assert os.fspath(root.resolve().as_posix()) == json.loads(out)["result"]["root"]
