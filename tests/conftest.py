"""Generic fixtures shared by every test layer (owned by the CORE agent; keep it small).

Fixtures:
    make_repo: write a tiny repository into ``tmp_path`` and return its root.
        ``make_repo({"src/app.py": "print(1)\\n", "img.bin": b"\\x00"})`` → ``Path``.
        Also accepts the explicit form ``make_repo(tmp_path / "x", {...})``. Keys are POSIX
        relative paths; values are ``str`` (written UTF-8) or ``bytes``.
    fake_git: build a deterministic :data:`~pragmatic_arch.core.gitio.GitRunner`.
        ``fake_git({"rev-parse": "true\\n", ("log", "-1"): "..."})`` → runner. Keys are
        either the git sub-command (first argument) or the exact argument tuple; values
        are stdout strings or exceptions to raise. Unmatched calls raise ``GitError``.
        Every call is recorded in ``runner.calls`` (list of argument tuples).
    fake_git_history: a runner that answers ``gitio.is_repo/log/tags/branches`` from
        objects: ``fake_git_history(commits=[Commit(...)], tags=[Ref(...)])``. ``log``
        honours ``--max-count`` and ``--since`` so analyzers see realistic slices.
        ``rev-parse --is-shallow-repository`` answers ``false`` (a full clone) unless
        ``shallow=True``; any other ``rev-parse`` answers ``true``.
    fixed_now: ``datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)`` — never use the real clock.
    context: ``Context(git=None, now=fixed_now)`` for analyzers that do not need git.
    make_snapshot: in-memory snapshot, no disk:
        ``make_snapshot({"src/a.py": "x = 1\\n"})`` → ``RepoSnapshot`` (``snapshot_from_texts``).
    fixed_ctx: alias of ``context``; pass ``StaticFacts`` via ``dataclasses.replace(ctx,
        facts=StaticFacts(ModuleMap(...)))`` when an analyzer reads ``ctx.facts``.
    git_repo: like ``make_repo`` but also runs ``git init`` + one commit with fixed
        author and dates (``git_repo({"a.py": "x = 1\\n"})``); needs a git binary.

Analyzer tests typically do::

    def test_rule(make_repo, context):
        root = make_repo({"src/a.py": "..."})
        result = ANALYZER(snapshot(root), parse_config({}), context)

An autouse fixture points ``HOME`` and ``PRAGMATIC_ARCH_HOME`` (the plugin home: cache,
state, policy) at a temp dir and clears ``PRAGMATIC_ARCH_POLICY``/``_NOW``/``_DEBUG`` so no
test touches real user data. Point a test at its own plugin home with
``{"PRAGMATIC_ARCH_HOME": str(tmp_path)}``; ``CLAUDE_PLUGIN_DATA`` is ignored by the code.

Hypothesis runs with the ``deterministic`` profile (derandomised, no deadline) unless
``HYPOTHESIS_PROFILE`` selects another registered profile.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

from pragmatic_arch.core.fs import RepoSnapshot, snapshot_from_texts
from pragmatic_arch.core.gitio import Commit, GitError, Ref, format_log, format_refs
from pragmatic_arch.core.paths import HOME_ENV, plugin_home
from pragmatic_arch.core.registry import Context

settings.register_profile(
    "deterministic",
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.register_profile("explore", deadline=None, max_examples=1000)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "deterministic"))

FileTree = Mapping[str, "str | bytes"]


def _write_tree(root: Path, files: FileTree) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8", newline="")
    return root


@pytest.fixture(autouse=True)
def _isolated_plugin_environment(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep every test away from the developer's real plugin home, policy and clock.

    ``HOME``/``USERPROFILE`` point at a fresh temp dir and ``XDG_DATA_HOME``/
    ``LOCALAPPDATA`` are cleared, so even an explicit env mapping without
    ``PRAGMATIC_ARCH_HOME`` resolves inside it; ``PRAGMATIC_ARCH_HOME`` is set to that same
    directory. ``CLAUDE_PLUGIN_DATA`` (ignored by the code) is set to it too for legacy
    tests. Policy/clock/debug overrides are cleared; tests opt back in with ``monkeypatch``.
    """
    home = tmp_path_factory.mktemp("home")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    for name in (
        "XDG_DATA_HOME",
        "LOCALAPPDATA",
        "PRAGMATIC_ARCH_POLICY",
        "PRAGMATIC_ARCH_NOW",
        "PRAGMATIC_ARCH_DEBUG",
    ):
        monkeypatch.delenv(name, raising=False)
    plugin_dir = plugin_home({"HOME": str(home), "USERPROFILE": str(home)})
    plugin_dir.mkdir(parents=True)
    monkeypatch.setenv(HOME_ENV, str(plugin_dir))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(plugin_dir))


