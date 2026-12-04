"""History analyzer: what the git history says about delivery and evolution.

Book Steps 5 (release strategy) and 7 (evolve), plus Extra 1 (DORA metrics, knowledge
silos). Everything comes from one shared ``git log`` (``ctx.facts.commits()``), the tag
and branch refs, and, for branches that are still open, one ``git log <mainline>..<tip>``
per branch. All git access goes through the injected ``ctx.git`` runner.

Rules:

* ``HIS-HOTSPOT`` (hotspot): the top-N files by commits x line churn, plus files that
  fix commits keep touching (Step 1 "giant scribble" signals; Step 7 refactoring and
  extraction candidates).
* ``HIS-LONG-BRANCH`` (long-lived-branch): merged branches measured from their first
  unique commit to the merge commit, and open branches by the age of their first commit
  not on the mainline. The book's limit is about two days; 14 days or more is HIGH.
* ``HIS-CADENCE`` (release-cadence, INFO): release tags per month. Tags are not
  deployments, and rare releases can be legitimate in safety-critical contexts.
* ``HIS-SILO`` (knowledge-silo, plugin addition): a module or top-level directory where
  one author wrote at least 80% of at least 20 commits.
* ``HIS-COCHANGE`` (change-coupling): module pairs that change together in more than 30%
  of the commits touching either.

Design: a functional core of pure functions over the ``Commit``/``Ref`` value objects,
each canonicalising its input so results never depend on commit order, plus a thin
imperative shell (:func:`analyze`) that runs a Pipeline of phases with deadline checks.
Commits touching more than 50 files (imports, mass reformatting or renames) are left out
of the per-file and per-module tallies, though their renames are still followed. Shallow
clones get an ``errors`` entry and conservative output: no team activity, silo or
open-branch results and no lead time or change failure rate, because the cut-off history
would mislead.

Examples:
    >>> is_release_tag("v1.4.0"), is_release_tag("v1.4.0-rc.1")
    (True, False)
    >>> merged_branch_name("Merge branch 'feature/online-booking'")
    'feature/online-booking'
"""

from __future__ import annotations

import bisect
import csv
import io
import itertools
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.gitio import Commit, GitError, GitRunner, Ref
from pragmatic_arch.core.gitio import branches as list_branches
from pragmatic_arch.core.gitio import tags as list_tags
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.rules import Rule

NAME = "history"
DAY = 86_400
HISTORY_DAYS = 365
"""History window in days; matches the shared ``git log`` read by ``LazyFacts``."""
ACTIVE_DAYS = 90
"""Window for the team-activity metrics (``*_90d``)."""
LARGE_COMMIT_FILES = 50
"""Commits touching more files are mass changes, left out of per-file tallies."""
MAX_BRANCH_FINDINGS = 10
"""At most this many long-lived branch findings (the longest ones)."""
MAX_OPEN_BRANCHES = 30
"""At most this many open branches are measured (one git call each)."""
MAX_LIFETIMES = 200
"""At most this many entries in the ``branch_lifetimes`` metric."""
MAX_BRANCH_COMMITS = 5000
STALE_BRANCH_DAYS = 30
"""An open branch without commits for this long is stale (abandoned), not in progress."""
MIN_CADENCE_HISTORY_DAYS = 90
"""A history without tags must be at least this old before its cadence is judged."""
DAYS_PER_MONTH = 30.4375
DORA_FIELDS = ("deploy_freq_per_week", "lead_time_days_p50", "change_failure_rate", "mttr")
"""The four DORA metrics, always reported (``None`` plus a ``missing`` reason)."""
INCIDENTS_FILE = "incidents.csv"
"""Optional incident records (``start``/``end`` columns) under ``docs_dir`` for MTTR."""
NO_GIT = "skipped: needs a git repository"
NO_HISTORY = "no commits in the history window"
SHALLOW_NOTE = (
    "shallow history: the clone is shallow, so team activity, knowledge silos, open-branch "
    "ages, lead time and change failure rate are not reported"
)
BUDGET_NOTE = "not computed: the analysis stopped at its time budget"

THRESHOLDS: Mapping[str, float] = MappingProxyType(
    {
        "branch_max_age_days": 2,  # Book Step 5: branches live one to two days at most
        "branch_high_age_days": 14,  # plugin default: two weeks is a clear smell
        "hotspot_top_n": 10,
        "hotspot_min_commits": 5,
        "hotspot_min_fixes": 3,
        "silo_share": 0.8,
        "silo_min_commits": 20,
        "cochange_share": 0.3,
        "cochange_min_commits": 5,
        "cfr_window_days": 7,
    }
)
"""Default thresholds (overridable under ``thresholds`` in ``.pragmatic-arch.json``)."""

MAINLINE_BRANCHES = ("main", "master", "trunk")
SYNC_BRANCHES = frozenset({*MAINLINE_BRANCHES, "develop", "development", "dev"})
EXCLUDED_BRANCHES = frozenset({*MAINLINE_BRANCHES, "HEAD", "gh-pages"})
BOT_BRANCH_PREFIXES = ("dependabot/", "renovate/", "snyk-", "pre-commit-ci", "whitesource/")
"""Branches managed by bots: they are rebased and closed automatically, not team work."""
NOISE_FILES = frozenset(
    {
        "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
        "poetry.lock", "pipfile.lock", "cargo.lock", "go.sum", "composer.lock",
        "gemfile.lock", "uv.lock", "packages.lock.json", "flake.lock", "changelog",
        "changelog.md", "changelog.rst", "changes.md", "changes.rst",
    }
)  # fmt: skip
NOISE_SUFFIXES = (".lock", ".min.js", ".min.css", ".map", ".snap")
START_COLUMNS = ("start", "started", "started_at", "start_time", "detected", "detected_at")
END_COLUMNS = ("end", "ended", "ended_at", "end_time", "resolved", "resolved_at", "restored")

_FIX = re.compile(
    r"^(?:fix|bugfix|hotfix)(?:\([^)]*\))?!?:"
    r"|\b(?:fix(?:e[sd]|ing)?|bug(?:fix)?s?|hotfix(?:es)?|regression|defect)\b",
    re.IGNORECASE,
)
_FAILURE = re.compile(
    r"\brevert(?:s|ed|ing)?\b|\bhotfix(?:es)?\b|\broll(?:ed|ing)?[- ]?back\b", re.IGNORECASE
)
_BOT = re.compile(
    r"\[bot\]|^(?:dependabot|renovate|github-actions|greenkeeper|snyk-bot|pre-commit-ci"
    r"|mergify|allcontributors)\b",
    re.IGNORECASE,
)
_RELEASE_TAG = re.compile(
    r"^(?:[\w.-]+[@/])?(?:v|version|release|rel|prod|production|deploy)?[-_/.]?"
    r"\d+(?:[._-]\d+)*(?:[-+][0-9A-Za-z.-]+)?$",
    re.IGNORECASE,
)
_PRERELEASE = re.compile(
    r"(?:^|[^a-z])(?:alpha|beta|rc|pre|preview|dev|nightly|snapshot|canary)", re.IGNORECASE
)
_DEPLOY_MERGE = re.compile(r"\b(?:release|deploy(?:ment)?|prod(?:uction)?)\b", re.IGNORECASE)
_MERGE_NAMES = (
    re.compile(r"^Merge pull request #\d+ from [^/\s]+/(?P<name>\S+)"),
    re.compile(r"^Merged in (?P<name>\S+)"),
    re.compile(r"^Merge remote-tracking branch '(?:[^/']+/)?(?P<name>[^']+)'"),
    re.compile(r"^Merge branch '(?P<name>[^']+)'"),
    re.compile(r'^Merge branch "(?P<name>[^"]+)"'),
)

