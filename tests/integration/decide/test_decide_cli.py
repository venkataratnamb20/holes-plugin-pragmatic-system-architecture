"""Integration tests: ``pa decide deployment|release`` and ``pa drivers lint`` via ``cli.main``."""

from __future__ import annotations

import io
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

from pragmatic_arch import cli
from pragmatic_arch.core.artifacts import render_block
from pragmatic_arch.decide import cli as decide_cli

MakeRepo = Callable[..., Path]
MODULES = ("pragmatic_arch.decide.cli",)

CLINIC_DEPLOYMENT = {
    "factors": {"MS1": 0, "MS6": 0},
    "counter_forces": {f"MM{i}": 2 for i in range(1, 8)},
    "readiness": {"RG7": False, "RG8": False},
    "heavy_operations": False,
}
CLINIC_RELEASE = {
    "instances": 1,
    "sla": 99.5,
    "users": 1600,
    "time_zones": 1,
    "off_hours_window": True,
    "existing_infra": False,
    "team_size": 5,
    "skills": {"basic": 5, "blue-green": 4, "canary": 2, "continuous-deployment": 1},
}
ENVIRONMENT = {
    "team_size": 5,
    "competency": {
        "Microservices": {"expert": 0, "ok": 2, "no_idea": 3},
        "Canary": {"expert": 0, "ok": 2, "no_idea": 3},
        "Blue-green": {"expert": 1, "ok": 3, "no_idea": 1},
    },
    "infra_team": "none",
    "sla": 99.5,
    "rps_avg": 2.5,
    "rps_peak": 24,
    "budget_monthly": 4000,
    "deadline_weeks": 8,
    "time_zones": 1,
    "regulation": ["GDPR"],
}


def _run(argv: Sequence[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), stdout=out, stderr=err, modules=MODULES)
    return code, out.getvalue(), err.getvalue()


def _json(argv: Sequence[str]) -> Mapping[str, object]:
    code, out, err = _run([*argv, "--format", "json"])
    assert code == 0, err
    envelope = json.loads(out)
    assert envelope["tool"] == "pragmatic-arch"
    assert envelope["schema_version"] == 1
    return envelope["result"]  # type: ignore[no-any-return]


def _write(tmp_path: Path, name: str, data: object) -> str:
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def _docs_repo(make_repo: MakeRepo, **blocks: Mapping[str, object]) -> Path:
    files = {
        f"docs/architecture/{kind}.md": f"# {kind}\n\n{render_block(kind, data)}"
        for kind, data in blocks.items()
    }
    return make_repo(files)


def test_deployment_from_answers_file(tmp_path: Path) -> None:
    path = _write(tmp_path, "deployment-answers.json", CLINIC_DEPLOYMENT)
    result = _json(["decide", "deployment", "--answers", path])
    assert result["verdict"] == "single-unit"
    assert "at least 2" in result["book_rule"]  # type: ignore[operator]
    assert len(result["counter_forces"]) == 7  # type: ignore[arg-type]
    assert "15 minutes" in result["heavy_operation"]["note"]  # type: ignore[index]
    missing = {m["key"] for m in result["missing"]}  # type: ignore[union-attr]
    assert "factors.MS3" in missing
    assert "modules" in missing
    assert all(m["question"] for m in result["missing"])  # type: ignore[union-attr]
    assert result["inputs"]["given"][0] == "factors.MS1"  # type: ignore[index]
    thresholds = {t["id"]: t["source"] for t in result["thresholds"]}  # type: ignore[union-attr]
    assert thresholds["factors-min"] == "book"


