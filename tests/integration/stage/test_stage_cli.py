"""Integration tests: ``pa stage`` through ``cli.main`` on fixture repositories."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import cli, review
from pragmatic_arch.core.artifacts import render_block
from pragmatic_arch.core.config import Config
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.model import AnalyzerResult
from pragmatic_arch.core.registry import AnalyzerSpec, Context, SimpleAnalyzer

MakeRepo = Callable[..., Path]


def _history(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    return AnalyzerResult(
        "history",
        (),
        {"active_authors_90d": 12, "module_churn": {"billing": 30, "orders": 5, "catalog": 5}},
    )


def _modules(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    return AnalyzerResult("modules", (), {"module_loc": {"billing": 10, "orders": 5}})


@pytest.fixture
def fake_analyzers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the analyzer registry with two deterministic fakes."""
    specs: tuple[AnalyzerSpec, ...] = (
        SimpleAnalyzer("modules", 4, _modules),
        SimpleAnalyzer("history", 7, _history),
    )
    monkeypatch.setattr(review, "load_analyzers_with_errors", lambda _names=None: (specs, ()))


def _run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(argv, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


@pytest.mark.usefixtures("fake_analyzers")
def test_given_repo_when_stage_json_then_assessment_envelope(make_repo: MakeRepo) -> None:
    root = make_repo({"src/billing/app.py": "x = 1\n"})
    code, out, _ = _run(["stage", "--path", str(root), "--format", "json", "--now", "2026-02-01"])
    assert code == 0
    doc = json.loads(out)
    assert doc["command"] == "stage"
    result = doc["result"]
    assert result["stage"] == 2
    assert result["confidence"] == "medium"
    assert result["record"]["date"] == "2026-02-01"
    assert result["per_module"]["billing"] == 3


@pytest.mark.usefixtures("fake_analyzers")
def test_given_answers_file_when_stage_then_high_confidence_text(
    make_repo: MakeRepo, tmp_path: Path
) -> None:
    root = make_repo({"src/app.py": "x = 1\n"})
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"team_size": 14, "complaints": ["merge conflicts"]}), "utf-8")
    code, out, _ = _run(["stage", "--path", str(root), "--answers", str(answers)])
    assert code == 0
    assert out.startswith("Evolution stage 2 — Maintainability (confidence: high)")


@pytest.mark.usefixtures("fake_analyzers")
def test_given_md_format_when_stage_then_record_block(make_repo: MakeRepo) -> None:
    root = make_repo(
        {"docs/architecture/environment.md": render_block("environment", {"rps_avg": 2})}
    )
    code, out, _ = _run(["--format", "md", "stage", "--path", str(root)])
    assert code == 0
    assert "```pragmatic-arch stage" in out
    assert '"source": "docs"' in out


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{not json", "--answers: cannot read JSON"),
        ('{"team_size": "lots"}', "answers.team_size: expected a non-negative integer"),
    ],
)
def test_given_bad_answers_file_when_stage_then_usage_error(
    make_repo: MakeRepo, tmp_path: Path, content: str, message: str
) -> None:
    root = make_repo({"a.py": "x = 1\n"})
    answers = tmp_path / "answers.json"
    answers.write_text(content, encoding="utf-8")
    code, out, err = _run(["stage", "--path", str(root), "--answers", str(answers)])
    assert code == 2
    assert out == ""
    assert message in err
    assert str(answers) in err


def test_given_missing_answers_file_when_stage_then_usage_error(make_repo: MakeRepo) -> None:
    root = make_repo({"a.py": "x = 1\n"})
    code, _, err = _run(["stage", "--path", str(root), "--answers", str(root / "nope.json")])
    assert code == 2
    assert "cannot read JSON" in err


def test_given_missing_path_when_stage_then_usage_error(tmp_path: Path) -> None:
    code, _, err = _run(["stage", "--path", str(tmp_path / "missing")])
    assert code == 2
    assert "is not a directory" in err


def test_given_real_pipeline_when_stage_then_never_crashes(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "src/modules/billing/api.py": "def pay():\n    return 1\n",
            "src/modules/orders/api.py": "from src.modules.billing import api\n",
            "Dockerfile": "FROM python:3.12\n",
        }
    )
    code, out, _ = _run(["stage", "--path", str(root), "--format", "json"])
    assert code == 0
    assert json.loads(out)["result"]["stage"] in {1, 2, 3, 4}