# --- rules (data) -------------------------------------------------------------------------

HOTSPOT = Rule(
    "HIS-HOTSPOT",
    "hotspot",
    Severity.LOW,
    7,
    "File is a change hotspot.",
    "Find out why changes keep converging on this file: split it along business capabilities "
    "(modules or vertical slices) and cover it with tests before refactoring. Files that fix "
    "commits keep touching are the first candidates for redesign.",
    confidence="medium",
    added=True,
)
LONG_BRANCH = Rule(
    "HIS-LONG-BRANCH",
    "long-lived-branch",
    Severity.MEDIUM,
    5,
    "Branch lived longer than a short-lived branch should.",
    "Keep branches short-lived (merged within one to two days, ideally hours): split the work "
    "into small increments, hide unfinished features behind flags, and pair or swarm so "
    "reviews stay small and fast.",
)
CADENCE = Rule(
    "HIS-CADENCE",
    "release-cadence",
    Severity.INFO,
    5,
    "Releases are rare.",
    "Shorten the path to production step by step (for example lead time 4, 3, 2, then 1 "
    "week), shipping smaller changes more often behind feature flags. Record real "
    "deployments, since tags only stand in for them; rare releases can be legitimate in "
    "safety-critical contexts.",
    confidence="medium",
    added=True,
)
SILO = Rule(
    "HIS-SILO",
    "knowledge-silo",
    Severity.LOW,
    0,
    "One person wrote almost every change in this area.",
    "Spread the knowledge: rotate who works here, pair or mob on changes, and walk the team "
    "through the area in the developer carousel so it no longer depends on one person.",
    confidence="medium",
    added=True,
)
COCHANGE = Rule(
    "HIS-COCHANGE",
    "change-coupling",
    Severity.MEDIUM,
    7,
    "Two modules usually change together.",
    "Modules that keep changing together are probably one capability split in two or share "
    "a leaky contract: revisit the boundary (merge them, or move the shared concept behind "
    "one module's public API) before extracting either into its own deployment unit.",
    confidence="medium",
    added=True,
)
RULES: tuple[Rule, ...] = (HOTSPOT, LONG_BRANCH, CADENCE, SILO, COCHANGE)


