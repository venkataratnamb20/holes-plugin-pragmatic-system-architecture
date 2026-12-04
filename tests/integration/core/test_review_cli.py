"""Integration tests: ``pa.py scan`` and ``pa.py review`` through ``cli.main``."""

from __future__ import annotations

import io
import json
import os
import types
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch import analyzers as registry
from pragmatic_arch import cli, review
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.model import AnalyzerResult, Finding, Location, Severity
from pragmatic_arch.core.registry import Context, SimpleAnalyzer
from pragmatic_arch.core.suppress import BASELINE_PATH

MakeRepo = Callable[..., Path]


def _security(snap: RepoSnapshot, cfg: object, ctx: Context) -> AnalyzerResult:
    findings = []
    for f in snap.by_language("python"):
        for number, line in enumerate(snap.read(f.path).splitlines(), 1):
            if "execute(" in line:
                findings.append(
                    Finding(
                        "SEC-SQLI",
                        "sql-injection",
                        Severity.HIGH,
                        "SQL built from request data.",
                        "Use parameters.",
                        8,
                        Location(f.path, number),
                        line.strip(),
                    )
                )
            if "print(" in line:
                findings.append(
                    Finding(
                        "SEC-LOG",
                        "sensitive-data-in-logs",
                        Severity.LOW,
                        "Printing data.",
                        "Use a logger.",
                        8,
                        Location(f.path, number),
                        line.strip(),
                    )
                )
    return AnalyzerResult("security", tuple(findings), {"findings_by_category": {}})


def _holism(snap: RepoSnapshot, cfg: object, ctx: Context) -> AnalyzerResult:
    return AnalyzerResult("holism", (), {"areas": {}, "now": ctx.now.isoformat()})


@pytest.fixture(autouse=True)
def fake_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    table = {
        "security": SimpleAnalyzer("security", 8, _security),
        "holism": SimpleAnalyzer("holism", 1, _holism),
    }

    def fake_import(name: str) -> types.ModuleType:
        short = name.rsplit(".", 1)[-1]
        if short not in table:
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        module = types.ModuleType(name)
        module.ANALYZER = table[short]  # type: ignore[attr-defined]
        return module

    monkeypatch.setattr(registry, "_import", fake_import)
    monkeypatch.setenv("PRAGMATIC_ARCH_NOW", "2026-01-15T12:00:00Z")


@pytest.fixture
def project(make_repo: MakeRepo) -> Path:
    return make_repo(
        {
            "app/db.py": "def get(q):\n    cursor.execute(q)\n    print(q)\n",
            "app/ok.py": "x = 1\n",
        }
    )


def _pa(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), stdout=out, stderr=err, modules=("pragmatic_arch.review",))
    return code, out.getvalue(), err.getvalue()


def test_scan_markdown_lists_findings_and_does_not_write_cache(project: Path) -> None:
    code, out, _ = _pa("scan", "security", "--path", str(project))
    assert code == 0
    assert "# Architecture review" in out
    assert "`SEC-SQLI`" in out
    assert not review.cache_path(project, os.environ).exists()


def test_scan_json_envelope_and_unavailable_analyzers(project: Path) -> None:
    code, out, _ = _pa("--format", "json", "scan", "all", "--path", str(project))
    data = json.loads(out)
    assert code == 0
    assert (data["tool"], data["command"]) == ("pragmatic-arch", "scan")
    result = data["result"]
    assert result["summary"]["total"] == 2
    assert result["generated_at"] == "2026-01-15T12:00:00+00:00"
    meta = result["results"][-1]
    assert meta["analyzer"] == "review"
    assert any(e.startswith("modules: not available") for e in meta["errors"])


def test_scan_all_wins_over_individual_names(project: Path) -> None:
    code, out, _ = _pa("--format", "json", "scan", "security", "all", "--path", str(project))
    analyzers = [r["analyzer"] for r in json.loads(out)["result"]["results"]]
    assert code == 0
    assert analyzers == ["security", "holism", "review"]