@pytest.fixture
def make_repo(tmp_path: Path) -> Callable[..., Path]:
    """Return a factory writing a file tree and returning the repository root."""

    def _make(root_or_files: Path | FileTree, files: FileTree | None = None) -> Path:
        if isinstance(root_or_files, Path):
            return _write_tree(root_or_files, files or {})
        return _write_tree(tmp_path / "repo", root_or_files)

    return _make


class FakeGit:
    """Callable fake :data:`GitRunner` answering from a lookup table and recording calls."""

    def __init__(self, responses: Mapping[str | tuple[str, ...], str | BaseException]) -> None:
        """Store the response table.

        Args:
            responses: Map of sub-command or exact argument tuple to stdout or exception.
        """
        self.responses = dict(responses)
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, args: Sequence[str]) -> str:
        """Answer one git invocation.

        Args:
            args: git arguments without the leading ``git``.

        Returns:
            The canned stdout.

        Raises:
            GitError: When no response matches (or the canned response is an exception).
        """
        key = tuple(args)
        self.calls.append(key)
        answer = self.responses.get(key, self.responses.get(key[0] if key else ""))
        if answer is None:
            raise GitError(f"fake git: no response for {' '.join(key)}")
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.fixture
def fake_git() -> Callable[[Mapping[str | tuple[str, ...], str | BaseException]], FakeGit]:
    """Return a factory for :class:`FakeGit` runners."""
    return FakeGit


def _arg_value(args: Sequence[str], prefix: str) -> str | None:
    return next((a[len(prefix) :] for a in args if a.startswith(prefix)), None)


def _since_epoch(raw: str | None) -> int | None:
    if raw is None:
        return None
    match = re.match(r"(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})", raw)
    if not match:
        return None
    parts = [int(p) for p in match.groups()]
    return int(datetime(*parts, tzinfo=timezone.utc).timestamp())


def _history_runner(
    commits: Sequence[Commit],
    tags: Sequence[Ref],
    branches: Sequence[Ref],
    remote_branches: Sequence[Ref],
    *,
    shallow: bool = False,
) -> Callable[[Sequence[str]], str]:
    def run(args: Sequence[str]) -> str:
        if not args:
            raise GitError("fake git: empty command")
        if args[0] == "rev-parse":
            answer = shallow if "--is-shallow-repository" in args else True
            return "true\n" if answer else "false\n"
        if args[0] == "log":
            limit = int(_arg_value(args, "--max-count=") or len(commits))
            since = _since_epoch(_arg_value(args, "--since="))
            chosen = [c for c in commits if since is None or c.timestamp >= since]
            return format_log(chosen[:limit])
        if args[0] == "for-each-ref":
            refs = {"refs/tags": tags, "refs/heads": branches, "refs/remotes": remote_branches}
            return format_refs(refs.get(args[-1], ()))
        raise GitError(f"fake git: unsupported command {args[0]}")

    return run


@pytest.fixture
def fake_git_history() -> Callable[..., Callable[[Sequence[str]], str]]:
    """Return a factory for runners that serve ``Commit``/``Ref`` objects to ``gitio``."""

    def _make(
        commits: Iterable[Commit] = (),
        tags: Iterable[Ref] = (),
        branches: Iterable[Ref] = (),
        remote_branches: Iterable[Ref] = (),
        *,
        shallow: bool = False,
    ) -> Callable[[Sequence[str]], str]:
        return _history_runner(
            tuple(commits), tuple(tags), tuple(branches), tuple(remote_branches), shallow=shallow
        )

    return _make


@pytest.fixture
def fixed_now() -> datetime:
    """Return the injected clock value used across tests."""
    return datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def context(fixed_now: datetime) -> Context:
    """Return an analyzer context without git and with the fixed clock."""
    return Context(git=None, now=fixed_now)


@pytest.fixture
def fixed_ctx(context: Context) -> Context:
    """Alias of :func:`context` (the name used in the planning reviews)."""
    return context


@pytest.fixture
def make_snapshot() -> Callable[[Mapping[str, str]], RepoSnapshot]:
    """Return a factory for in-memory snapshots (no disk access)."""
    return snapshot_from_texts


@pytest.fixture
def git_repo(make_repo: Callable[..., Path]) -> Callable[..., Path]:
    """Return a factory creating a *real* git repository with one commit (needs git).

    ``git_repo({"a.py": "x = 1\\n"})`` → root path; author/committer identities and dates
    are fixed so results are deterministic.
    """

    def _make(files: FileTree) -> Path:
        root = make_repo(files)
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "Ada",
            "GIT_AUTHOR_EMAIL": "ada@example.invalid",
            "GIT_COMMITTER_NAME": "Ada",
            "GIT_COMMITTER_EMAIL": "ada@example.invalid",
            "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00",
            "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00",
            # Isolate from the developer's global/system git config (signing, hooks...).
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        for argv in (
            ["git", "init", "-q", "-b", "main"],
            ["git", "add", "-A"],
            ["git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "initial"],
        ):
            subprocess.run(argv, cwd=root, env=env, check=True, capture_output=True)
        return root

    return _make
