"""Unit tests for the release analyzer entry point (``ANALYZER`` / ``run``)."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from pragmatic_arch.analyzers.release import (
    ANALYZER,
    BREAKING_MIGRATION,
    CI_NO_TESTS,
    NO_CI,
    RED_BUILD,
    STALE_FLAG,
)
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import StaticFacts
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.gitio import Commit, FileChange
from pragmatic_arch.core.metrics import unknown_keys
from pragmatic_arch.core.registry import Context

Snap = Callable[[Mapping[str, str]], RepoSnapshot]
CFG = parse_config({})


def rules(result_findings: tuple[object, ...]) -> list[str]:
    return [f.rule_id for f in result_findings]  # type: ignore[attr-defined]


def test_spec_contract() -> None:
    assert ANALYZER.name == "release"
    assert ANALYZER.steps == (5,)
    assert {r.id for r in ANALYZER.rules} == {
        NO_CI.id,
        BREAKING_MIGRATION.id,
        STALE_FLAG.id,
        RED_BUILD.id,
        CI_NO_TESTS.id,
    }
    assert ANALYZER.threshold(CFG, "stale_flag_days") == 90
    assert all(r.id.startswith("REL-") and r.step in (5, 6) for r in ANALYZER.rules)
    assert STALE_FLAG.added
    assert CI_NO_TESTS.added
    assert not NO_CI.added


def test_legacy_repo_without_ci(make_snapshot: Snap, context: Context) -> None:
    snap = make_snapshot(
        {
            "app.py": "print(1)\n",
            "migrations/004_rename.sql": "ALTER TABLE owners RENAME COLUMN phone TO mobile;\n",
        }
    )
    result = ANALYZER(snap, CFG, context)
    assert result.analyzer == "release"
    assert rules(result.findings) == [NO_CI.id, BREAKING_MIGRATION.id]
    assert result.findings[0].location is None
    assert result.metrics == {
        "ci_systems": [],
        "deploy_strategy": None,
        "automation": "unknown",
        "automation_evidence": [],
    }
    assert result.errors == ()
    assert unknown_keys("release", result.metrics) == ()


def test_documentation_only_repo_has_no_findings(make_snapshot: Snap, context: Context) -> None:
    result = ANALYZER(make_snapshot({"BRIEF.md": "# idea\n"}), CFG, context)
    assert result.findings == ()
    assert result.metrics["automation"] == "unknown"


def test_healthy_ci_repo(make_snapshot: Snap, context: Context) -> None:
    files = {
        ".github/workflows/ci.yml": "on: [push]\njobs:\n  test:\n    steps:\n      - run: pytest\n",
        "src/app.py": "x = 1\n",
        "tests/test_app.py": "def test_x():\n    assert True\n",
        "migrations/loans/0002_add.sql": "ALTER TABLE loans.loans ADD COLUMN returned TEXT;\n",
    }
    result = ANALYZER(make_snapshot(files), CFG, context)
    assert result.findings == ()
    assert result.metrics["ci_systems"] == ["github-actions"]
    assert result.metrics["automation"] == "manual"
    assert result.metrics["automation_evidence"] == [
        ".github/workflows/ci.yml: no production deploy step"
    ]


def test_ci_that_never_runs_the_tests(make_snapshot: Snap, context: Context) -> None:
    files = {
        ".github/workflows/lint.yml": (
            "on: [push]\njobs:\n  lint:\n    steps:\n      - run: ruff check .\n"
        ),
        "src/app.py": "x = 1\n",
        "tests/test_app.py": "def test_x():\n    assert True\n",
    }
    result = ANALYZER(make_snapshot(files), CFG, context)
    assert rules(result.findings) == [CI_NO_TESTS.id]
    assert result.findings[0].location is not None
    assert result.findings[0].location.path == ".github/workflows/lint.yml"
    delegating = {
        **files,
        ".github/workflows/lint.yml": "jobs:\n  b:\n    steps:\n      - run: make ci\n",
    }
    assert ANALYZER(make_snapshot(delegating), CFG, context).findings == ()
    no_tests = {k: v for k, v in files.items() if not k.startswith("tests/")}
    assert ANALYZER(make_snapshot(no_tests), CFG, context).findings == ()


def test_argo_cd_counts_as_cd_and_deploy_scripts_mean_manual(
    make_snapshot: Snap, context: Context
) -> None:
    argo = (
        "apiVersion: argoproj.io/v1alpha1\nkind: Application\n"
        "spec:\n  syncPolicy:\n    automated: {}\n"
    )
    files = {"deploy/app.yaml": argo, "src/app.go": "package main\n", "other.yaml": "a: 1\n"}
    result = ANALYZER(make_snapshot(files), CFG, context)
    assert result.findings == ()
    assert result.metrics["ci_systems"] == ["argo-cd"]
    assert result.metrics["automation"] == "continuous-deployment"
    scripts = {
        "src/app.go": "package main\n",
        "scripts/deploy.sh": "rsync -a . server:/srv\n",
        "Makefile": "build:\n\tgo build\ndeploy-prod:\n\t./scripts/deploy.sh\n",
        "sub/Makefile": "test:\n\tgo test\n",
    }
    manual = ANALYZER(make_snapshot(scripts), CFG, context)
    assert rules(manual.findings) == [NO_CI.id]
    assert manual.metrics["automation"] == "manual"
    assert manual.metrics["automation_evidence"] == [
        "Makefile: deploy script run by hand",
        "scripts/deploy.sh: deploy script run by hand",
    ]


def test_compose_deploy_sets_basic_strategy(make_snapshot: Snap, context: Context) -> None:
    workflow = (
        "on:\n  workflow_dispatch:\njobs:\n  deploy:\n    steps:\n      - run: pytest\n"
        "      - run: docker compose up -d\n"
    )
    files = {".github/workflows/deploy.yml": workflow, "src/app.py": "x = 1\n"}
    result = ANALYZER(make_snapshot(files), CFG, context)
    assert result.metrics["deploy_strategy"] == "basic"
    assert result.metrics["automation"] == "continuous-delivery"


def clock_from(values: list[float]) -> Callable[[], float]:
    feed: Iterator[float] = iter(values)
    return lambda: next(feed, 99.0)


MIGRATIONS = {
    "src/app.py": "x = flags.is_enabled('old')\n",
    "migrations/1.sql": "ALTER TABLE a DROP COLUMN b;\n",
    "migrations/2.sql": "ALTER TABLE c DROP COLUMN d;\n",
}


def test_deadline_before_strategy(make_snapshot: Snap, context: Context) -> None:
    ctx = replace(context, deadline=1.0, clock=lambda: 5.0)
    result = ANALYZER(make_snapshot(MIGRATIONS), CFG, ctx)
    assert result.metrics["partial"] is True
    assert result.metrics["deploy_strategy"] is None
    assert rules(result.findings) == [NO_CI.id]
    assert result.errors == ("deadline reached: release results are partial",)


def test_deadline_during_migrations(make_snapshot: Snap, context: Context) -> None:
    ctx = replace(context, deadline=1.0, clock=clock_from([0.0, 0.0, 5.0]))
    result = ANALYZER(make_snapshot(MIGRATIONS), CFG, ctx)
    assert result.metrics["partial"] is True
    assert rules(result.findings) == [NO_CI.id, BREAKING_MIGRATION.id]


def test_deadline_before_flags(make_snapshot: Snap, context: Context) -> None:
    ctx = replace(context, deadline=1.0, clock=clock_from([0.0, 0.0, 0.0, 5.0]))
    result = ANALYZER(make_snapshot(MIGRATIONS), CFG, ctx)
    assert result.metrics["partial"] is True
    assert rules(result.findings).count(BREAKING_MIGRATION.id) == 2


def test_flags_without_git_are_skipped_with_an_error(make_snapshot: Snap, context: Context) -> None:
    result = ANALYZER(make_snapshot(MIGRATIONS), CFG, context)
    assert result.errors == ("git history unavailable: stale feature flags were not checked",)
    assert STALE_FLAG.id not in rules(result.findings)
    assert "partial" not in result.metrics


def test_stale_flags_use_history_and_threshold(make_snapshot: Snap, fixed_now: datetime) -> None:
    old = int((fixed_now - timedelta(days=60)).timestamp())
    history = (Commit("1", "Ada", "a@x.invalid", old, "s", (), (FileChange("src/app.py", 1, 0),)),)
    ctx = Context(now=fixed_now, facts=StaticFacts(history=history))
    snap = make_snapshot(MIGRATIONS)
    assert STALE_FLAG.id not in rules(ANALYZER(snap, CFG, ctx).findings)
    strict = parse_config({"thresholds": {"stale_flag_days": 30}})
    found = [f for f in ANALYZER(snap, strict, ctx).findings if f.rule_id == STALE_FLAG.id]
    assert len(found) == 1
    assert "30-day" in found[0].message
    assert fixed_now.tzinfo == timezone.utc