@pytest.mark.parametrize(("fail_on", "expected"), [("high", 1), ("low", 1), ("none", 0)])
def test_scan_fail_on(project: Path, fail_on: str, expected: int) -> None:
    # Only "security" and "holism" exist in the fake registry: name them, or the other
    # analyzers fail to load and the exit status becomes 3 (incomplete review).
    argv = ("scan", "security", "holism", "--path", str(project), "--fail-on", fail_on)
    assert _pa(*argv)[0] == expected


def test_scan_text_format(project: Path) -> None:
    code, out, _ = _pa("scan", "security", "--path", str(project), "--format", "text")
    assert code == 0
    assert out.splitlines()[1].startswith("Findings: 2 (high 1, medium 0, low 1, info 0)")


def test_scan_rejects_unknown_analyzers_and_bad_paths(project: Path) -> None:
    code, _, err = _pa("scan", "nonsense", "--path", str(project))
    assert code == 2
    assert "unknown analyzer(s): nonsense" in err
    code, _, err = _pa("scan", "--path", str(project / "missing"))
    assert code == 2
    assert "is not a directory" in err


def test_invalid_config_exits_2(project: Path) -> None:
    (project / ".pragmatic-arch.json").write_text('{"hooks": {"boundary": "x"}}', encoding="utf-8")
    code, _, err = _pa("review", "--path", str(project))
    assert code == 2
    assert "hooks.boundary" in err


def test_baseline_write_then_use_then_ignore(project: Path) -> None:
    code, out, _ = _pa("scan", "security", "--path", str(project), "--baseline", "write")
    assert code == 0
    assert "Wrote 2 fingerprint(s)" in out
    assert (project / BASELINE_PATH).exists()
    code, out, _ = _pa(
        "--format", "json", "scan", "security", "--path", str(project), "--fail-on", "low"
    )
    assert code == 0
    assert json.loads(out)["result"]["suppressed"] == 2
    code, _, _ = _pa(
        "scan", "security", "--path", str(project), "--baseline", "ignore", "--fail-on", "low"
    )
    assert code == 1
    code, out, _ = _pa("--format", "json", "review", "--path", str(project), "--baseline", "write")
    assert json.loads(out)["result"]["fingerprints"] == 2


def test_corrupt_baseline_is_a_usage_error_unless_ignored(project: Path) -> None:
    target = project / BASELINE_PATH
    target.parent.mkdir(parents=True)
    target.write_text("{oops", encoding="utf-8")
    assert _pa("scan", "--path", str(project))[0] == 2
    assert _pa("scan", "--path", str(project), "--baseline", "ignore")[0] == 0


