"""Unit tests for the pure helpers of ``pragmatic_arch.analyzers.history``."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from pragmatic_arch.analyzers import history as h
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.gitio import Commit, FileChange, GitError, Ref

NOW = 1_783_641_600  # 2026-07-10T00:00:00Z
DAY = 86_400


def mk(
    sha: str,
    ts: int,
    *,
    author: str = "Ada",
    email: str | None = None,
    subject: str = "change",
    parents: Sequence[str] = (),
    files: Sequence[str | tuple[str, int | None, int | None] | FileChange] = (),
) -> Commit:
    changes = []
    for item in files:
        if isinstance(item, FileChange):
            changes.append(item)
        elif isinstance(item, str):
            changes.append(FileChange(item, 1, 0))
        else:
            changes.append(FileChange(*item))
    mail = f"{author.lower()}@example.invalid" if email is None else email
    return Commit(sha, author, mail, ts, subject, tuple(parents), tuple(changes))


# --- subject / identity classification -------------------------------------------------


@pytest.mark.parametrize(
    "subject",
    [
        "Fix VAT rounding on invoice totals",
        "fix(api): handle null owner",
        "bugfix: wrong total",
        "Hotfix for login",
        "Online booking: fix slot times around the DST switch",
        "fixes #12",
        "Regression in patient search",
        "Fixed crash",
    ],
)
def test_fix_subjects_are_recognised(subject: str) -> None:
    assert h.is_fix_subject(subject)


@pytest.mark.parametrize(
    "subject", ["Debug endpoint and login logging", "Add prefix option", "fixture update", "Tidy"]
)
def test_non_fix_subjects_are_ignored(subject: str) -> None:
    assert not h.is_fix_subject(subject)


@pytest.mark.parametrize(
    "subject",
    [
        'Revert "Add export"',
        "Reverting the export",
        "hotfix: login",
        "Roll back deploy",
        "rollback config",
    ],
)
def test_failure_markers(subject: str) -> None:
    assert h.is_failure_marker(subject)


@pytest.mark.parametrize("subject", ["Fix typo", "Add feature", "Irreversible migration"])
def test_non_failure_markers(subject: str) -> None:
    assert not h.is_failure_marker(subject)


@pytest.mark.parametrize(
    ("name", "email"),
    [
        ("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com"),
        ("Renovate Bot", "bot@renovateapp.com"),
        ("github-actions", "41898282+github-actions[bot]@users.noreply.github.com"),
        ("someone", "ci[bot]@example.invalid"),
    ],
)
def test_bots_are_recognised(name: str, email: str) -> None:
    assert h.is_bot(name, email)


def test_humans_are_not_bots() -> None:
    assert not h.is_bot("Abbot Lee", "abbot@example.invalid")


def test_author_key_prefers_lowercased_email_then_name() -> None:
    assert h.author_key(mk("a", 1, author="Ada", email="Ada@Example.Invalid")) == (
        "ada@example.invalid"
    )
    assert h.author_key(mk("a", 1, author="Ada Lovelace", email="")) == "ada lovelace"


@pytest.mark.parametrize(
    "name",
    ["v1.2.3", "1.0", "release-2024.01", "release/3", "prod-2026-01-15", "pkg@1.2.3", "api/v2.0.1"],
)
def test_release_tags(name: str) -> None:
    assert h.is_release_tag(name)


@pytest.mark.parametrize(
    "name", ["v1.0.0-rc.1", "v2-beta", "chapter-1", "latest", "nightly-2026", "v3.0.0-preview"]
)
def test_non_release_tags(name: str) -> None:
    assert not h.is_release_tag(name)


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Merge branch 'feature/online-booking'", "feature/online-booking"),
        ("Merge pull request #12 from acme/feature-x", "feature-x"),
        ("Merge remote-tracking branch 'origin/fix-y'", "fix-y"),
        ("Merged in feature/z (pull request #3)", "feature/z"),
        ("Merge branch 'f' into 'main'", "f"),
        ('Merge branch "quoted"', "quoted"),
        ("Update readme", None),
    ],
)
def test_merged_branch_name(subject: str, expected: str | None) -> None:
    assert h.merged_branch_name(subject) == expected


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Merge branch 'main' into feature/x", True),
        ("Merge remote-tracking branch 'origin/master'", True),
        ("Merge branch 'develop'", True),
        ("Merge branch 'master' of github.com:acme/app", True),
        ("Merge branch 'feature/x'", False),
        ("Squashed work", False),
    ],
)
def test_sync_merges(subject: str, expected: bool) -> None:
    assert h.is_sync_merge(subject) is expected


@pytest.mark.parametrize(
    ("path", "noise"),
    [
        ("package-lock.json", True),
        ("web/yarn.lock", True),
        ("CHANGELOG.md", True),
        ("dist/app.min.js", True),
        ("poetry.lock", True),
        ("app.py", False),
        ("docs/history.md", False),
    ],
)
def test_noise_paths(path: str, noise: bool) -> None:
    assert h.is_noise_path(path) is noise


# --- commit sets and file statistics ----------------------------------------------------


def test_canonical_dedupes_and_orders_newest_first() -> None:
    a, b, c = mk("a", 10), mk("b", 30), mk("c", 30)
    assert [x.sha for x in h.canonical([a, c, b, a])] == ["b", "c", "a"]


def test_countable_commits() -> None:
    assert h.countable(mk("a", 1, files=["x"]))
    assert not h.countable(mk("m", 1, parents=("p", "q"), files=["x"]))
    assert not h.countable(mk("e", 1))
    big = [f"f{i}.py" for i in range(h.LARGE_COMMIT_FILES + 1)]
    assert not h.countable(mk("b", 1, files=big))
    assert not h.countable(mk("d", 1, author="dependabot[bot]", files=["pyproject.toml"]))


def test_file_stats_counts_commits_churn_and_fixes() -> None:
    commits = [
        mk("c1", 100, files=[("app.py", 10, 2), ("logo.png", None, None)]),
        mk("c2", 200, subject="Fix rounding", files=[("app.py", 3, 3)]),
        mk("m", 300, parents=("c2", "x"), subject="Merge branch 'x'"),
    ]
    stats = h.file_stats(commits)
    assert stats["app.py"] == h.FileStats("app.py", 2, 18, 1)
    assert stats["app.py"].score == 36
    assert stats["logo.png"] == h.FileStats("logo.png", 1, 0, 0)


def test_file_stats_follows_renames_to_the_latest_name() -> None:
    commits = [
        mk("c1", 100, files=[("src/a.py", 5, 0)]),
        mk("c2", 200, files=[FileChange("lib/a.py", 0, 0, "src/a.py")]),
        mk("c3", 300, files=[("lib/a.py", 2, 1)]),
        # a new file reuses the old name after the rename
        mk("c4", 400, files=[("src/a.py", 7, 0)]),
    ]
    stats = h.file_stats(commits)
    assert stats["lib/a.py"].commits == 3
    assert stats["lib/a.py"].churn == 8
    assert stats["src/a.py"] == h.FileStats("src/a.py", 1, 7, 0)


def test_file_stats_records_renames_from_mass_commits_without_counting_them() -> None:
    moved = [FileChange(f"new/f{i}.py", 0, 0, f"old/f{i}.py") for i in range(60)]
    commits = [mk("c1", 100, files=[("old/f0.py", 4, 0)]), mk("c2", 200, files=moved)]
    stats = h.file_stats(commits)
    assert stats == {"new/f0.py": h.FileStats("new/f0.py", 1, 4, 0)}


def _stats(*rows: tuple[str, int, int, int]) -> list[h.FileStats]:
    return [h.FileStats(*row) for row in rows]


def test_rank_hotspots_top_n_min_commits_and_fix_hits() -> None:
    stats = _stats(
        ("hot.py", 10, 500, 0),
        ("warm.py", 6, 100, 0),
        ("tiny.py", 2, 900, 0),  # big churn but too few commits
        ("fixed.py", 3, 10, 3),  # repeatedly fixed: kept beyond the top N
        ("gen.lock", 20, 999, 0),  # filtered by keep()
        ("binary.png", 9, 0, 0),  # no line churn
    )
    ranked = h.rank_hotspots(
        stats, top_n=1, min_commits=5, min_fixes=3, keep=lambda p: not p.endswith(".lock")
    )
    assert [s.path for s in ranked] == ["hot.py", "fixed.py"]


def test_rank_hotspots_ties_break_on_commits_then_path() -> None:
    stats = _stats(("b.py", 5, 20, 0), ("a.py", 5, 20, 0), ("c.py", 10, 10, 0))
    ranked = h.rank_hotspots(stats, top_n=3, min_commits=5, min_fixes=99, keep=lambda _: True)
    assert [s.path for s in ranked] == ["c.py", "a.py", "b.py"]


def test_rank_hotspots_zero_top_n_keeps_only_fix_hits() -> None:
    stats = _stats(("a.py", 9, 9, 0))
    assert h.rank_hotspots(stats, top_n=0, min_commits=1, min_fixes=3, keep=lambda _: True) == ()


# --- branch lifetimes -------------------------------------------------------------------


def test_find_head() -> None:
    assert h.find_head({}) is None
    a, b = mk("a", 1), mk("b", 2, parents=("a",))
    assert h.find_head({"a": a, "b": b}) == b
    c = mk("c", 3, parents=("a",))
    assert h.find_head({"a": a, "b": b, "c": c}) == c
    loop1, loop2 = mk("x", 1, parents=("y",)), mk("y", 2, parents=("x",))
    assert h.find_head({"x": loop1, "y": loop2}) is None


def test_first_parent_chain_stops_at_missing_or_repeated_commits() -> None:
    a = mk("a", 1, parents=("gone",))
    b = mk("b", 2, parents=("a",))
    assert [c.sha for c in h.first_parent_chain({"a": a, "b": b}, b)] == ["b", "a"]
    x = mk("x", 1, parents=("y",))
    y = mk("y", 2, parents=("x",))
    assert [c.sha for c in h.first_parent_chain({"x": x, "y": y}, y)] == ["y", "x"]


def _feature_history() -> list[Commit]:
    """Main: m0 - m1 - m2 - M(merge feature); feature: f1 (day 0) - f2 (day 30)."""
    return [
        mk("m0", NOW - 100 * DAY, files=["a.py"]),
        mk("f1", NOW - 90 * DAY, parents=("m0",), files=["b.py"]),
        mk("m1", NOW - 80 * DAY, parents=("m0",), files=["a.py"]),
        mk("f2", NOW - 60 * DAY, parents=("f1",), files=["b.py", "c.py"]),
        mk("m2", NOW - 40 * DAY, parents=("m1",), files=["a.py"]),
        mk(
            "M00000001",
            NOW - 29 * DAY,
            parents=("m2", "f2"),
            subject="Merge branch 'feature/online-booking'",
        ),
    ]


def test_merged_branch_lifetime_runs_from_first_unique_commit_to_merge() -> None:
    (life,) = h.merged_branches(_feature_history())
    assert life.name == "feature/online-booking"
    assert life.key == "merged:feature/online-booking@M000000"
    assert (life.first_sha, life.end_sha) == ("f1", "M00000001")
    assert life.days == pytest.approx(61.0)
    assert (life.commits, life.files, life.merged, life.complete) == (2, 2, True, True)


def test_sync_merges_are_skipped_but_claim_their_commits() -> None:
    commits = [
        *_feature_history(),
        mk("u1", NOW - 20 * DAY, parents=("m2",), files=["x.py"]),
        mk(
            "S",
            NOW - 10 * DAY,
            parents=("M00000001", "u1"),
            subject="Merge branch 'main' of github.com:acme/app",
        ),
        mk("g1", NOW - 9 * DAY, parents=("u1",), files=["y.py"]),
        mk("N", NOW - 8 * DAY, parents=("S", "g1"), subject="Merge branch 'fix/y'"),
    ]
    lives = {life.name: life for life in h.merged_branches(commits)}
    assert set(lives) == {"feature/online-booking", "fix/y"}
    assert lives["fix/y"].first_sha == "g1"  # u1 was claimed by the sync merge
    assert lives["fix/y"].days == pytest.approx(1.0)


def test_stacked_branch_counts_only_its_own_commits() -> None:
    commits = [
        mk("m0", 0),
        mk("a1", 1 * DAY, parents=("m0",)),
        mk("a2", 2 * DAY, parents=("a1",)),
        mk("b1", 3 * DAY, parents=("a2",)),
        mk("MA", 4 * DAY, parents=("m0", "a2"), subject="Merge branch 'a'"),
        mk("MB", 5 * DAY, parents=("MA", "b1"), subject="Merge branch 'b'"),
    ]
    lives = {life.name: life for life in h.merged_branches(commits)}
    assert lives["a"].days == pytest.approx(3.0)
    assert lives["b"].first_sha == "b1"
    assert lives["b"].days == pytest.approx(2.0)


def test_merged_branch_reaching_outside_the_window_is_a_lower_bound() -> None:
    commits = [
        mk("f1", 10 * DAY, parents=("outside",)),
        mk("m1", 11 * DAY, parents=("old-main",)),
        mk("MERGE01", 20 * DAY, parents=("m1", "f1"), subject="Merge pull request #7 from a/b"),
    ]
    (life,) = h.merged_branches(commits)
    assert life.name == "b"
    assert not life.complete
    assert life.days == pytest.approx(10.0)


def test_merges_without_unique_commits_and_octopus_and_unnamed_merges() -> None:
    commits = [
        mk("m0", 0),
        mk("x1", 1 * DAY, parents=("m0",)),
        mk("y1", 2 * DAY, parents=("m0",)),
        mk("OCTOPUS", 5 * DAY, parents=("m0", "x1", "y1"), subject="Octopus"),
        mk("AGAIN", 6 * DAY, parents=("OCTOPUS", "x1"), subject="Merge branch 'x'"),
    ]
    (life,) = h.merged_branches(commits)
    assert life.name == "merge-OCTOPUS"
    assert life.first_sha == "x1"
    assert life.days == pytest.approx(4.0)


def test_lifetime_is_never_negative() -> None:
    commits = [
        mk("m0", 0),
        mk("f1", 9 * DAY, parents=("m0",)),
        mk("M", 1 * DAY, parents=("m0", "f1"), subject="Merge branch 'clock-skew'"),
    ]
    (life,) = h.merged_branches(commits)
    assert life.days == 0.0


def test_merged_branches_of_empty_history() -> None:
    assert h.merged_branches([]) == ()


def _ref(name: str, sha: str, ts: int = NOW) -> Ref:
    return Ref(name, sha, ts)


def test_pick_base_prefers_local_mainline_then_remote() -> None:
    local = (_ref("feature", "f"), _ref("master", "m"), _ref("main", "n"))
    assert h.pick_base(local, ()) == _ref("main", "n")
    assert h.pick_base((_ref("trunk", "t"),), (_ref("origin/main", "o"),)) == _ref("trunk", "t")
    assert h.pick_base((), (_ref("upstream/master", "u"), _ref("origin/master", "o"))) == _ref(
        "origin/master", "o"
    )
    assert h.pick_base((_ref("feature", "f"),), ()) is None


def test_select_open_refs_filters_dedupes_sorts_and_limits() -> None:
    local = (
        _ref("feature/a", "a1", NOW - 1 * DAY),
        _ref("main", "base", NOW),
        _ref("gh-pages", "g", NOW),
        _ref("old", "o", NOW - 400 * DAY),
        _ref("same-as-base", "base", NOW),
    )
    remote = (
        _ref("origin/feature/a", "a2", NOW),  # same short name as a local branch
        _ref("origin/feature/b", "b1", NOW - 2 * DAY),
        _ref("origin/feature/c", "b1", NOW - 2 * DAY),  # same sha as feature/b
        _ref("origin/main", "x", NOW),
        _ref("origin/develop", "d", NOW - 3 * DAY),
        _ref("origin/dependabot/pip/flask-3.1", "bot", NOW),
        _ref("origin/renovate/all", "bot2", NOW),
    )
    chosen = h.select_open_refs(local, remote, base_sha="base", since=NOW - 365 * DAY, limit=3)
    assert [r.name for r in chosen] == ["feature/a", "origin/feature/b", "origin/develop"]
    assert h.select_open_refs(local, remote, base_sha="base", since=0, limit=0) == ()


def test_parse_branch_log() -> None:
    text = "abc 100\nbad line\ndef notanumber\n\nghi 50\n"
    assert h.parse_branch_log(text) == (("abc", 100), ("ghi", 50))


class _Run:
    def __init__(self, answers: dict[str, str | GitError]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, args: Sequence[str]) -> str:
        self.calls.append(tuple(args))
        answer = self.answers[args[-1]]
        if isinstance(answer, GitError):
            raise answer
        return answer


def test_open_branch_ages_measure_from_first_unique_commit() -> None:
    run = _Run(
        {
            "base..t1": f"c2 {NOW - 2 * DAY}\nc1 {NOW - 20 * DAY}\n",
            "base..t2": "",  # already merged
            "base..t3": GitError("boom"),
            "base..t4": f"z {NOW + DAY}\n",  # clock skew
        }
    )
    refs = (_ref("one", "t1"), _ref("two", "t2"), _ref("three", "t3"), _ref("four", "t4"))
    lives, errors, partial = h.open_branch_ages(run, refs, base="base", now=NOW)
    assert [life.name for life in lives] == ["one", "four"]
    assert lives[0].key == "open:one"
    assert lives[0].days == pytest.approx(20.0)
    assert (lives[0].first_sha, lives[0].commits, lives[0].merged) == ("c1", 2, False)
    assert lives[0].last == NOW - 2 * DAY
    assert lives[1].days == 0.0
    assert errors == ("branch three: boom",)
    assert not partial
    assert run.calls[0][0] == "log"


def test_open_branch_ages_stop_at_the_deadline() -> None:
    run = _Run({"HEAD..t1": f"c1 {NOW - DAY}\n"})
    lives, errors, partial = h.open_branch_ages(
        run, (_ref("one", "t1"), _ref("two", "t2")), base="HEAD", now=NOW, expired=lambda: True
    )
    assert (lives, errors, partial) == ((), (), True)


# --- cadence and DORA -----------------------------------------------------------------


def test_release_tags_filters_dedupes_by_commit_and_sorts() -> None:
    tags = (
        _ref("v1.1.0", "b", 200),
        _ref("v1.0", "a", 100),
        _ref("v1.0.0", "a", 100),
        _ref("v2.0.0-rc.1", "c", 300),
        _ref("docs", "d", 50),
    )
    assert [t.name for t in h.release_tags(tags)] == ["v1.0", "v1.1.0"]


def test_observed_span_is_clamped_between_a_month_and_a_year() -> None:
    assert h.observed_days(NOW, earliest=NOW - 10 * DAY) == 30.0
    assert h.observed_days(NOW, earliest=NOW - 100 * DAY) == pytest.approx(100.0)
    assert h.observed_days(NOW, earliest=0) == 365.0
    assert h.observed_days(NOW, earliest=None) == 365.0


def test_median_gap_days() -> None:
    assert h.median_gap_days([]) is None
    assert h.median_gap_days([5]) is None
    assert h.median_gap_days([0, 10 * DAY, 40 * DAY]) == pytest.approx(20.0)


def test_lead_times_from_commit_to_first_release_tag_containing_it() -> None:
    commits = [
        mk("c1", 0),
        mk("c2", 2 * DAY, parents=("c1",)),
        mk("M", 3 * DAY, parents=("c2", "s1"), subject="Merge branch 's'"),
        mk("s1", 1 * DAY, parents=("c1",)),
        mk("c3", 10 * DAY, parents=("M",)),
        mk("c4", 20 * DAY, parents=("c3",)),  # never released
    ]
    tags = (_ref("v1", "M", 4 * DAY), _ref("v2", "c3", 12 * DAY), _ref("vX", "elsewhere", 5))
    assert sorted(h.lead_times_days(commits, tags)) == pytest.approx([2.0, 2.0, 3.0, 4.0])


def test_lead_times_clamp_negative_values() -> None:
    commits = [mk("c1", 10 * DAY)]
    assert h.lead_times_days(commits, (_ref("v1", "c1", 0),)) == (0.0,)


def test_change_failure_rate() -> None:
    assert h.change_failure_rate([], [1], window_s=DAY) is None
    deploys = [0, 10 * DAY, 20 * DAY, 30 * DAY]
    markers = [DAY // 2, 20 * DAY, 25 * DAY]  # 20d marker is not *after* the 20d deploy
    assert h.change_failure_rate(deploys, markers, window_s=7 * DAY) == pytest.approx(0.5)


def test_parse_incidents_accepts_common_column_names_and_formats() -> None:
    text = (
        "id,Started,resolved_at\n"
        "1,2026-01-01T00:00:00Z,2026-01-01T03:00:00Z\n"
        "2,2026-02-01 10:00:00,2026-02-01 11:30:00\n"
        "3,2026-03-01T00:00:00+02:00,2026-03-01T00:00:00+01:00\n"
        "4,not a date,2026-03-01T00:00:00Z\n"
        "5,2026-04-01T00:00:00Z,2026-03-01T00:00:00Z\n"
        "6,,\n"
        "7\n"
    )
    incidents = h.parse_incidents(text)
    assert [(end - start) / 3600 for start, end in incidents] == [3.0, 1.5, 1.0]


def test_parse_incidents_without_usable_columns_or_broken_csv() -> None:
    assert h.parse_incidents("when,what\n2026-01-01,x\n") == ()
    assert h.parse_incidents("") == ()
    huge = "start,end\n" + '"' + "x" * 200_000 + '",y\n'
    assert h.parse_incidents(huge) == ()


def _dora(**kwargs: object) -> dict[str, object]:
    base: dict[str, object] = {
        "commits": (),
        "tags": (),
        "now": NOW,
        "start": NOW - 365 * DAY,
        "span_days": 365.0,
        "shallow": False,
        "incidents": None,
        "cfr_window_s": 7 * DAY,
        "incidents_path": "docs/architecture/incidents.csv",
    }
    base.update(kwargs)
    return h.dora_metrics(**base)  # type: ignore[arg-type]


def test_dora_reports_all_four_fields_with_missing_reasons() -> None:
    dora = _dora()
    assert {k: dora[k] for k in h.DORA_FIELDS} == dict.fromkeys(h.DORA_FIELDS)
    missing = dora["missing"]
    assert isinstance(missing, dict)
    assert set(missing) == set(h.DORA_FIELDS)
    assert "incidents.csv" in missing["mttr"]


def test_dora_from_release_tags() -> None:
    commits = [
        mk("c1", NOW - 30 * DAY),
        mk("c2", NOW - 20 * DAY, parents=("c1",), subject='Revert "c1"'),
        mk("c3", NOW - 5 * DAY, parents=("c2",)),
    ]
    tags = (
        _ref("v1", "c1", NOW - 25 * DAY),
        _ref("v2", "c2", NOW - 19 * DAY),
        _ref("v3", "c3", NOW - 1 * DAY),
        _ref("v0", "old", NOW - 400 * DAY),
    )
    incidents = ((NOW - 10 * DAY, NOW - 10 * DAY + 7200), (NOW - 500 * DAY, NOW - 499 * DAY))
    dora = _dora(commits=commits, tags=tags, span_days=70.0, incidents=incidents)
    assert dora["deploy_freq_per_week"] == pytest.approx(0.3)
    assert dora["lead_time_days_p50"] == pytest.approx(4.0)
    assert dora["change_failure_rate"] == pytest.approx(0.333)
    assert dora["mttr"] == pytest.approx(2.0)
    assert dora["missing"] == {}


def test_dora_from_deploy_like_merges_when_there_are_no_release_tags() -> None:
    commits = [
        mk("c1", NOW - 30 * DAY),
        mk("r1", NOW - 29 * DAY, parents=("c1",)),
        mk("M", NOW - 28 * DAY, parents=("c1", "r1"), subject="Merge branch 'release/1.4'"),
        mk("N", NOW - 27 * DAY, parents=("M", "x"), subject="Merge branch 'feature/x'"),
    ]
    dora = _dora(commits=commits, span_days=35.0, incidents=())
    assert dora["deploy_freq_per_week"] == pytest.approx(0.2)
    assert dora["lead_time_days_p50"] is None
    assert dora["change_failure_rate"] == 0.0
    missing = dora["missing"]
    assert isinstance(missing, dict)
    assert set(missing) == {"lead_time_days_p50", "mttr"}
    assert "no incidents" in missing["mttr"]


def test_dora_with_tags_outside_the_window_reports_zero_deploys() -> None:
    dora = _dora(tags=(_ref("v1", "a", NOW - 400 * DAY),))
    assert dora["deploy_freq_per_week"] == 0.0
    missing = dora["missing"]
    assert isinstance(missing, dict)
    assert "no deployments" in missing["change_failure_rate"]


def test_dora_is_conservative_on_shallow_history() -> None:
    commits = [mk("c1", NOW - 3 * DAY)]
    dora = _dora(commits=commits, tags=(_ref("v1", "c1", NOW - 2 * DAY),), shallow=True)
    assert dora["deploy_freq_per_week"] is not None
    assert dora["lead_time_days_p50"] is None
    assert dora["change_failure_rate"] is None
    missing = dora["missing"]
    assert isinstance(missing, dict)
    assert "shallow" in missing["lead_time_days_p50"]
    assert "shallow" in missing["change_failure_rate"]


# --- areas, silos, co-change, churn, activity --------------------------------------------


MODULES = ModuleMap({"billing": ("src/billing/**",), "catalog": ("src/catalog",)})


def test_area_of_prefers_modules_then_top_level_directories() -> None:
    assert h.area_of("src/billing/api.py", MODULES) == ("billing", "src/billing")
    assert h.area_of("docs/a.md", MODULES) == ("docs/", "docs")
    assert h.area_of("README.md", MODULES) is None


def _owned(count: int, author: str, path: str, start: int = 0) -> list[Commit]:
    return [
        mk(f"{author}{start + i}", start + i, author=author, files=[path]) for i in range(count)
    ]


def test_silo_when_one_author_wrote_most_commits_of_an_area() -> None:
    commits = [
        *_owned(19, "Ada", "src/billing/a.py"),
        *_owned(1, "Bob", "src/billing/b.py", 100),
        *_owned(5, "Bob", "docs/x.md", 200),
        *_owned(3, "dependabot[bot]", "src/billing/deps.txt", 300),
    ]
    (silo,) = h.silos(commits, MODULES, share=0.8, min_commits=20)
    assert (silo.area, silo.path, silo.author, silo.owned, silo.total) == (
        "billing",
        "src/billing",
        "Ada",
        19,
        20,
    )
    assert silo.share == pytest.approx(0.95)


def test_no_silo_below_volume_share_or_with_a_single_author() -> None:
    few = [*_owned(18, "Ada", "src/billing/a.py"), *_owned(1, "Bob", "x/y.py", 50)]
    assert h.silos(few, MODULES, share=0.8, min_commits=20) == ()
    shared = [*_owned(15, "Ada", "src/billing/a.py"), *_owned(5, "Bob", "src/billing/b.py", 50)]
    assert h.silos(shared, MODULES, share=0.8, min_commits=20) == ()
    solo = _owned(30, "Ada", "src/billing/a.py")
    assert h.silos(solo, MODULES, share=0.8, min_commits=20) == ()


def test_cochange_pairs_above_share_and_support() -> None:
    both = [
        mk(f"b{i}", i, files=["src/billing/a.py", "src/catalog/b.py", "README.md"])
        for i in range(5)
    ]
    alone = [mk(f"a{i}", 10 + i, files=["src/billing/a.py"]) for i in range(5)]
    big = [mk("big", 99, files=[f"src/billing/{i}.py" for i in range(60)] + ["src/catalog/z"])]
    (pair,) = h.cochange([*both, *alone, *big], MODULES, share=0.3, min_support=5)
    assert (pair.a, pair.b, pair.both, pair.either) == ("billing", "catalog", 5, 10)
    assert pair.share == pytest.approx(0.5)
    assert h.cochange([*both, *alone], MODULES, share=0.5, min_support=5) == ()
    assert h.cochange(both[:4], MODULES, share=0.3, min_support=5) == ()


def test_module_churn_sums_file_churn_per_module() -> None:
    stats = _stats(("src/billing/a.py", 2, 10, 0), ("src/billing/b.py", 1, 5, 0), ("x.py", 1, 9, 0))
    assert h.module_churn(stats, MODULES) == {"billing": 15}


def test_activity_counts_commits_and_human_authors_in_the_window() -> None:
    commits = [
        mk("a", NOW - 10 * DAY, author="Ada"),
        mk("b", NOW - 20 * DAY, author="Bob"),
        mk("c", NOW - 30 * DAY, author="dependabot[bot]"),
        mk("d", NOW - 100 * DAY, author="Cy"),
        mk("e", NOW + DAY, author="Dee"),
    ]
    assert h.activity(commits, now=NOW, days=90) == (3, 2)


def test_is_shallow() -> None:
    assert h.is_shallow(lambda _args: "true\n")
    assert not h.is_shallow(lambda _args: "false\n")

    def broken(_args: Sequence[str]) -> str:
        raise GitError("old git")

    assert not h.is_shallow(broken)