# --- settings -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """Thresholds resolved from configuration (project values over the defaults).

    Attributes:
        branch_max_age_days: Branches older than this are long-lived.
        branch_high_age_days: Branches at least this old are HIGH severity.
        hotspot_top_n: How many top-ranked files can be hotspots.
        hotspot_min_commits: Minimum commits for a top-ranked hotspot.
        hotspot_min_fixes: Fix commits that make a file a hotspot (and MEDIUM).
        silo_share: Owner share that makes an area a knowledge silo.
        silo_min_commits: Minimum commits in an area before judging silos.
        cochange_share: Co-change share above which a module pair is coupled.
        cochange_min_commits: Minimum shared commits for a coupled pair.
        cfr_window_days: A revert/hotfix this soon after a release marks it failed.
    """

    branch_max_age_days: float
    branch_high_age_days: float
    hotspot_top_n: int
    hotspot_min_commits: int
    hotspot_min_fixes: int
    silo_share: float
    silo_min_commits: int
    cochange_share: float
    cochange_min_commits: int
    cfr_window_days: float

    @classmethod
    def from_config(cls, cfg: Config) -> Settings:
        """Resolve every threshold.

        Args:
            cfg: Configuration.

        Returns:
            The settings.
        """

        def get(key: str) -> float:
            return float(cfg.thresholds.get(key, THRESHOLDS[key]))

        return cls(
            branch_max_age_days=get("branch_max_age_days"),
            branch_high_age_days=get("branch_high_age_days"),
            hotspot_top_n=int(get("hotspot_top_n")),
            hotspot_min_commits=int(get("hotspot_min_commits")),
            hotspot_min_fixes=int(get("hotspot_min_fixes")),
            silo_share=get("silo_share"),
            silo_min_commits=int(get("silo_min_commits")),
            cochange_share=get("cochange_share"),
            cochange_min_commits=int(get("cochange_min_commits")),
            cfr_window_days=get("cfr_window_days"),
        )


# --- classification -----------------------------------------------------------------------


def is_fix_subject(subject: str) -> bool:
    """Tell whether a commit subject describes a fix (``Fix ...``, ``fix(api):``, ``bug``).

    Args:
        subject: Commit subject.

    Returns:
        ``True`` for fix-like subjects; word boundaries keep ``Debug`` or ``prefix`` out.
    """
    return bool(_FIX.search(subject))


def is_failure_marker(subject: str) -> bool:
    """Tell whether a commit undoes or patches a release (revert, hotfix, rollback).

    Args:
        subject: Commit subject.

    Returns:
        ``True`` when the subject marks a failed change (the DORA CFR proxy).
    """
    return bool(_FAILURE.search(subject))


def is_bot(name: str, email: str) -> bool:
    """Tell whether an author is an automation account (Dependabot, Renovate, CI).

    Args:
        name: Author name.
        email: Author e-mail.

    Returns:
        ``True`` for bots, which must not count as team members or knowledge owners.
    """
    return bool(_BOT.search(name)) or "[bot]" in email.lower()


def author_key(commit: Commit) -> str:
    """Identify a commit's author (lower-cased e-mail, else lower-cased name).

    Args:
        commit: Commit.

    Returns:
        A stable identity key.
    """
    return (commit.email or commit.author).strip().lower()


def is_release_tag(name: str) -> bool:
    """Tell whether a tag names a production release (``v1.2.3``, ``release-7``).

    Args:
        name: Tag name.

    Returns:
        ``True`` for version-like tags without pre-release markers (rc, beta, ...).
    """
    return bool(_RELEASE_TAG.match(name)) and not _PRERELEASE.search(name)


def merged_branch_name(subject: str) -> str | None:
    """Extract the merged branch from a merge subject (git, GitHub, GitLab, Bitbucket).

    Args:
        subject: Merge commit subject.

    Returns:
        The branch name, or ``None`` when the subject does not name one.
    """
    for pattern in _MERGE_NAMES:
        match = pattern.match(subject)
        if match:
            return match.group("name")
    return None


def is_sync_merge(subject: str) -> bool:
    """Tell whether a merge brings the mainline into a branch (``Merge branch 'main'``).

    Such merges are not feature branches; measuring them would invent long lifetimes.

    Args:
        subject: Merge commit subject.

    Returns:
        ``True`` when the merged branch is a mainline or integration branch.
    """
    name = merged_branch_name(subject)
    if name is None:
        return False
    for remote in ("origin/", "upstream/"):
        name = name.removeprefix(remote)
    return name in SYNC_BRANCHES


def is_noise_path(path: str) -> bool:
    """Tell whether a file changes for mechanical reasons (lock files, changelogs, bundles).

    Args:
        path: Repository-relative path.

    Returns:
        ``True`` for files that would only add noise to the hotspot ranking.
    """
    name = path.rsplit("/", 1)[-1].lower()
    return name in NOISE_FILES or name.endswith(NOISE_SUFFIXES)


# --- commits and file statistics ----------------------------------------------------------


def canonical(commits: Iterable[Commit]) -> tuple[Commit, ...]:
    """Deduplicate commits by sha and order them newest first (sha breaks ties).

    Every helper starts here, so results never depend on the order git printed them in.

    Args:
        commits: Commits in any order.

    Returns:
        Unique commits sorted by ``(-timestamp, sha)``.
    """
    unique = {c.sha: c for c in commits}
    return tuple(sorted(unique.values(), key=lambda c: (-c.timestamp, c.sha)))


def is_merge(commit: Commit) -> bool:
    """Tell whether a commit is a merge.

    Args:
        commit: Commit.

    Returns:
        ``True`` with two or more parents.
    """
    return len(commit.parents) >= 2


def countable(commit: Commit) -> bool:
    """Tell whether a commit counts towards per-file and per-module tallies.

    Args:
        commit: Commit.

    Returns:
        ``True`` for non-merge, human-authored commits touching between 1 and
        ``LARGE_COMMIT_FILES`` files (bot dependency bumps are mechanical change, not
        change pressure or knowledge).
    """
    return (
        not is_merge(commit)
        and 0 < len(commit.files) <= LARGE_COMMIT_FILES
        and not is_bot(commit.author, commit.email)
    )


@dataclass(frozen=True)
class FileStats:
    """How often and how much one file changed.

    Attributes:
        path: Current path (renames followed to the newest name).
        commits: Commits touching it.
        churn: Added plus deleted lines (binary changes count zero).
        fixes: Fix commits touching it.
    """

    path: str
    commits: int
    churn: int
    fixes: int

    @property
    def score(self) -> int:
        """Return the hotspot score.

        Returns:
            ``commits * churn``.
        """
        return self.commits * self.churn


def file_stats(commits: Iterable[Commit]) -> dict[str, FileStats]:
    """Tally commits, churn and fix commits per file, following renames.

    Walking newest first, a rename ``old -> new`` maps every older change of ``old`` to
    the file's newest name; a later file that reuses ``old`` keeps its own tally.

    Args:
        commits: Commits in any order.

    Returns:
        Stats per current path, sorted by path.
    """
    alias: dict[str, str] = {}
    tally: dict[str, list[int]] = {}
    for commit in canonical(commits):
        if is_merge(commit):
            continue
        counted, fix = countable(commit), int(is_fix_subject(commit.subject))
        for change in commit.files:
            current = alias.get(change.path, change.path)
            if change.old_path is not None and change.old_path != change.path:
                alias[change.old_path] = current
            if counted:
                row = tally.setdefault(current, [0, 0, 0])
                row[0] += 1
                row[1] += (change.added or 0) + (change.deleted or 0)
                row[2] += fix
    return {path: FileStats(path, *row) for path, row in sorted(tally.items())}


def _rank_key(stat: FileStats) -> tuple[int, int, str]:
    """Order hotspots: score, then commits (descending), then path.

    Args:
        stat: File stats.

    Returns:
        Sort key.
    """
    return -stat.score, -stat.commits, stat.path


def rank_hotspots(
    stats: Iterable[FileStats],
    *,
    top_n: int,
    min_commits: int,
    min_fixes: int,
    keep: Callable[[str], bool],
) -> tuple[FileStats, ...]:
    """Select hotspots: the top-N files by score plus files repeatedly hit by fixes.

    Args:
        stats: Per-file stats.
        top_n: How many top-ranked files can qualify.
        min_commits: Minimum commits for a top-ranked file.
        min_fixes: Fix commits that qualify a file on their own.
        keep: Path filter (noise and deleted files are dropped).

    Returns:
        Hotspots in rank order.
    """
    ordered = sorted((s for s in stats if keep(s.path)), key=_rank_key)
    top = [s for s in ordered if s.commits >= min_commits and s.churn > 0][: max(top_n, 0)]
    fixed = [s for s in ordered if s.fixes >= min_fixes]
    chosen = {s.path: s for s in (*top, *fixed)}
    return tuple(sorted(chosen.values(), key=_rank_key))


# --- branch lifetimes ---------------------------------------------------------------------


@dataclass(frozen=True)
class BranchLife:
    """How long one branch lived.

    Attributes:
        name: Branch name (``merge-<sha>`` when a merge subject names none).
        key: Stable id (``merged:<name>@<merge sha>`` or ``open:<name>``).
        first_sha: First commit unique to the branch.
        end_sha: Merge commit, or the open branch's tip.
        start: Author time of the first unique commit (epoch seconds).
        end: Merge time, or now for open branches.
        commits: Non-merge commits unique to the branch.
        files: Files those commits touched (0 when unknown).
        merged: ``True`` once merged.
        complete: ``False`` when the branch reaches past the available history, so the
            lifetime is a lower bound.
        last: Time of an open branch's newest unique commit (``None`` once merged).
    """

    name: str
    key: str
    first_sha: str
    end_sha: str
    start: int
    end: int
    commits: int
    files: int
    merged: bool
    complete: bool = True
    last: int | None = None

    @property
    def days(self) -> float:
        """Return the lifetime in days (never negative, even with clock skew).

        Returns:
            ``max(0, end - start)`` in days.
        """
        return max(0, self.end - self.start) / DAY


def find_head(index: Mapping[str, Commit]) -> Commit | None:
    """Find the history's tip: the commit no other commit names as a parent.

    Args:
        index: Commits by sha.

    Returns:
        The tip (the newest one when several exist), or ``None``.
    """
    referenced = {parent for commit in index.values() for parent in commit.parents}
    tips = [c for c in index.values() if c.sha not in referenced]
    return max(tips, key=lambda c: (c.timestamp, c.sha), default=None)


def first_parent_chain(index: Mapping[str, Commit], head: Commit) -> tuple[Commit, ...]:
    """Follow first parents from the tip: the mainline as it was built.

    Args:
        index: Commits by sha.
        head: Starting commit.

    Returns:
        The chain, newest first, stopping at a missing or already visited commit.
    """
    chain: list[Commit] = []
    seen: set[str] = set()
    current: Commit | None = head
    while current is not None and current.sha not in seen:
        seen.add(current.sha)
        chain.append(current)
        current = index.get(current.parents[0]) if current.parents else None
    return tuple(chain)


def _side_commits(
    index: Mapping[str, Commit], starts: Iterable[str], known: set[str]
) -> tuple[frozenset[str], bool]:
    """Collect commits reachable from ``starts`` that the mainline did not have yet.

    Args:
        index: Commits by sha.
        starts: The merge's non-first parents.
        known: Mainline commits plus everything earlier merges brought in.

    Returns:
        ``(side shas, complete)``; ``complete`` is ``False`` when the walk hit a commit
        outside the available history.
    """
    seen: set[str] = set()
    complete = True
    stack = list(starts)
    while stack:
        sha = stack.pop()
        if sha in seen or sha in known:
            continue
        commit = index.get(sha)
        if commit is None:
            complete = False
            continue
        seen.add(sha)
        stack.extend(commit.parents)
    return frozenset(seen), complete


def _merged_life(merge: Commit, side: Sequence[Commit], complete: bool) -> BranchLife:
    """Describe the branch one merge brought in.

    Args:
        merge: Merge commit.
        side: Commits unique to the merged branch (non-empty).
        complete: Whether the branch's start lies inside the available history.

    Returns:
        The branch lifetime.
    """
    first = min(side, key=lambda c: (c.timestamp, c.sha))
    name = merged_branch_name(merge.subject) or f"merge-{merge.sha[:7]}"
    work = [c for c in side if not is_merge(c)]
    files = {change.path for c in work for change in c.files}
    return BranchLife(
        name,
        f"merged:{name}@{merge.sha[:7]}",
        first.sha,
        merge.sha,
        first.timestamp,
        merge.timestamp,
        len(work),
        len(files),
        merged=True,
        complete=complete,
    )


def _longest_first(life: BranchLife) -> tuple[float, str]:
    """Order lifetimes longest first, then by key.

    Args:
        life: Branch lifetime.

    Returns:
        Sort key.
    """
    return -life.days, life.key


def merged_branches(commits: Iterable[Commit]) -> tuple[BranchLife, ...]:
    """Measure every branch merged into the mainline (first commit unique to it -> merge).

    Mainline merges are replayed oldest first; each claims the commits it brought in, so
    a stacked branch is measured from its own first commit and never from its base
    branch's. Merges that bring the mainline into a branch claim their commits but are
    not reported.

    Args:
        commits: Commits in any order.

    Returns:
        Lifetimes, longest first.
    """
    index = {c.sha: c for c in commits}
    head = find_head(index)
    if head is None:
        return ()
    chain = first_parent_chain(index, head)
    known = {c.sha for c in chain}
    lives: list[BranchLife] = []
    for merge in reversed(chain):
        if not is_merge(merge):
            continue
        side, complete = _side_commits(index, merge.parents[1:], known)
        known.update(side)
        if side and not is_sync_merge(merge.subject):
            lives.append(_merged_life(merge, [index[sha] for sha in side], complete))
    return tuple(sorted(lives, key=_longest_first))


def _short_name(ref: Ref, remote: bool) -> str:
    """Drop the remote prefix from a remote-tracking branch name.

    Args:
        ref: Branch ref.
        remote: Whether the ref is remote-tracking (``origin/x``).

    Returns:
        The branch name without its remote.
    """
    return ref.name.split("/", 1)[1] if remote and "/" in ref.name else ref.name


def pick_base(local: Sequence[Ref], remote: Sequence[Ref]) -> Ref | None:
    """Choose the mainline branch that open branches are measured against.

    Args:
        local: Local branches.
        remote: Remote-tracking branches.

    Returns:
        Local ``main``/``master``/``trunk`` first, then ``origin/<same>``, then any
        remote's; ``None`` when there is no mainline branch.
    """
    for name in MAINLINE_BRANCHES:
        for ref in local:
            if ref.name == name:
                return ref
    for name in MAINLINE_BRANCHES:
        candidates = [r for r in remote if _short_name(r, True) == name]
        candidates.sort(key=lambda r: (r.name != f"origin/{name}", r.name))
        if candidates:
            return candidates[0]
    return None


def select_open_refs(
    local: Sequence[Ref],
    remote: Sequence[Ref],
    *,
    base_sha: str | None,
    since: int,
    limit: int,
) -> tuple[Ref, ...]:
    """Choose the branches worth measuring (one git call each).

    Mainline branches, ``gh-pages``, bot branches (Dependabot, Renovate), the base itself,
    tips older than the history window and duplicates (same name on a remote, or same tip)
    are skipped.

    Args:
        local: Local branches (preferred over remote duplicates).
        remote: Remote-tracking branches.
        base_sha: Tip of the mainline, when known.
        since: Oldest tip time considered (epoch seconds).
        limit: Maximum number of branches.

    Returns:
        The most recently active branches first.
    """
    names: set[str] = set()
    shas: set[str] = set()
    chosen: list[Ref] = []
    for ref, is_remote in itertools.chain(((r, False) for r in local), ((r, True) for r in remote)):
        short = _short_name(ref, is_remote)
        if short in names or ref.sha in shas:
            continue
        names.add(short)
        shas.add(ref.sha)
        skip = short in EXCLUDED_BRANCHES or short.startswith(BOT_BRANCH_PREFIXES)
        if skip or ref.sha == base_sha or ref.timestamp < since:
            continue
        chosen.append(ref)
    chosen.sort(key=lambda r: (-r.timestamp, r.name))
    return tuple(chosen[: max(limit, 0)])


def parse_branch_log(text: str) -> tuple[tuple[str, int], ...]:
    """Parse ``git log --format='%H %at'`` output.

    Args:
        text: Raw stdout.

    Returns:
        ``(sha, author time)`` pairs; malformed lines are skipped.
    """
    out: list[tuple[str, int]] = []
    for line in text.splitlines():
        sha, _, stamp = line.strip().partition(" ")
        try:
            out.append((sha, int(stamp)))
        except ValueError:
            continue
    return tuple(out)


def _never() -> bool:
    """Deadline stand-in that never expires.

    Returns:
        ``False``.
    """
    return False


def open_branch_ages(
    run: GitRunner,
    refs: Sequence[Ref],
    *,
    base: str,
    now: int,
    expired: Callable[[], bool] = _never,
) -> tuple[tuple[BranchLife, ...], tuple[str, ...], bool]:
    """Age every open branch from its first commit not on the mainline (imperative edge).

    Args:
        run: Git runner.
        refs: Branches to measure.
        base: Mainline revision (sha or ``HEAD``).
        now: Current time (epoch seconds).
        expired: Deadline check, consulted before each git call.

    Returns:
        ``(lifetimes, errors, partial)``; branches already merged are skipped.
    """
    lives: list[BranchLife] = []
    errors: list[str] = []
    for ref in refs:
        if expired():
            return tuple(lives), tuple(errors), True
        args = ["log", "--no-color", f"--max-count={MAX_BRANCH_COMMITS}", "--format=%H %at"]
        try:
            unique = parse_branch_log(run([*args, f"{base}..{ref.sha}"]))
        except GitError as exc:
            errors.append(f"branch {ref.name}: {exc}")
            continue
        if not unique:
            continue
        first_sha, first_ts = min(unique, key=lambda item: (item[1], item[0]))
        last = max(stamp for _sha, stamp in unique)
        lives.append(
            BranchLife(
                ref.name, f"open:{ref.name}", first_sha, ref.sha, first_ts, now, len(unique), 0,
                merged=False, last=last,
            )
        )  # fmt: skip
    return tuple(lives), tuple(errors), False


# --- release cadence and DORA -------------------------------------------------------------


def release_tags(refs: Iterable[Ref]) -> tuple[Ref, ...]:
    """Keep release-like tags, one per commit, oldest first.

    Args:
        refs: Tags.

    Returns:
        Release tags sorted by ``(timestamp, name)``.
    """
    seen: set[str] = set()
    out: list[Ref] = []
    for ref in sorted(refs, key=lambda r: (r.timestamp, r.name)):
        if is_release_tag(ref.name) and ref.sha not in seen:
            seen.add(ref.sha)
            out.append(ref)
    return tuple(out)


def observed_days(now: int, *, earliest: int | None) -> float:
    """Length of the observation window: since the earliest evidence, 30 to 365 days.

    Args:
        now: Current time (epoch seconds).
        earliest: Oldest commit or release time, if any.

    Returns:
        Days observed (a month at least, so young repos are not extrapolated wildly).
    """
    if earliest is None:
        return float(HISTORY_DAYS)
    start = max(now - HISTORY_DAYS * DAY, earliest)
    return min(max((now - start) / DAY, 30.0), float(HISTORY_DAYS))


def median_gap_days(timestamps: Sequence[int]) -> float | None:
    """Median time between consecutive releases.

    Args:
        timestamps: Release times (epoch seconds).

    Returns:
        Days, or ``None`` with fewer than two releases.
    """
    ordered = sorted(timestamps)
    gaps = [(b - a) / DAY for a, b in itertools.pairwise(ordered)]
    return statistics.median(gaps) if gaps else None


def lead_times_days(commits: Iterable[Commit], tags: Iterable[Ref]) -> tuple[float, ...]:
    """Lead time of every released non-merge commit: commit -> first release containing it.

    Tags are replayed oldest first; each releases the commits reachable from it that no
    earlier tag released (ancestors of a released commit are released too).

    Args:
        commits: Commits in any order.
        tags: Release tags.

    Returns:
        Lead times in days (never negative).
    """
    index = {c.sha: c for c in commits}
    released: set[str] = set()
    out: list[float] = []
    for tag in sorted(tags, key=lambda t: (t.timestamp, t.name)):
        stack = [tag.sha]
        while stack:
            sha = stack.pop()
            commit = index.get(sha)
            if commit is None or sha in released:
                continue
            released.add(sha)
            if not is_merge(commit):
                out.append(max(0, tag.timestamp - commit.timestamp) / DAY)
            stack.extend(commit.parents)
    return tuple(out)


def change_failure_rate(
    deploys: Sequence[int], markers: Sequence[int], *, window_s: float
) -> float | None:
    """Share of releases followed by a revert, hotfix or rollback within a window.

    Args:
        deploys: Release times.
        markers: Times of failure-marking commits.
        window_s: How soon after a release a marker counts against it.

    Returns:
        The rate in ``[0, 1]`` (3 decimals), or ``None`` without releases.
    """
    if not deploys:
        return None
    ordered = sorted(markers)
    failed = 0
    for deploy in deploys:
        nxt = bisect.bisect_right(ordered, deploy)
        if nxt < len(ordered) and ordered[nxt] <= deploy + window_s:
            failed += 1
    return round(failed / len(deploys), 3)


def _epoch(raw: str) -> int | None:
    """Parse an ISO 8601 time (``Z`` suffix and naive UTC accepted).

    Args:
        raw: Cell text.

    Returns:
        Epoch seconds, or ``None`` when unparseable.
    """
    text = raw.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return int(stamp.timestamp())
    except (ValueError, OverflowError):
        return None


def _column(header: Sequence[str], names: Sequence[str]) -> int | None:
    """Find the first header cell matching one of the accepted names.

    Args:
        header: Lower-cased header cells.
        names: Accepted names, in preference order.

    Returns:
        Column index, or ``None``.
    """
    return next((header.index(name) for name in names if name in header), None)


def parse_incidents(text: str) -> tuple[tuple[int, int], ...]:
    """Parse incident records (CSV with start and end/resolved columns) for MTTR.

    Args:
        text: CSV text.

    Returns:
        ``(start, end)`` epoch pairs; rows with bad or reversed times are skipped.
    """
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        return ()
    header = [cell.strip().lower() for cell in rows[0]] if rows else []
    start_col, end_col = _column(header, START_COLUMNS), _column(header, END_COLUMNS)
    if start_col is None or end_col is None:
        return ()
    out: list[tuple[int, int]] = []
    for row in rows[1:]:
        if max(start_col, end_col) >= len(row):
            continue
        start, end = _epoch(row[start_col]), _epoch(row[end_col])
        if start is not None and end is not None and end >= start:
            out.append((start, end))
    return tuple(out)


def _deploys(
    history: Sequence[Commit], releases: Sequence[Ref], *, start: int, now: int
) -> list[int] | None:
    """Deployment proxies in the window: release tags, else deploy-like merges.

    Args:
        history: Canonical commits.
        releases: Release tags (any time).
        start: Window start.
        now: Window end.

    Returns:
        Deployment times, or ``None`` when the repository has neither proxy.
    """
    if releases:
        return [t.timestamp for t in releases if start <= t.timestamp <= now]
    merges = [
        c.timestamp
        for c in history
        if is_merge(c) and _DEPLOY_MERGE.search(c.subject) and start <= c.timestamp <= now
    ]
    return merges or None


def dora_metrics(  # noqa: PLR0913 - one keyword per independent DORA input
    commits: Iterable[Commit],
    tags: Iterable[Ref],
    *,
    now: int,
    start: int,
    span_days: float,
    shallow: bool,
    incidents: Sequence[tuple[int, int]] | None,
    cfr_window_s: float,
    incidents_path: str,
) -> dict[str, object]:
    """Compute the four DORA metrics from history proxies (Extra 1), always all four.

    * ``deploy_freq_per_week``: release tags (else deploy-like merges) per week;
    * ``lead_time_days_p50``: median days from commit to the first release tag holding it;
    * ``change_failure_rate``: releases followed by a revert/hotfix/rollback within the
      window, over all releases;
    * ``mttr``: mean hours to restore, from incident records only.

    Args:
        commits: Commits.
        tags: All tags.
        now: Window end (epoch seconds).
        start: Window start.
        span_days: Window length in days.
        shallow: Whether the history is cut off by a shallow clone.
        incidents: ``(start, end)`` incident pairs, or ``None`` without records.
        cfr_window_s: CFR window in seconds.
        incidents_path: Where incident records are read from (for the missing reason).

    Returns:
        The four metrics plus ``missing``: a reason for every ``None`` value.
    """
    history = canonical(commits)
    releases = release_tags(tags)
    missing: dict[str, str] = {}
    deploys = _deploys(history, releases, start=start, now=now)
    freq = None if deploys is None else round(len(deploys) / (span_days / 7), 3)
    if deploys is None:
        missing["deploy_freq_per_week"] = (
            "no release tags or deploy-like merges (tags and merges only stand in for deploys)"
        )
    lead = None
    if shallow:
        missing["lead_time_days_p50"] = "shallow history: older commits are not available"
    else:
        times = lead_times_days(history, [t for t in releases if t.timestamp <= now])
        lead = round(statistics.median(times), 2) if times else None
        if lead is None:
            missing["lead_time_days_p50"] = "no commit reached a release tag in the window"
    cfr = None
    if shallow:
        missing["change_failure_rate"] = "shallow history: reverts and hotfixes may be missing"
    elif not deploys:
        missing["change_failure_rate"] = "no deployments in the window to evaluate"
    else:
        markers = [c.timestamp for c in history if is_failure_marker(c.subject)]
        cfr = change_failure_rate(deploys, markers, window_s=cfr_window_s)
    mttr = None
    if incidents is None:
        missing["mttr"] = f"no incident records: add {incidents_path} with start,end columns"
    else:
        hours = [(end - begin) / 3600 for begin, end in incidents if start <= begin <= now]
        mttr = round(statistics.fmean(hours), 2) if hours else None
        if mttr is None:
            missing["mttr"] = f"no incidents in {incidents_path} within the window"
    return {
        "deploy_freq_per_week": freq,
        "lead_time_days_p50": lead,
        "change_failure_rate": cfr,
        "mttr": mttr,
        "missing": missing,
    }


# --- areas, silos, co-change, churn, activity ---------------------------------------------


def area_of(path: str, modules: ModuleMap) -> tuple[str, str] | None:
    """Attribute a path to a knowledge area: its module, else its top-level directory.

    Args:
        path: Repository-relative path.
        modules: Module map.

    Returns:
        ``(label, directory)``; directory labels end with ``/``. ``None`` for root files.
    """
    found = modules.locate(path)
    if found is not None:
        return found
    head, sep, _ = path.partition("/")
    return (head + "/", head) if sep else None


@dataclass(frozen=True)
class Silo:
    """An area where one author wrote almost every change.

    Attributes:
        area: Module name or ``dir/`` label.
        path: Directory of the area.
        author: Display name of the dominant author.
        owned: Commits by that author.
        total: Commits touching the area.
    """

    area: str
    path: str
    author: str
    owned: int
    total: int

    @property
    def share(self) -> float:
        """Return the dominant author's share.

        Returns:
            ``owned / total``.
        """
        return self.owned / self.total


def silos(
    commits: Iterable[Commit], modules: ModuleMap, *, share: float, min_commits: int
) -> tuple[Silo, ...]:
    """Find knowledge silos (bus factor 1) per module or top-level directory.

    Bots are ignored, and a history with a single human author has no silos to report
    (the whole team is one person).

    Args:
        commits: Commits in any order.
        modules: Module map.
        share: Minimum share of the dominant author.
        min_commits: Minimum commits touching the area.

    Returns:
        Silos sorted by path.
    """
    per_area: defaultdict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    names: dict[str, str] = {}
    for commit in canonical(commits):
        if not countable(commit):
            continue
        key = author_key(commit)
        names.setdefault(key, commit.author)
        areas = {a for c in commit.files if (a := area_of(c.path, modules)) is not None}
        for area in areas:
            per_area[area][key] += 1
    if len(names) < 2:
        return ()
    out: list[Silo] = []
    for (label, path), tally in per_area.items():
        total = sum(tally.values())
        owner, owned = min(tally.items(), key=lambda item: (-item[1], item[0]))
        if total >= min_commits and owned / total >= share:
            out.append(Silo(label, path, names[owner], owned, total))
    return tuple(sorted(out, key=lambda s: (s.path, s.area)))


@dataclass(frozen=True)
class Coupling:
    """Two modules that change together.

    Attributes:
        a: First module (alphabetical).
        b: Second module.
        both: Commits touching both.
        either: Commits touching at least one.
    """

    a: str
    b: str
    both: int
    either: int

    @property
    def share(self) -> float:
        """Return the co-change share.

        Returns:
            ``both / either``.
        """
        return self.both / self.either


def cochange(
    commits: Iterable[Commit], modules: ModuleMap, *, share: float, min_support: int
) -> tuple[Coupling, ...]:
    """Find module pairs that change together (change coupling).

    Args:
        commits: Commits in any order (mass changes are skipped).
        modules: Module map.
        share: Co-change share above which a pair is reported.
        min_support: Minimum commits touching both.

    Returns:
        Coupled pairs, strongest first.
    """
    single: Counter[str] = Counter()
    pairs: Counter[tuple[str, str]] = Counter()
    for commit in canonical(commits):
        if not countable(commit):
            continue
        owners = (modules.module_of(change.path) for change in commit.files)
        touched = sorted({m for m in owners if m is not None})
        single.update(touched)
        pairs.update(itertools.combinations(touched, 2))
    out = [
        Coupling(a, b, both, single[a] + single[b] - both)
        for (a, b), both in pairs.items()
        if both >= min_support and both / (single[a] + single[b] - both) > share
    ]
    return tuple(sorted(out, key=lambda c: (-c.share, -c.both, c.a, c.b)))


def module_churn(stats: Iterable[FileStats], modules: ModuleMap) -> dict[str, int]:
    """Sum line churn per module.

    Args:
        stats: Per-file stats.
        modules: Module map.

    Returns:
        Churn per module that changed, sorted by name.
    """
    totals: Counter[str] = Counter()
    for stat in stats:
        owner = modules.module_of(stat.path)
        if owner is not None:
            totals[owner] += stat.churn
    return dict(sorted(totals.items()))


def activity(commits: Iterable[Commit], *, now: int, days: int) -> tuple[int, int]:
    """Count recent commits and the humans who wrote them.

    Args:
        commits: Commits in any order.
        now: Window end (epoch seconds).
        days: Window length.

    Returns:
        ``(commits, distinct non-bot authors)`` in ``[now - days, now]``.
    """
    since = now - days * DAY
    recent = [c for c in canonical(commits) if since <= c.timestamp <= now]
    authors = {author_key(c) for c in recent if not is_bot(c.author, c.email)}
    return len(recent), len(authors)


def is_shallow(run: GitRunner) -> bool:
    """Tell whether the repository is a shallow clone.

    Args:
        run: Git runner.

    Returns:
        ``True`` when git says so; ``False`` on errors (old git prints the flag back).
    """
    try:
        return run(["rev-parse", "--is-shallow-repository"]).strip() == "true"
    except GitError:
        return False


# --- findings -----------------------------------------------------------------------------


def _plural(count: int, word: str) -> str:
    """Render ``count word(s)``.

    Args:
        count: Quantity.
        word: Singular noun.

    Returns:
        ``"1 tag"`` or ``"2 tags"``.
    """
    return f"{count} {word}{'' if count == 1 else 's'}"


def hotspot_finding(stat: FileStats, min_fixes: int) -> Finding:
    """Build the finding for one hotspot (MEDIUM when fixes keep hitting it).

    Args:
        stat: File stats.
        min_fixes: Fix commits that raise the severity.

    Returns:
        The finding.
    """
    fixes = ""
    if stat.fixes:
        fixes = f" ({stat.fixes} of them {'a fix' if stat.fixes == 1 else 'fixes'})"
    message = (
        f"{stat.path} changed in {stat.commits} commits with {stat.churn} lines of churn"
        f"{fixes}, one of the busiest files in the history window."
    )
    severity = Severity.MEDIUM if stat.fixes >= min_fixes else Severity.LOW
    return HOTSPOT.at(stat.path, message=message, severity=severity)


def branch_finding(life: BranchLife, settings: Settings, base_label: str) -> Finding:
    """Build the finding for one long-lived branch.

    Args:
        life: Branch lifetime.
        settings: Thresholds.
        base_label: Mainline name open branches were measured against.

    Returns:
        The finding: HIGH at ``branch_high_age_days`` or more, except for stale open
        branches (no commit for ``STALE_BRANCH_DAYS``), which are abandoned work and stay
        MEDIUM.
    """
    limit = f"over the {settings.branch_max_age_days:g}-day limit for short-lived branches"
    idle = 0.0 if life.last is None else max(0, life.end - life.last) / DAY
    stale = idle >= STALE_BRANCH_DAYS
    if life.merged:
        bound = "" if life.complete else "at least "
        message = (
            f"Branch {life.name} lived {bound}{life.days:.0f} days from its first commit to "
            f"its merge ({_plural(life.commits, 'commit')}, {_plural(life.files, 'file')}), "
            f"{limit}."
        )
        evidence = f"{life.first_sha[:7]}..{life.end_sha[:7]}"
    else:
        message = (
            f"Branch {life.name} has {_plural(life.commits, 'commit')} not on {base_label}; "
            f"the first is {life.days:.0f} days old"
            f"{f' (stale: last commit {idle:.0f} days ago)' if stale else ''}, {limit}."
        )
        evidence = f"{life.name} since {life.first_sha[:7]}"
    high = life.days >= settings.branch_high_age_days and not stale
    severity = Severity.HIGH if high else Severity.MEDIUM
    return LONG_BRANCH.at(None, key=life.key, evidence=evidence, message=message, severity=severity)


def cadence_finding(  # noqa: PLR0913 - the cadence verdict needs each of these facts
    releases: Sequence[Ref],
    *,
    now: int,
    start: int,
    span_days: float,
    history_days: float,
    shallow: bool,
) -> Finding | None:
    """Judge the release cadence (INFO): rare release tags, or none at all.

    Args:
        releases: Release tags (oldest first).
        now: Window end.
        start: Window start.
        span_days: Window length in days.
        history_days: Age of the oldest commit in days.
        shallow: Whether the history is cut off.

    Returns:
        The finding, or ``None`` when releases are monthly or more frequent, or when a
        tag-less history is too young (or too cut off) to judge.
    """
    if not releases:
        if shallow or history_days < MIN_CADENCE_HISTORY_DAYS:
            return None
        message = (
            f"No release tags in {history_days:.0f} days of history, so release cadence and "
            "deployment frequency cannot be measured."
        )
        return CADENCE.at(None, key="no-tags", message=message)
    stamps = [t.timestamp for t in releases if start <= t.timestamp <= now]
    rate = len(stamps) / (span_days / DAYS_PER_MONTH)
    if rate >= 1.0:
        return None
    if not stamps:
        latest = releases[-1]
        age = max(0, now - latest.timestamp) / DAY
        message = (
            f"No release tag in the last {span_days:.0f} days (latest: {latest.name}, "
            f"{age:.0f} days ago); releases look rare."
        )
        return CADENCE.at(None, key="no-recent-release", message=message)
    gap = median_gap_days(stamps)
    gap_text = "" if gap is None else f", median gap {gap:.0f} days"
    message = (
        f"Only {_plural(len(stamps), 'release tag')} in the last {span_days:.0f} days "
        f"(about {rate:.2f} per month{gap_text}); tags only stand in for releases."
    )
    return CADENCE.at(None, key="rate", message=message)


def silo_finding(silo: Silo) -> Finding:
    """Build the finding for one knowledge silo.

    Args:
        silo: The silo.

    Returns:
        The finding, anchored at the area's directory.
    """
    label = silo.area if silo.area.endswith("/") else f"module {silo.area}"
    message = (
        f"{silo.author} authored {silo.share:.0%} of the {silo.total} commits touching "
        f"{label} (bus factor of one)."
    )
    return SILO.at(silo.path, key=silo.area, message=message)


def cochange_finding(pair: Coupling) -> Finding:
    """Build the finding for one coupled module pair.

    Args:
        pair: The pair.

    Returns:
        The repository-level finding.
    """
    message = (
        f"Modules {pair.a} and {pair.b} changed together in {pair.both} of {pair.either} "
        f"commits touching either ({pair.share:.0%})."
    )
    return COCHANGE.at(None, key=f"{pair.a}<->{pair.b}", message=message)


# --- pipeline -----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Inputs:
    """Everything the phases read (computed once by :func:`analyze`).

    Attributes:
        snap: Snapshot.
        cfg: Configuration.
        ctx: Context (deadline).
        run: Git runner.
        settings: Thresholds.
        history: Canonical commits.
        modules: Module map.
        tags: All tags.
        now: Current time (epoch seconds).
        start: Observation window start.
        span_days: Observation window length.
        shallow: Whether the clone is shallow.
    """

    snap: RepoSnapshot
    cfg: Config
    ctx: Context
    run: GitRunner
    settings: Settings
    history: tuple[Commit, ...]
    modules: ModuleMap
    tags: tuple[Ref, ...]
    now: int
    start: int
    span_days: float
    shallow: bool


@dataclass(frozen=True)
class _Outcome:
    """What one phase contributes.

    Attributes:
        findings: Findings.
        metrics: Metric keys it sets.
        errors: Non-fatal problems.
        partial: ``True`` when the phase stopped at the deadline.
    """

    findings: tuple[Finding, ...]
    metrics: Mapping[str, object]
    errors: tuple[str, ...] = ()
    partial: bool = False


def _activity_phase(inp: _Inputs) -> _Outcome:
    """Team activity over the last 90 days (unknown on shallow clones).

    Args:
        inp: Inputs.

    Returns:
        ``commits_90d`` and ``active_authors_90d``.
    """
    if inp.shallow:
        return _Outcome((), {"commits_90d": None, "active_authors_90d": None})
    count, authors = activity(inp.history, now=inp.now, days=ACTIVE_DAYS)
    return _Outcome((), {"commits_90d": count, "active_authors_90d": authors})


def _keeper(snap: RepoSnapshot) -> Callable[[str], bool]:
    """Build the hotspot path filter: no noise files, no files deleted since.

    Args:
        snap: Snapshot (existence is checked only when its listing is complete).

    Returns:
        The filter.
    """
    check = bool(snap.files) and not snap.truncated
    return lambda path: not is_noise_path(path) and (not check or snap.has(path))


def _hotspot_phase(inp: _Inputs) -> _Outcome:
    """Hotspots and module churn (Book Steps 1 and 7).

    Args:
        inp: Inputs.

    Returns:
        ``HIS-HOTSPOT`` findings, ``hotspots`` and ``module_churn``.
    """
    s = inp.settings
    stats = file_stats(inp.history)
    ranked = rank_hotspots(
        stats.values(),
        top_n=s.hotspot_top_n,
        min_commits=s.hotspot_min_commits,
        min_fixes=s.hotspot_min_fixes,
        keep=_keeper(inp.snap),
    )
    metrics = {
        "hotspots": [{"path": r.path, "commits": r.commits, "churn": r.churn} for r in ranked],
        "module_churn": module_churn(stats.values(), inp.modules),
    }
    return _Outcome(tuple(hotspot_finding(r, s.hotspot_min_fixes) for r in ranked), metrics)


def _list_refs(
    fetch: Callable[[], tuple[Ref, ...]], label: str, errors: list[str]
) -> tuple[Ref, ...]:
    """Read refs, turning git failures into error entries.

    Args:
        fetch: Ref reader.
        label: What is listed (for the error message).
        errors: Error sink.

    Returns:
        The refs, or ``()`` on failure.
    """
    try:
        return fetch()
    except GitError as exc:
        errors.append(f"cannot list {label}: {exc}")
        return ()


def _open_branches(inp: _Inputs) -> tuple[_Outcome, tuple[BranchLife, ...], str]:
    """Measure open branches against the mainline.

    Args:
        inp: Inputs.

    Returns:
        ``(outcome with errors/partial only, lifetimes, mainline label)``.
    """
    errors: list[str] = []
    run = inp.run
    local = _list_refs(lambda: list_branches(run), "branches", errors)
    remote = _list_refs(lambda: list_branches(run, remote=True), "remote branches", errors)
    base = pick_base(local, remote)
    refs = select_open_refs(
        local,
        remote,
        base_sha=base.sha if base else None,
        since=inp.now - HISTORY_DAYS * DAY,
        limit=MAX_OPEN_BRANCHES,
    )
    lives, failures, partial = open_branch_ages(
        run, refs, base=base.sha if base else "HEAD", now=inp.now, expired=inp.ctx.expired
    )
    outcome = _Outcome((), {}, (*errors, *failures), partial)
    return outcome, lives, base.name if base else "HEAD"


def _branch_phase(inp: _Inputs) -> _Outcome:
    """Long-lived branches, merged and open (Book Step 5).

    Args:
        inp: Inputs.

    Returns:
        ``HIS-LONG-BRANCH`` findings and ``branch_lifetimes``.
    """
    merged = merged_branches(inp.history)
    opened: tuple[BranchLife, ...] = ()
    side, base_label = _Outcome((), {}), "HEAD"
    if not inp.shallow:
        side, opened, base_label = _open_branches(inp)
    lives = sorted((*merged, *opened), key=_longest_first)
    limit = inp.settings.branch_max_age_days
    long_lived = [life for life in lives if life.days > limit][:MAX_BRANCH_FINDINGS]
    metrics = {
        "branch_lifetimes": {life.key: round(life.days, 2) for life in lives[:MAX_LIFETIMES]}
    }
    findings = tuple(branch_finding(life, inp.settings, base_label) for life in long_lived)
    return _Outcome(findings, metrics, side.errors, side.partial)


def _cadence_phase(inp: _Inputs) -> _Outcome:
    """Release cadence from release tags (Book Step 5).

    Args:
        inp: Inputs.

    Returns:
        The ``HIS-CADENCE`` finding (if any) and ``releases_per_month``.
    """
    releases = release_tags(inp.tags)
    in_window = [t for t in releases if inp.start <= t.timestamp <= inp.now]
    months = inp.span_days / DAYS_PER_MONTH
    rate = round(len(in_window) / months, 2) if releases else None
    oldest = inp.history[-1].timestamp if inp.history else inp.now
    finding = cadence_finding(
        releases,
        now=inp.now,
        start=inp.start,
        span_days=inp.span_days,
        history_days=(inp.now - oldest) / DAY,
        shallow=inp.shallow,
    )
    return _Outcome(() if finding is None else (finding,), {"releases_per_month": rate})


def _silo_phase(inp: _Inputs) -> _Outcome:
    """Knowledge silos (Extra 1; skipped on shallow clones).

    Args:
        inp: Inputs.

    Returns:
        ``HIS-SILO`` findings.
    """
    if inp.shallow:
        return _Outcome((), {})
    s = inp.settings
    found = silos(inp.history, inp.modules, share=s.silo_share, min_commits=s.silo_min_commits)
    return _Outcome(tuple(silo_finding(silo) for silo in found), {})


def _cochange_phase(inp: _Inputs) -> _Outcome:
    """Change coupling between modules (Book Steps 4 and 7).

    Args:
        inp: Inputs.

    Returns:
        ``HIS-COCHANGE`` findings and ``cochange_pairs``.
    """
    s = inp.settings
    pairs = cochange(
        inp.history, inp.modules, share=s.cochange_share, min_support=s.cochange_min_commits
    )
    metrics = {"cochange_pairs": [[p.a, p.b] for p in pairs]}
    return _Outcome(tuple(cochange_finding(p) for p in pairs), metrics)


def _dora_phase(inp: _Inputs) -> _Outcome:
    """DORA metrics from history proxies plus optional incident records (Extra 1).

    Args:
        inp: Inputs.

    Returns:
        The ``dora`` metric.
    """
    path = f"{inp.cfg.docs_dir.rstrip('/')}/{INCIDENTS_FILE}"
    incidents = parse_incidents(inp.snap.read(path)) if inp.snap.has(path) else None
    dora = dora_metrics(
        inp.history,
        inp.tags,
        now=inp.now,
        start=inp.start,
        span_days=inp.span_days,
        shallow=inp.shallow,
        incidents=incidents,
        cfr_window_s=inp.settings.cfr_window_days * DAY,
        incidents_path=path,
    )
    return _Outcome((), {"dora": dora})


Phase = Callable[[_Inputs], _Outcome]
PHASES: tuple[tuple[str, Phase], ...] = (
    ("activity", _activity_phase),
    ("hotspots", _hotspot_phase),
    ("branches", _branch_phase),
    ("cadence", _cadence_phase),
    ("silos", _silo_phase),
    ("cochange", _cochange_phase),
    ("dora", _dora_phase),
)
"""The analysis Pipeline, cheapest and most valuable phases first."""


def default_metrics(reason: str) -> dict[str, object]:
    """Metrics before any phase ran: unknowns, empties, and a DORA block with reasons.

    Args:
        reason: Why the DORA values are missing.

    Returns:
        A complete metrics mapping (SPEC section 4.5 keys).
    """
    dora: dict[str, object] = dict.fromkeys(DORA_FIELDS)
    dora["missing"] = dict.fromkeys(DORA_FIELDS, reason)
    return {
        "active_authors_90d": None,
        "commits_90d": None,
        "releases_per_month": None,
        "module_churn": {},
        "hotspots": [],
        "branch_lifetimes": {},
        "cochange_pairs": [],
        "dora": dora,
    }


def _inputs(
    snap: RepoSnapshot, cfg: Config, ctx: Context, run: GitRunner
) -> tuple[_Inputs, list[str]]:
    """Gather the shared inputs: history, tags, shallow status and the time window.

    Args:
        snap: Snapshot.
        cfg: Configuration.
        ctx: Context.
        run: Git runner.

    Returns:
        ``(inputs, errors so far)``.
    """
    errors: list[str] = []
    shallow = is_shallow(run)
    if shallow:
        errors.append(SHALLOW_NOTE)
    history = canonical(ctx.facts.commits())
    if not history:
        errors.append(NO_HISTORY)
    all_tags = _list_refs(lambda: list_tags(run), "tags", errors)
    now = int(ctx.now.timestamp())
    evidence = [t.timestamp for t in release_tags(all_tags)]
    if not shallow:  # a shallow clone's oldest commit is the clone depth, not the project age
        evidence += [c.timestamp for c in history[-1:]]
    span = observed_days(now, earliest=min(evidence, default=None))
    inp = _Inputs(
        snap, cfg, ctx, run, Settings.from_config(cfg), history, ctx.facts.module_map(), all_tags,
        now, now - round(span * DAY), span, shallow,
    )  # fmt: skip
    return inp, errors


def analyze(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    """Run the history analysis (Facade over the phase Pipeline).

    Args:
        snap: Snapshot.
        cfg: Configuration.
        ctx: Context; needs ``git``, reads ``facts.commits()`` and ``facts.module_map()``.

    Returns:
        Findings, the SPEC section 4.5 history metrics (``dora`` always carries all four
        fields) and errors; ``metrics["partial"]`` is set when the deadline cut it short.
    """
    if ctx.git is None:
        return AnalyzerResult(NAME, (), default_metrics(NO_GIT), (NO_GIT,))
    inp, errors = _inputs(snap, cfg, ctx, ctx.git)
    metrics = default_metrics(BUDGET_NOTE)
    findings: list[Finding] = []
    partial = False
    for name, phase in PHASES:
        if ctx.expired():
            errors.append(f"time budget reached before the {name} phase; results are partial")
            partial = True
            break
        outcome = phase(inp)
        findings.extend(outcome.findings)
        metrics.update(outcome.metrics)
        errors.extend(outcome.errors)
        if outcome.partial:
            errors.append(f"time budget reached during the {name} phase; results are partial")
            partial = True
            break
    if partial:
        metrics["partial"] = True
    return AnalyzerResult(NAME, sort_findings(findings), metrics, tuple(errors))


ANALYZER = AnalyzerSpec(
    name=NAME,
    steps=(5, 7),
    rules=RULES,
    run=analyze,
    needs_git=True,
    budget_s=15.0,
    thresholds=THRESHOLDS,
)
"""The ``history`` analyzer (Book Steps 5 and 7, Extra 1)."""
