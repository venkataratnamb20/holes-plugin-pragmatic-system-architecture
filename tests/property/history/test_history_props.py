"""Property-based tests for the ``history`` analyzer (Hypothesis)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.analyzers import history as h
from pragmatic_arch.analyzers.history import ANALYZER
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.gitio import Commit, FileChange, GitError, Ref, format_refs
from pragmatic_arch.core.model import CATEGORIES
from pragmatic_arch.core.registry import Context

NOW_DT = datetime(2026, 7, 10, tzinfo=timezone.utc)
NOW = int(NOW_DT.timestamp())
DAY = 86_400
PATHS = ("src/a/x.py", "src/a/y.py", "src/b/z.py", "app.py", "README.md", "yarn.lock")
SUBJECTS = (
    "feat: add",
    "fix: rounding",
    'Revert "feat: add"',
    "hotfix: login",
    "Merge branch 'feature/x'",
    "Merge branch 'main' into feature/x",
    "Merge pull request #3 from a/release-1",
    "chore",
)
AUTHORS = ("Ada", "Bob", "Cy", "dependabot[bot]")
MODULES = ModuleMap({"a": ("src/a/**",), "b": ("src/b/**",)})

timestamps = st.integers(NOW - 420 * DAY, NOW + 5 * DAY)
changes = st.builds(
    FileChange,
    st.sampled_from(PATHS),
    st.one_of(st.none(), st.integers(0, 500)),
    st.one_of(st.none(), st.integers(0, 500)),
    st.one_of(st.none(), st.sampled_from(PATHS)),
)


@st.composite
def histories(draw: st.DrawFn, max_size: int = 24) -> list[Commit]:
    """Random commit DAGs (parents always older in index order, timestamps arbitrary)."""
    size = draw(st.integers(0, max_size))
    commits = []
    for i in range(size):
        parents = draw(st.lists(st.integers(0, i - 1), max_size=2, unique=True)) if i else []
        refs = [f"c{p}" for p in parents]
        if draw(st.integers(0, 9)) == 0:
            refs.append("outside-window")
        author = draw(st.sampled_from(AUTHORS))
        commits.append(
            Commit(
                f"c{i}",
                author,
                f"{author}@example.invalid",
                draw(timestamps),
                draw(st.sampled_from(SUBJECTS)),
                tuple(refs),
                tuple(draw(st.lists(changes, max_size=4))),
            )
        )
    return commits


tag_lists = st.lists(
    st.builds(
        Ref,
        st.sampled_from(("v1.0", "v1.1", "2.0.0", "release-3", "v4-rc.1", "docs")),
        st.sampled_from(("c0", "c1", "c2", "c5", "nowhere")),
        timestamps,
    ),
    max_size=6,
)


@given(histories(), st.randoms(use_true_random=False))
def test_hotspot_ranking_is_stable_under_commit_order_shuffles(
    commits: list[Commit], rnd: object
) -> None:
    shuffled = list(commits)
    rnd.shuffle(shuffled)  # type: ignore[attr-defined]

    def rank(items: Sequence[Commit]) -> tuple[h.FileStats, ...]:
        return h.rank_hotspots(
            h.file_stats(items).values(), top_n=3, min_commits=1, min_fixes=2, keep=lambda _: True
        )

    assert rank(commits) == rank(shuffled)
    assert h.merged_branches(commits) == h.merged_branches(shuffled)
    assert h.silos(commits, MODULES, share=0.5, min_commits=2) == h.silos(
        shuffled, MODULES, share=0.5, min_commits=2
    )
    assert h.cochange(commits, MODULES, share=0.1, min_support=1) == h.cochange(
        shuffled, MODULES, share=0.1, min_support=1
    )


@given(histories())
def test_merged_branch_lifetimes_are_never_negative(commits: list[Commit]) -> None:
    for life in h.merged_branches(commits):
        assert life.days >= 0.0
        assert life.merged
        assert life.key.startswith("merged:")


@given(st.text(max_size=300), st.integers(0, 2 * NOW))
def test_open_branch_ages_are_never_negative(log_text: str, now: int) -> None:
    def run(_args: Sequence[str]) -> str:
        return log_text

    lives, errors, partial = h.open_branch_ages(run, (Ref("topic", "t", now),), base="b", now=now)
    assert errors == ()
    assert not partial
    assert all(life.days >= 0.0 for life in lives)


@given(histories(), tag_lists, st.booleans(), st.one_of(st.none(), st.just(())))
def test_dora_fields_are_always_present(
    commits: list[Commit], tags: list[Ref], shallow: bool, incidents: tuple[()] | None
) -> None:
    dora = h.dora_metrics(
        commits,
        tags,
        now=NOW,
        start=NOW - 365 * DAY,
        span_days=365.0,
        shallow=shallow,
        incidents=incidents,
        cfr_window_s=7 * DAY,
        incidents_path="docs/architecture/incidents.csv",
    )
    missing = dora["missing"]
    assert isinstance(missing, dict)
    assert set(h.DORA_FIELDS) <= set(dora)
    assert set(missing) == {k for k in h.DORA_FIELDS if dora[k] is None}
    cfr = dora["change_failure_rate"]
    assert cfr is None or (isinstance(cfr, float) and 0.0 <= cfr <= 1.0)


class _Repo:
    def __init__(self, tags: list[Ref], shallow: bool) -> None:
        self.tags = tags
        self.shallow = shallow

    def __call__(self, args: Sequence[str]) -> str:
        if args[0] == "rev-parse":
            return "true\n" if self.shallow else "false\n"
        if args[-1] == "refs/tags":
            return format_refs(self.tags)
        if args[-1] == "refs/heads":
            return format_refs([Ref("topic", "c1", NOW - DAY)])
        if args[-1] == "refs/remotes":
            raise GitError("no remotes")
        return f"c1 {NOW - 3 * DAY}\n"


@given(histories(), tag_lists, st.booleans())
def test_analyzer_never_crashes_and_always_reports_dora(
    commits: list[Commit], tags: list[Ref], shallow: bool
) -> None:
    ctx = Context(
        now=NOW_DT, git=_Repo(tags, shallow), facts=StaticFacts(MODULES, history=tuple(commits))
    )
    result = ANALYZER(snapshot_from_texts({}), parse_config({}), ctx)
    dora = result.metrics["dora"]
    assert isinstance(dora, dict)
    assert set(h.DORA_FIELDS) <= set(dora)
    for finding in result.findings:
        assert finding.category in CATEGORIES
        assert finding.rule_id.startswith("HIS-")
    lifetimes = result.metrics["branch_lifetimes"]
    assert isinstance(lifetimes, dict)
    assert all(isinstance(v, float) and v >= 0.0 for v in lifetimes.values())


@given(histories())
def test_cochange_and_silo_shares_respect_their_thresholds(commits: list[Commit]) -> None:
    for pair in h.cochange(commits, MODULES, share=0.3, min_support=1):
        assert 0.3 < pair.share <= 1.0
        assert pair.a < pair.b
    for silo in h.silos(commits, MODULES, share=0.6, min_commits=1):
        assert 0.6 <= silo.share <= 1.0


@given(st.text(max_size=500))
def test_text_parsers_never_crash(text: str) -> None:
    for start, end in h.parse_incidents(text):
        assert end >= start
    h.merged_branch_name(text)
    h.is_release_tag(text)
    h.is_sync_merge(text)
    h.is_fix_subject(text)
    h.is_failure_marker(text)
    assert all(ts >= 0 or ts < 0 for _sha, ts in h.parse_branch_log(text))
