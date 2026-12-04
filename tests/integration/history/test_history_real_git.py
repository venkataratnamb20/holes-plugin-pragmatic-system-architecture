"""Integration tests: the ``history`` analyzer on real git repositories (incl. a shallow clone)."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch import cli
from pragmatic_arch.analyzers.history import ANALYZER
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.gitio import make_runner
from pragmatic_arch.core.model import AnalyzerResult, Severity
from pragmatic_arch.core.registry import Context
from pragmatic_arch.review import ReviewOptions, run_review

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

NOW_ISO = "2026-07-10T00:00:00Z"
NOW_DT = datetime(2026, 7, 10, tzinfo=timezone.utc)
NOW = int(NOW_DT.timestamp())
DAY = 86_400
T0 = NOW - 180 * DAY


def _git(root: Path, *args: str, when: int = T0, author: str = "Priya") -> None:
    stamp = f"@{when} +0000"
    email = f"{author.lower()}@example.invalid"
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": author,
        "GIT_COMMITTER_EMAIL": email,
        "GIT_AUTHOR_DATE": stamp,
        "GIT_COMMITTER_DATE": stamp,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "HOME": str(root.parent),
    }
    argv = ["git", "-c", "commit.gpgsign=false", "-c", "protocol.file.allow=always", *args]
    subprocess.run(argv, cwd=root, env=env, check=True, capture_output=True)


def _commit(root: Path, path: str, text: str, *, day: float, author: str, subject: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(text)
    _git(root, "add", "-A", when=T0 + int(day * DAY), author=author)
    _git(root, "commit", "-q", "-m", subject, when=T0 + int(day * DAY), author=author)


@pytest.fixture
def legacy_repo(tmp_path: Path) -> Path:
    """Three authors, an app.py hot spot, a 61-day feature branch and an open branch."""
    root = tmp_path / "vetdesk"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    authors = ("Priya", "Tomasz", "Dana")
    _commit(root, "app.py", "app = 1\n" * 30, day=0, author="Priya", subject="Import vetdesk")
    for week in range(1, 4):
        _commit(
            root, "app.py", f"route_{week} = 1\n" * 8, day=7 * week, author=authors[week % 3],
            subject=f"Feature {week}",
        )  # fmt: skip
    _git(root, "checkout", "-q", "-b", "feature/online-booking", when=T0 + 21 * DAY)
    for day in (22, 50, 80):
        _commit(
            root, "booking.py", f"slot_{day} = 1\n", day=day, author="Dana",
            subject="Online booking: slots",
        )  # fmt: skip
    _git(root, "checkout", "-q", "main", when=T0 + 81 * DAY)
    for week in range(4, 12):
        _commit(
            root, "app.py", f"route_{week} = 1\n" * 8, day=7 * week + 1, author=authors[week % 3],
            subject="Fix VAT rounding" if week == 5 else f"Feature {week}",
        )  # fmt: skip
    _git(
        root, "merge", "-q", "--no-ff", "-m", "Merge branch 'feature/online-booking'",
        "feature/online-booking", when=T0 + 83 * DAY, author="Dana",
    )  # fmt: skip
    _commit(root, "app.py", "late = 1\n", day=120, author="Priya", subject="Show vet notes")
    _git(root, "checkout", "-q", "-b", "feature/wip", when=NOW - 9 * DAY)
    _commit(root, "wip.py", "wip = 1\n", day=171, author="Tomasz", subject="WIP")
    _git(root, "checkout", "-q", "main", when=NOW - 9 * DAY)
    return root


def _review(root: Path) -> AnalyzerResult:
    ctx = Context(now=NOW_DT, git=make_runner(root))
    options = ReviewOptions(write_cache=False, with_stage=False, with_journey=False)
    report = run_review(root, parse_config({}), ctx, [ANALYZER], options)
    result = report.result("history")
    assert result is not None
    return result


def test_real_history_reports_long_branches_and_the_hotspot(legacy_repo: Path) -> None:
    result = _review(legacy_repo)
    assert result.errors == ()
    branches = {f.key: f for f in result.findings if f.rule_id == "HIS-LONG-BRANCH"}
    merged = branches["merged:feature/online-booking@" + _sha(legacy_repo, "main~1")[:7]]
    assert merged.severity is Severity.HIGH
    assert "61 days" in merged.message
    assert branches["open:feature/wip"].severity is Severity.MEDIUM
    (hot,) = [f for f in result.findings if f.rule_id == "HIS-HOTSPOT"]
    assert hot.location is not None
    assert hot.location.path == "app.py"
    metrics = result.metrics
    assert metrics["commits_90d"] == 1
    assert metrics["active_authors_90d"] == 1
    lifetimes = metrics["branch_lifetimes"]
    assert isinstance(lifetimes, dict)
    assert lifetimes["open:feature/wip"] == pytest.approx(9.0)
    dora = metrics["dora"]
    assert isinstance(dora, dict)
    assert dora["deploy_freq_per_week"] is None
    assert "mttr" in dora["missing"]


def _sha(root: Path, rev: str) -> str:
    done = subprocess.run(
        ["git", "rev-parse", rev], cwd=root, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def test_release_tags_drive_cadence_and_dora(legacy_repo: Path) -> None:
    _git(legacy_repo, "tag", "v1.0.0", "main~3", when=T0 + 60 * DAY)
    _git(legacy_repo, "tag", "-a", "v1.1.0", "-m", "1.1.0", "main", when=T0 + 121 * DAY)
    result = _review(legacy_repo)
    (cadence,) = [f for f in result.findings if f.rule_id == "HIS-CADENCE"]
    assert "2 release tags" in cadence.message
    dora = result.metrics["dora"]
    assert isinstance(dora, dict)
    assert dora["deploy_freq_per_week"] == pytest.approx(0.078, abs=1e-3)
    assert isinstance(dora["lead_time_days_p50"], float)
    assert dora["change_failure_rate"] == 0.0


def test_shallow_clone_reports_shallow_history(legacy_repo: Path, tmp_path: Path) -> None:
    clone = tmp_path / "shallow"
    _git(tmp_path, "clone", "-q", "--depth", "3", legacy_repo.as_uri(), str(clone))
    result = _review(clone)
    assert any(e.startswith("shallow history") for e in result.errors)
    assert result.metrics["active_authors_90d"] is None
    assert not [f for f in result.findings if f.key.startswith("open:")]


def test_scan_history_cli_emits_json(legacy_repo: Path) -> None:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["scan", "history", "--path", str(legacy_repo), "--format", "json", "--now", NOW_ISO],
        stdout=out,
        stderr=err,
    )
    assert code == 0, err.getvalue()
    envelope = json.loads(out.getvalue())
    results = {r["analyzer"]: r for r in envelope["result"]["results"]}
    rules = {f["rule_id"] for f in results["history"]["findings"]}
    assert {"HIS-LONG-BRANCH", "HIS-HOTSPOT", "HIS-CADENCE"} <= rules
