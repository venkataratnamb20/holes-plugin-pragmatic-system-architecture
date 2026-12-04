"""Unit tests for the ``history`` analyzer entry point (fake git + StaticFacts)."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from pragmatic_arch.analyzers import history as h
from pragmatic_arch.analyzers.history import ANALYZER
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import RepoSnapshot, snapshot_from_texts
from pragmatic_arch.core.gitio import Commit, FileChange, GitError, Ref, format_refs
from pragmatic_arch.core.metrics import unknown_keys
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity
from pragmatic_arch.core.registry import Context

NOW_DT = datetime(2026, 7, 10, tzinfo=timezone.utc)
NOW = int(NOW_DT.timestamp())
DAY = 86_400
AUTHORS = ("Priya", "Tomasz", "Dana")


def mk(
    sha: str,
    ts: int,
    *,
    author: str = "Ada",
    subject: str = "change",
    parents: Sequence[str] = (),
    files: Sequence[str | tuple[str, int, int]] = (),
) -> Commit:
    changes = tuple(FileChange(f, 3, 1) if isinstance(f, str) else FileChange(*f) for f in files)
    return Commit(
        sha, author, f"{author.lower()}@example.invalid", ts, subject, tuple(parents), changes
    )


class FakeRepo:
    """A fake GitRunner serving shallow status, refs and ``base..tip`` ranges."""

    def __init__(
        self,
        *,
        shallow: bool = False,
        tags: Iterable[Ref] = (),
        local: Iterable[Ref] = (),
        remote: Iterable[Ref] = (),
        ranges: Mapping[str, str] | None = None,
        fail: Iterable[str] = (),
    ) -> None:
        self.shallow = shallow
        self.refs = {
            "refs/tags": tuple(tags),
            "refs/heads": tuple(local),
            "refs/remotes": tuple(remote),
        }
        self.ranges = dict(ranges or {})
        self.fail = frozenset(fail)
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, args: Sequence[str]) -> str:
        self.calls.append(tuple(args))
        if args[0] in self.fail or args[-1] in self.fail:
            raise GitError(f"{args[-1]} unavailable")
        if args[0] == "rev-parse":
            return "true\n" if self.shallow else "false\n"
        if args[0] == "for-each-ref":
            return format_refs(self.refs[args[-1]])
        return self.ranges.get(args[-1], "")


def legacy_history() -> list[Commit]:
    """A legacy-like history: 3 authors, app.py hot spot, a 61-day feature branch."""
    t0 = NOW - 180 * DAY
    commits: list[Commit] = []
    parent: tuple[str, ...] = ()
    for i in range(12):  # weekly mainline commits, all touching app.py
        sha = f"m{i:02d}"
        files: list[str | tuple[str, int, int]] = [("app.py", 30, 10)]
        if i % 4 == 0:
            files.append(("billing.py", 4, 1))
        subject = "Fix VAT rounding" if i == 5 else f"Feature {i}"
        commits.append(
            mk(
                sha,
                t0 + 7 * i * DAY,
                author=AUTHORS[i % 3],
                subject=subject,
                parents=parent,
                files=files,
            )
        )
        parent = (sha,)
    commits += [
        mk("f1", t0 + 22 * DAY, author="Dana", parents=("m03",), files=["booking.py", "app.py"]),
        mk("f2", t0 + 50 * DAY, author="Dana", parents=("f1",), files=["booking.py"]),
        mk("f3", t0 + 80 * DAY, author="Dana", parents=("f2",), files=["app.py"]),
        mk(
            "merge01",
            t0 + 83 * DAY,
            author="Dana",
            subject="Merge branch 'feature/online-booking'",
            parents=("m11", "f3"),
        ),
        mk("m12", NOW - 60 * DAY, author="Priya", parents=("merge01",), files=["app.py"]),
        mk("m13", NOW - 7 * DAY, author="Priya", parents=("m12",), files=["reports.py"]),
    ]
    return commits


SNAPSHOT_FILES = dict.fromkeys(
    ("app.py", "billing.py", "booking.py", "reports.py", "README.md"), "x\n"
)


def run(
    commits: Sequence[Commit],
    *,
    git: FakeRepo | None = None,
    modules: ModuleMap | None = None,
    files: Mapping[str, str] | None = None,
    config: Mapping[str, object] | None = None,
    snap: RepoSnapshot | None = None,
    deadline: float | None = None,
    clock: Callable[[], float] | None = None,
) -> AnalyzerResult:
    facts = StaticFacts(modules=modules or ModuleMap(), history=tuple(commits))
    ctx = Context(now=NOW_DT, git=git if git is not None else FakeRepo(), facts=facts)
    if deadline is not None:
        ctx = replace(ctx, deadline=deadline, clock=clock or (lambda: 0.0))
    snapshot = snap or snapshot_from_texts(dict(SNAPSHOT_FILES if files is None else files))
    return ANALYZER(snapshot, parse_config(config or {}), ctx)


def by_rule(result: AnalyzerResult, rule_id: str) -> list[Finding]:
    return [f for f in result.findings if f.rule_id == rule_id]


def test_spec_declares_rules_steps_and_thresholds() -> None:
    assert ANALYZER.name == "history"
    assert ANALYZER.steps == (5, 7)
    assert ANALYZER.needs_git
    assert {r.id for r in ANALYZER.rules} == {
        "HIS-HOTSPOT",
        "HIS-LONG-BRANCH",
        "HIS-CADENCE",
        "HIS-SILO",
        "HIS-COCHANGE",
    }
    assert ANALYZER.rule("HIS-CADENCE").severity is Severity.INFO
    assert ANALYZER.rule("HIS-COCHANGE").category == "change-coupling"
    assert ANALYZER.rule("HIS-SILO").added
    assert ANALYZER.threshold(parse_config({}), "branch_max_age_days") == 2


def test_without_git_reports_an_error_and_no_findings() -> None:
    facts = StaticFacts(history=tuple(legacy_history()))
    result = ANALYZER(snapshot_from_texts({}), parse_config({}), Context(now=NOW_DT, facts=facts))
    assert result.findings == ()
    assert result.errors == ("skipped: needs a git repository",)
    dora = result.metrics["dora"]
    assert isinstance(dora, dict)
    assert set(h.DORA_FIELDS) <= set(dora)


def test_legacy_like_history_reports_hotspot_long_branch_and_cadence() -> None:
    result = run(legacy_history())
    (hot,) = by_rule(result, "HIS-HOTSPOT")
    assert hot.location is not None
    assert hot.location.path == "app.py"
    assert hot.severity is Severity.LOW
    assert "15 commits" in hot.message
    (branch,) = by_rule(result, "HIS-LONG-BRANCH")
    assert branch.severity is Severity.HIGH
    assert branch.location is None
    assert branch.key == "merged:feature/online-booking@merge01"
    assert "61 days" in branch.message
    assert branch.evidence == "f1..merge01"
    (cadence,) = by_rule(result, "HIS-CADENCE")
    assert cadence.severity is Severity.INFO
    assert "No release tags" in cadence.message
    assert by_rule(result, "HIS-SILO") == []
    assert result.errors == ()
    metrics = result.metrics
    assert metrics["commits_90d"] == 2
    assert metrics["active_authors_90d"] == 1
    assert metrics["releases_per_month"] is None
    assert metrics["branch_lifetimes"] == {"merged:feature/online-booking@merge01": 61.0}
    hotspots = metrics["hotspots"]
    assert isinstance(hotspots, list)
    assert hotspots[0] == {"path": "app.py", "commits": 15, "churn": 492}
    assert metrics["module_churn"] == {}
    assert metrics["cochange_pairs"] == []
    assert unknown_keys("history", metrics) == ()
    assert "partial" not in metrics


def test_short_branches_and_frequent_releases_are_quiet() -> None:
    commits = [
        mk("m0", NOW - 40 * DAY, files=["a.py"]),
        mk("f1", NOW - 39 * DAY, parents=("m0",), files=["b.py"]),
        mk("M", NOW - 38 * DAY, parents=("m0", "f1"), subject="Merge pull request #1 from a/b"),
    ]
    tags = [Ref(f"v1.{i}", f"t{i}", NOW - i * 7 * DAY) for i in range(5)]
    result = run(commits, git=FakeRepo(tags=tags))
    assert result.findings == ()
    assert result.metrics["releases_per_month"] == pytest.approx(3.8)


def test_rare_release_tags_are_reported_as_info() -> None:
    commits = [mk("m0", NOW - 300 * DAY, files=["a.py"])]
    tags = [Ref("v1.0.0", "m0", NOW - 300 * DAY), Ref("v1.1.0", "m0x", NOW - 100 * DAY)]
    result = run(commits, git=FakeRepo(tags=tags))
    (cadence,) = by_rule(result, "HIS-CADENCE")
    assert "2 release tags" in cadence.message
    assert "median gap 200 days" in cadence.message
    assert result.metrics["releases_per_month"] == pytest.approx(0.2)


def test_release_tags_older_than_the_window_mean_no_recent_release() -> None:
    commits = [mk("m0", NOW - 200 * DAY, files=["a.py"])]
    tags = [Ref("v0.9", "old", NOW - 500 * DAY)]
    result = run(commits, git=FakeRepo(tags=tags))
    (cadence,) = by_rule(result, "HIS-CADENCE")
    assert "No release tag in the last" in cadence.message
    assert "v0.9" in cadence.message
    assert result.metrics["releases_per_month"] == 0.0


def test_young_history_without_tags_is_not_judged() -> None:
    result = run([mk("m0", NOW - 20 * DAY, files=["a.py"])])
    assert by_rule(result, "HIS-CADENCE") == []


def test_open_branch_measured_against_the_mainline() -> None:
    commits = legacy_history()
    local = [Ref("main", "m13", NOW - 7 * DAY), Ref("feature/wip", "w2", NOW - DAY)]
    remote = [Ref("origin/stale", "s1", NOW - 3 * DAY)]
    ranges = {
        "m13..w2": f"w2 {NOW - DAY}\nw1 {NOW - 9 * DAY}\n",
        "m13..s1": f"s1 {NOW - DAY - DAY // 2}\n",
    }
    result = run(commits, git=FakeRepo(local=local, remote=remote, ranges=ranges))
    branches = {f.key: f for f in by_rule(result, "HIS-LONG-BRANCH")}
    assert set(branches) == {"merged:feature/online-booking@merge01", "open:feature/wip"}
    wip = branches["open:feature/wip"]
    assert wip.severity is Severity.MEDIUM
    assert "9 days" in wip.message
    assert "main" in wip.message
    assert wip.evidence == "feature/wip since w1"
    lifetimes = result.metrics["branch_lifetimes"]
    assert isinstance(lifetimes, dict)
    assert lifetimes["open:feature/wip"] == 9.0
    assert lifetimes["open:origin/stale"] == 1.5


def test_open_branches_fall_back_to_head_without_a_mainline_ref() -> None:
    git = FakeRepo(local=[Ref("topic", "t1", NOW)], ranges={"HEAD..t1": f"t1 {NOW - 5 * DAY}\n"})
    result = run(legacy_history(), git=git)
    (wip,) = [f for f in by_rule(result, "HIS-LONG-BRANCH") if f.key.startswith("open:")]
    assert "HEAD" in wip.message


def test_shallow_clone_is_reported_and_conservative() -> None:
    authors = itertools.cycle(
        ["Ada", "Ada", "Ada", "Ada", "Ada", "Ada", "Ada", "Ada", "Ada", "Bob"]
    )
    commits = [
        mk(f"c{i}", NOW - i * DAY, author=next(authors), files=["src/a.py"]) for i in range(30)
    ]
    git = FakeRepo(shallow=True, local=[Ref("topic", "t1", NOW)], ranges={"HEAD..t1": "t1 0\n"})
    result = run(commits, git=git, files={"src/a.py": "x\n"})
    assert any(e.startswith("shallow history") for e in result.errors)
    assert result.metrics["active_authors_90d"] is None
    assert result.metrics["commits_90d"] is None
    assert by_rule(result, "HIS-SILO") == []
    assert by_rule(result, "HIS-CADENCE") == []
    assert not [c for c in git.calls if c[0] == "log"]
    dora = result.metrics["dora"]
    assert isinstance(dora, dict)
    assert dora["lead_time_days_p50"] is None


def test_silo_and_cochange_are_reported_per_module() -> None:
    modules = ModuleMap({"billing": ("src/billing/**",), "catalog": ("src/catalog/**",)})
    commits = [
        mk(
            f"c{i}",
            NOW - (i + 1) * DAY,
            author="Bob" if i == 0 else "Ada",
            files=["src/billing/a.py", "src/catalog/b.py"],
        )
        for i in range(20)
    ]
    files = {"src/billing/a.py": "x\n", "src/catalog/b.py": "y\n"}
    result = run(commits, modules=modules, files=files)
    silos = by_rule(result, "HIS-SILO")
    assert [(f.location.path if f.location else None) for f in silos] == [
        "src/billing",
        "src/catalog",
    ]
    assert "95%" in silos[0].message
    (pair,) = by_rule(result, "HIS-COCHANGE")
    assert pair.key == "billing<->catalog"
    assert "20 of 20" in pair.message
    assert result.metrics["cochange_pairs"] == [["billing", "catalog"]]
    assert result.metrics["module_churn"] == {"billing": 80, "catalog": 80}


def test_repeatedly_fixed_files_are_medium_hotspots() -> None:
    commits = [
        mk(f"c{i}", NOW - i * DAY, subject="fix: totals" if i < 3 else "feat", files=["pay.py"])
        for i in range(6)
    ]
    result = run(commits, files={"pay.py": "x\n"})
    (hot,) = by_rule(result, "HIS-HOTSPOT")
    assert hot.severity is Severity.MEDIUM
    assert "3 of them fixes" in hot.message


def test_hotspots_skip_deleted_files_unless_the_listing_is_incomplete() -> None:
    commits = [mk(f"c{i}", NOW - i * DAY, files=["gone.py"]) for i in range(6)]
    assert by_rule(run(commits, files={"other.py": "x\n"}), "HIS-HOTSPOT") == []
    truncated = replace(snapshot_from_texts({"other.py": "x\n"}), truncated=True)
    assert len(by_rule(run(commits, snap=truncated), "HIS-HOTSPOT")) == 1
    assert len(by_rule(run(commits, files={}), "HIS-HOTSPOT")) == 1


def test_configured_thresholds_are_respected() -> None:
    result = run(legacy_history(), config={"thresholds": {"branch_max_age_days": 100}})
    assert by_rule(result, "HIS-LONG-BRANCH") == []
    result = run(legacy_history(), config={"thresholds": {"branch_high_age_days": 90}})
    (branch,) = by_rule(result, "HIS-LONG-BRANCH")
    assert branch.severity is Severity.MEDIUM


def test_branch_findings_are_capped_but_metrics_keep_every_lifetime() -> None:
    commits = [mk("m0", NOW - 300 * DAY)]
    head = "m0"
    for i in range(h.MAX_BRANCH_FINDINGS + 2):
        start = NOW - 290 * DAY + i * 20 * DAY
        commits.append(mk(f"f{i}", start, parents=("m0",)))
        merge = f"merge{i:02d}"
        commits.append(
            mk(
                merge,
                start + (5 + i) * DAY,
                parents=(head, f"f{i}"),
                subject=f"Merge branch 'b{i}'",
            )
        )
        head = merge
    result = run(commits)
    found = by_rule(result, "HIS-LONG-BRANCH")
    assert len(found) == h.MAX_BRANCH_FINDINGS
    assert "merged:b0@merge00" not in {f.key for f in found}  # the shortest ones drop out
    lifetimes = result.metrics["branch_lifetimes"]
    assert isinstance(lifetimes, dict)
    assert len(lifetimes) == h.MAX_BRANCH_FINDINGS + 2


def test_git_errors_on_refs_are_reported_not_raised() -> None:
    git = FakeRepo(fail=("refs/tags", "refs/heads"))
    result = run(legacy_history(), git=git)
    assert any("tags" in e for e in result.errors)
    assert any("branches" in e for e in result.errors)
    assert by_rule(result, "HIS-LONG-BRANCH")


def test_empty_history_is_reported() -> None:
    result = run([])
    assert result.findings == ()
    assert result.errors == ("no commits in the history window",)
    assert result.metrics["commits_90d"] == 0


def test_incident_records_feed_mttr() -> None:
    files = {
        **SNAPSHOT_FILES,
        "docs/architecture/incidents.csv": "start,end\n2026-06-01T10:00:00Z,2026-06-01T14:00:00Z\n",
    }
    dora = run(legacy_history(), files=files).metrics["dora"]
    assert isinstance(dora, dict)
    assert dora["mttr"] == pytest.approx(4.0)
    assert "mttr" not in dora["missing"]


def test_deadline_before_start_returns_partial_defaults() -> None:
    result = run(legacy_history(), deadline=1.0, clock=lambda: 2.0)
    assert result.findings == ()
    assert result.metrics["partial"] is True
    assert any("time budget" in e for e in result.errors)
    dora = result.metrics["dora"]
    assert isinstance(dora, dict)
    assert set(dora["missing"]) == set(h.DORA_FIELDS)


def test_deadline_inside_the_branch_phase_keeps_earlier_results() -> None:
    ticks = itertools.chain([0.0, 0.0, 0.0], itertools.repeat(5.0))
    git = FakeRepo(local=[Ref("topic", "t1", NOW)], ranges={"HEAD..t1": f"t1 {NOW - 9 * DAY}\n"})
    result = run(legacy_history(), git=git, deadline=1.0, clock=lambda: next(ticks))
    assert result.metrics["partial"] is True
    assert by_rule(result, "HIS-HOTSPOT")
    assert not [c for c in git.calls if c[0] == "log"]


def test_open_branches_active_ones_are_high_and_stale_ones_medium() -> None:
    local = [Ref("main", "m13", NOW - 7 * DAY), Ref("active", "a2", NOW), Ref("stale", "s2", NOW)]
    ranges = {
        "m13..a2": f"a2 {NOW - DAY}\na1 {NOW - 20 * DAY}\n",
        "m13..s2": f"s2 {NOW - 40 * DAY}\ns1 {NOW - 50 * DAY}\n",
    }
    result = run(legacy_history(), git=FakeRepo(local=local, ranges=ranges))
    branches = {f.key: f for f in by_rule(result, "HIS-LONG-BRANCH")}
    assert branches["open:active"].severity is Severity.HIGH
    assert "stale" not in branches["open:active"].message
    stale = branches["open:stale"]
    assert stale.severity is Severity.MEDIUM
    assert "stale: last commit 40 days ago" in stale.message


def test_bot_commits_do_not_make_hotspots() -> None:
    commits = [
        mk(f"c{i}", NOW - i * DAY, author="dependabot[bot]", files=["pyproject.toml"])
        for i in range(8)
    ]
    result = run(commits, files={"pyproject.toml": "x\n"})
    assert by_rule(result, "HIS-HOTSPOT") == []