def test_deployment_markdown_states_rule_counter_forces_and_exception(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.json", CLINIC_DEPLOYMENT)
    code, out, _ = _run(["decide", "deployment", "--answers", path])
    assert code == 0
    assert out.startswith("# Deployment strategy: Single deployment unit")
    assert "Book rule (Step 4)" in out
    assert "## Matrix B: counter-forces" in out
    assert "| MM6 | Short deadline |" in out
    assert "Heavy-operation exception" in out
    assert "_(plugin default)_" in out
    assert "## Missing answers" in out
    assert "Master Software Architecture" in out


def test_release_from_answers_file(tmp_path: Path) -> None:
    path = _write(tmp_path, "release-answers.json", CLINIC_RELEASE)
    result = _json(["decide", "release", "--answers", path])
    assert result["recommended"] == "basic"
    allowed = [s["name"] for s in result["strategies"] if s["allowed"]]  # type: ignore[union-attr]
    assert allowed == ["basic", "blue-green"]
    assert result["downtime_budget"]["year_seconds"] == pytest.approx(157_680.0)  # type: ignore[index]
    code, out, _ = _run(["decide", "release", "--answers", path, "--format", "md"])
    assert code == 0
    assert out.startswith("# Release strategy: basic")
    assert "| rolling | eliminated |" in out
    assert "single-instance (book)" in out
    assert "Downtime budget" in out


def test_from_docs_infers_and_reports_missing_with_exit_zero(make_repo: MakeRepo) -> None:
    root = _docs_repo(
        make_repo,
        environment=ENVIRONMENT,
        deployment={"verdict": "single-unit", "instances": 1, "communication": [],
                    "revisit_triggers": []},
    )  # fmt: skip
    result = _json(["decide", "deployment", "--from-docs", "--path", str(root)])
    assert result["verdict"] == "single-unit"
    inputs = result["inputs"]
    inferred = {i["key"] for i in inputs["inferred"]}  # type: ignore[index]
    assert {"counter_forces.MM6", "counter_forces.MM4", "readiness.RG8"} <= inferred
    assert inputs["blocks"]["environment"].endswith("environment.md:3")  # type: ignore[index]
    missing = {m["key"]: m["question"] for m in result["missing"]}  # type: ignore[union-attr]
    assert "factors.MS3" in missing
    assert missing["heavy_operations"].endswith("?")
    release = _json(["decide", "release", "--from-docs", "--path", str(root)])
    assert release["recommended"] == "basic"
    assert {"instances", "sla", "skills"} <= {i["key"] for i in release["inputs"]["inferred"]}  # type: ignore[index]
    assert "off_hours_window" in {m["key"] for m in release["missing"]}  # type: ignore[union-attr]


def test_from_docs_without_blocks_still_answers(make_repo: MakeRepo) -> None:
    root = make_repo({"README.md": "# app\n"})
    result = _json(["decide", "release", "--from-docs", "--path", str(root)])
    assert result["recommended"] == "basic"
    assert any("no pragmatic-arch blocks" in p for p in result["inputs"]["problems"])  # type: ignore[index]
    # deploy_outside_window is asked only once an operating window is known.
    assert len(result["missing"]) == 17  # type: ignore[arg-type]
    missing = result["missing"]
    assert isinstance(missing, list)
    keys = {m["key"] for m in missing}
    assert {"platform", "operating_window"} <= keys
    assert "deploy_outside_window" not in keys


def test_answers_override_docs(make_repo: MakeRepo, tmp_path: Path) -> None:
    root = _docs_repo(make_repo, environment=ENVIRONMENT)
    path = _write(tmp_path, "r.json", {"sla": 99.95, "off_hours_window": True})
    result = _json(["decide", "release", "--from-docs", "--path", str(root), "--answers", path])
    assert result["recommended"] == "blue-green"
    assert result["inputs"]["given"] == ["sla", "off_hours_window"]  # type: ignore[index]
    assert "sla" not in {i["key"] for i in result["inputs"]["inferred"]}  # type: ignore[index]


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        ("{nope", "invalid JSON"),
        ("[]", "$: expected object, got array"),
        ('{"factors": {"MS1": 5}}', "$.factors.MS1: must be <= 2"),
        ('{"modules": [{"name": "a", "chatty_with": ["b"]}]}', "unknown module 'b'"),
    ],
)
def test_invalid_answers_exit_2(tmp_path: Path, content: str, fragment: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(content, encoding="utf-8")
    code, out, err = _run(["decide", "deployment", "--answers", str(path)])
    assert code == 2
    assert out == ""
    assert fragment in err


def test_usage_errors_exit_2(tmp_path: Path) -> None:
    assert _run(["decide", "deployment"])[0] == 2
    code, _, err = _run(["decide", "release", "--answers", str(tmp_path / "missing.json")])
    assert code == 2
    assert "cannot read answers file" in err
    code, _, err = _run(["decide", "release", "--from-docs", "--path", str(tmp_path / "nope")])
    assert code == 2
    assert "not a directory" in err
    big = tmp_path / "big.json"
    big.write_text(" " * (decide_cli.MAX_ANSWERS_BYTES + 1), encoding="utf-8")
    assert "larger than" in _run(["decide", "release", "--answers", str(big)])[2]
    assert _run(["decide"])[0] == 2


def test_help_prints_the_answers_schemas() -> None:
    for decision, fields in (
        ("deployment", ("readiness", "heavy_operations", "modules", "chatty_with")),
        (
            "release",
            (
                "existing_infra", "risk_averse", "db_changes", "canary_business_gain",
                "platform", "operating_window", "hours_per_day", "days_per_week",
                "deploy_outside_window", "app-service",
            ),
        ),
    ):  # fmt: skip
        code, out, _ = _run(["decide", decision, "--help"])
        assert code == 0
        assert f"{decision}-answers.json" in out
        assert '"$schema"' in out
        for name in fields:
            assert f'"{name}"' in out
        assert "plugin-default" in out
    release_help = _run(["decide", "release", "--help"])[1]
    assert "operating window" in release_help
    assert "native rolling" in release_help


REGISTER = """# Drivers

- FR-1: Book a visit
- QA-1 (performance): fast pages
- BC-1 (budget): $500k cap
- TC-1 (platform): runs on the existing Azure tenant
"""


def test_drivers_lint_default_file_and_exit_codes(make_repo: MakeRepo) -> None:
    root = make_repo({"docs/architecture/drivers.md": REGISTER})
    code, out, _ = _run(["drivers", "lint", "--path", str(root)])
    assert code == 1
    assert "DRV-QA-UNMEASURABLE" in out
    assert "docs/architecture/drivers.md:4" in out
    assert _run(["drivers", "lint", "--path", str(root), "--fail-on", "none"])[0] == 0
    assert _run(["drivers", "lint", "--path", str(root), "--fail-on", "high"])[0] == 0
    result = _json(["drivers", "lint", "--path", str(root), "--fail-on", "none"])
    assert result["file"] == "docs/architecture/drivers.md"
    assert result["drivers"] == 4
    assert result["by_type"] == {"BC": 1, "FR": 1, "QA": 1, "TC": 1}
    assert result["source"] == "markdown"
    assert result["counts"]["medium"] == 1  # type: ignore[index]
    assert result["findings"][0]["fingerprint"]  # type: ignore[index]
    code, md, _ = _run(["drivers", "lint", "--path", str(root), "--format", "md"])
    assert md.startswith("# Drivers lint: docs/architecture/drivers.md")
    assert "4 driver(s)" in md


def test_drivers_lint_explicit_file_and_config_docs_dir(
    make_repo: MakeRepo, tmp_path: Path
) -> None:
    clean = "- FR-1: Book a visit\n- QA-1 (availability): 99.5% per year (key)\n"
    clean += "- BC-1 (time): two months\n- TC-1 (platform): Azure\n"
    root = make_repo({".pragmatic-arch.json": '{"docs_dir": "arch"}', "arch/drivers.md": clean})
    code, out, _ = _run(["drivers", "lint", "--path", str(root)])
    assert code == 0
    assert out == "No findings.\n"
    outside = tmp_path / "elsewhere.md"
    outside.write_text("nothing here\n", encoding="utf-8")
    code, out, _ = _run(["drivers", "lint", "--path", str(root), "--file", str(outside)])
    assert code == 1
    assert "DRV-NONE" in out
    assert str(outside) in out
    inside = root / "arch" / "drivers.md"
    result = _json(["drivers", "lint", "--path", str(root), "--file", str(inside)])
    assert result["file"] == "arch/drivers.md"


def test_drivers_template_passes_its_own_lint() -> None:
    # The skill's template deprioritises QA-4 without a measure; that is INFO, not a failure.
    plugin = Path(decide_cli.__file__).resolve().parents[3]
    template = plugin / "skills" / "architectural-drivers" / "references" / "drivers-template.md"
    code, out, _ = _run(["drivers", "lint", "--path", str(plugin), "--file", str(template)])
    assert code == 0, out
    assert "INFO" in out
    assert "QA-4" in out


def test_drivers_lint_missing_file_or_path(make_repo: MakeRepo, tmp_path: Path) -> None:
    root = make_repo({"README.md": "x\n"})
    code, _, err = _run(["drivers", "lint", "--path", str(root)])
    assert code == 2
    assert "/pragmatic-arch:drivers" in err
    assert _run(["drivers", "lint", "--path", str(tmp_path / "missing")])[0] == 2
    assert _run(["drivers"])[0] == 2


def test_self_check_passes() -> None:
    assert decide_cli.self_check() == ()


def test_self_check_reports_regressions(monkeypatch: pytest.MonkeyPatch) -> None:
    import dataclasses

    from pragmatic_arch.decide import deployment_matrix, drivers_lint, release_rules

    real_score, real_evaluate = deployment_matrix.score, release_rules.evaluate
    monkeypatch.setattr(
        deployment_matrix,
        "score",
        lambda a: dataclasses.replace(real_score(a), verdict="microservices"),
    )
    monkeypatch.setattr(
        release_rules,
        "evaluate",
        lambda a: dataclasses.replace(real_evaluate(a), recommended="canary"),
    )
    monkeypatch.setattr(drivers_lint, "lint", lambda _t: ())
    monkeypatch.setattr(decide_cli, "DEPLOYMENT_EXAMPLE", {"factors": {"MS1": 7}})
    problems = decide_cli.self_check()
    assert len(problems) == 4
    assert problems[0].startswith("check_examples: AnswersError")
    assert problems[1].startswith("check_deployment: AnswersError")
    assert "starts with canary" in problems[2]
    assert "misses" in problems[3]
    monkeypatch.setattr(decide_cli, "DEPLOYMENT_EXAMPLE", {"factors": {"MS1": 0}})
    assert decide_cli.self_check()[0] == "book case gives microservices, not single-unit"