def test_review_writes_cache_and_outputs(project: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "report"
    code, out, _ = _pa("review", "--path", str(project), "--out", str(out_dir))
    assert code == 0
    assert "Architecture review written to" in out
    cache = json.loads(review.cache_path(project, os.environ).read_text(encoding="utf-8"))
    assert not (project / ".pragmatic-arch").exists()
    assert cache["summary"]["total"] == 2
    assert (out_dir / "architecture-review.md").exists()
    saved = json.loads((out_dir / "architecture-review.json").read_text(encoding="utf-8"))
    assert saved["summary"] == cache["summary"]


def test_review_cache_written_from_bash_is_found_from_a_hook_environment(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The Bash tool running `pa review` has neither variable; hooks get CLAUDE_PLUGIN_DATA.
    monkeypatch.delenv("PRAGMATIC_ARCH_HOME")
    monkeypatch.delenv("CLAUDE_PLUGIN_DATA")
    assert _pa("review", "--path", str(project))[0] == 0
    hook_env = {**os.environ, "CLAUDE_PLUGIN_DATA": str(tmp_path / "claude-data")}
    cached = review.cache_path(project, hook_env)
    assert cached.is_file()
    assert Path(os.environ["HOME"]) in cached.parents
    assert not (tmp_path / "claude-data").exists()


def test_review_inline_suppression_and_disabled_rules(project: Path) -> None:
    (project / "app/db.py").write_text(
        "def get(q):\n    cursor.execute(q)  # pa-ignore[SEC-SQLI]: q is a constant\n"
        "    print(q)\n",
        encoding="utf-8",
    )
    (project / ".pragmatic-arch.json").write_text(
        '{"disabled_rules": ["SEC-LOG"]}', encoding="utf-8"
    )
    argv = ("--format", "json", "scan", "security", "--path", str(project), "--fail-on", "low")
    code, out, _ = _pa(*argv)
    assert code == 0
    result = json.loads(out)["result"]
    assert result["summary"]["total"] == 0
    assert result["suppressed"] == 2


def test_hidden_now_flag_overrides_the_environment_clock(project: Path) -> None:
    code, out, _ = _pa(
        "review", "--path", str(project), "--format", "json", "--now", "2026-07-10T00:00:00Z"
    )
    assert code == 0
    assert json.loads(out)["result"]["generated_at"] == "2026-07-10T00:00:00+00:00"
    code, _, err = _pa("scan", "--path", str(project), "--now", "someday")
    assert code == 2
    assert "PRAGMATIC_ARCH_NOW" in err


def test_invalid_org_policy_is_a_usage_error(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.json"
    policy.write_text('{"min_security_block": "everything"}', encoding="utf-8")
    monkeypatch.setenv("PRAGMATIC_ARCH_POLICY", str(policy))
    code, _, err = _pa("scan", "--path", str(project))
    assert code == 2
    assert "min_security_block" in err


def test_locked_rules_survive_disabled_rules(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.json"
    policy.write_text('{"locked_rules": ["SEC-SQLI"]}', encoding="utf-8")
    monkeypatch.setenv("PRAGMATIC_ARCH_POLICY", str(policy))
    (project / ".pragmatic-arch.json").write_text('{"disabled_rules": ["SEC-*"]}', encoding="utf-8")
    code, out, _ = _pa("--format", "json", "scan", "security", "--path", str(project))
    findings = json.loads(out)["result"]["results"][0]["findings"]
    assert code == 0
    assert [f["rule_id"] for f in findings] == ["SEC-SQLI"]


def test_review_of_a_real_git_repository_uses_the_git_listing(
    git_repo: Callable[..., Path],
) -> None:
    root = git_repo({".gitignore": "generated/\n", "app/db.py": "cursor.execute(q)\n"})
    (root / "generated").mkdir()
    (root / "generated/out.py").write_text("cursor.execute(q)\n", encoding="utf-8")
    code, out, _ = _pa("--format", "json", "scan", "security", "--path", str(root))
    paths = [f["location"]["path"] for f in json.loads(out)["result"]["results"][0]["findings"]]
    assert code == 0
    assert paths == ["app/db.py"]


def test_incomplete_analyzers_are_reported_on_stderr_and_exit_3(project: Path) -> None:
    code, _, err = _pa("scan", "--path", str(project))
    assert code == 0
    assert "analyzers incomplete: " in err
    assert "modules (not available" in err
    code, _, _ = _pa("scan", "--path", str(project), "--fail-on", "high")
    assert code == review.EXIT_INCOMPLETE == 3
    code, _, err = _pa("scan", "security", "--path", str(project), "--fail-on", "high")
    assert code == 1
    assert "incomplete" not in err


@pytest.mark.parametrize("command", ["review", "scan"])
def test_review_and_scan_help_document_exit_code_3(command: str) -> None:
    code, out, _ = _pa(command, "--help")
    assert code == 0
    assert "3 when --fail-on is not none and an analyzer crashed or failed to load" in " ".join(
        out.split()
    )


def test_review_out_prints_a_short_summary_instead_of_the_report(
    project: Path, tmp_path: Path
) -> None:
    out_dir = tmp_path / "report"
    code, out, _ = _pa("review", "--path", str(project), "--out", str(out_dir))
    assert code == 0
    assert "## Findings by analyzer" not in out
    assert (out_dir / "architecture-review.md").as_posix() in out
    assert "high 1" in out
    assert "low 1" in out
    assert "SEC-SQLI" in out
    assert len(out) < 2_000
    code, out, _ = _pa("--format", "json", "review", "--path", str(project), "--out", str(out_dir))
    summary = json.loads(out)["result"]
    assert summary["report"]["markdown"] == (out_dir / "architecture-review.md").as_posix()
    assert summary["by_severity"]["high"] == 1
    assert [f["rule_id"] for f in summary["top_findings"]] == ["SEC-SQLI", "SEC-LOG"]
    assert "results" not in summary
