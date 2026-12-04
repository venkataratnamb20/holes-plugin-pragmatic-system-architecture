"""Tests for the shared fixtures in tests/conftest.py (other agents rely on them)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.core import gitio
from pragmatic_arch.core.gitio import Commit, FileChange, GitError, Ref
from pragmatic_arch.core.paths import plugin_home


def test_make_repo_writes_text_and_bytes(make_repo: Callable[..., Path], tmp_path: Path) -> None:
    root = make_repo({"src/a.py": "x = 1\n", "bin/blob": b"\x00\x01"})
    assert root == tmp_path / "repo"
    assert (root / "src/a.py").read_text(encoding="utf-8") == "x = 1\n"
    assert (root / "bin/blob").read_bytes() == b"\x00\x01"
    other = make_repo(tmp_path / "other", {"README.md": "# hi\n"})
    assert (other / "README.md").exists()
    assert make_repo(tmp_path / "empty").is_dir()


def test_fake_git_matches_exact_args_then_subcommand(fake_git: Callable[..., object]) -> None:
    run = fake_git({("log", "-1"): "exact", "log": "any log", "status": GitError("boom")})
    assert run(["log", "-1"]) == "exact"  # type: ignore[operator]
    assert run(["log", "--numstat"]) == "any log"  # type: ignore[operator]
    with pytest.raises(GitError, match="boom"):
        run(["status"])  # type: ignore[operator]
    with pytest.raises(GitError, match="no response"):
        run(["diff"])  # type: ignore[operator]
    with pytest.raises(GitError):
        run([])  # type: ignore[operator]
    assert run.calls == [("log", "-1"), ("log", "--numstat"), ("status",), ("diff",), ()]  # type: ignore[attr-defined]


def test_fake_git_history_serves_gitio(fake_git_history: Callable[..., gitio.GitRunner]) -> None:
    commits = [
        Commit("c" * 40, "Ada", "a@x", 300, "three", ("b" * 40,), (FileChange("a.py", 1, 0),)),
        Commit("b" * 40, "Bob", "b@x", 200, "two", ("a" * 40,), ()),
        Commit("a" * 40, "Ada", "a@x", 100, "one", (), (FileChange("img.png", None, None),)),
    ]
    run = fake_git_history(
        commits=commits,
        tags=[Ref("v1", "a" * 40, 100)],
        branches=[Ref("main", "c" * 40, 300)],
        remote_branches=[Ref("origin/main", "c" * 40, 300)],
    )
    assert gitio.is_repo(run)
    assert gitio.log(run) == tuple(commits)
    assert gitio.log(run, max_commits=1) == (commits[0],)
    assert [c.subject for c in gitio.log(run, since_epoch=150)] == ["three", "two"]
    assert gitio.tags(run) == (Ref("v1", "a" * 40, 100),)
    assert gitio.branches(run) == (Ref("main", "c" * 40, 300),)
    assert gitio.branches(run, remote=True) == (Ref("origin/main", "c" * 40, 300),)
    with pytest.raises(GitError):
        run(["blame", "x"])
    with pytest.raises(GitError):
        run([])
    assert gitio.log(run, since_epoch=None) == tuple(commits)


def test_fake_git_history_ignores_unparseable_since(
    fake_git_history: Callable[..., gitio.GitRunner],
) -> None:
    run = fake_git_history(commits=[Commit("a" * 40, "A", "a@x", 1, "s", (), ())])
    assert len(gitio.parse_log(run(["log", "--since=yesterday"]))) == 1


def test_fixed_now_and_context(fixed_now: object, context: object) -> None:
    assert str(fixed_now) == "2026-01-15 12:00:00+00:00"
    assert context.now == fixed_now  # type: ignore[attr-defined]
    assert context.git is None  # type: ignore[attr-defined]


def test_git_repo_creates_a_real_repository(git_repo: Callable[..., Path]) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    run = gitio.make_runner(root)
    (commit,) = gitio.log(run)
    assert commit.subject == "initial"
    assert commit.author == "Ada"


def test_make_snapshot_and_fixed_ctx(
    make_snapshot: Callable[..., object], fixed_ctx: object, context: object
) -> None:
    snap = make_snapshot({"a.py": "x\n"})
    assert snap.read("a.py") == "x\n"  # type: ignore[attr-defined]
    assert fixed_ctx is context


def test_plugin_environment_is_isolated() -> None:
    import os

    home = Path(os.environ["PRAGMATIC_ARCH_HOME"])
    assert home.is_dir()
    assert plugin_home(os.environ) == home
    # Explicit env mappings without PRAGMATIC_ARCH_HOME resolve to the same temp dir, so a
    # test can never touch the developer's real plugin home.
    assert plugin_home({}) == home
    assert plugin_home({"CLAUDE_PLUGIN_DATA": "/elsewhere"}) == home
    assert Path(os.environ["CLAUDE_PLUGIN_DATA"]) == home  # legacy tests only; ignored
    assert Path.home() == Path(os.environ["HOME"])
    assert Path(os.environ["HOME"]) in home.parents
    for name in ("PRAGMATIC_ARCH_POLICY", "PRAGMATIC_ARCH_NOW", "PRAGMATIC_ARCH_DEBUG"):
        assert name not in os.environ
    assert "XDG_DATA_HOME" not in os.environ
    assert "LOCALAPPDATA" not in os.environ


def test_fake_git_history_is_a_full_clone_by_default(
    fake_git_history: Callable[..., gitio.GitRunner],
) -> None:
    run = fake_git_history()
    assert run(["rev-parse", "--is-shallow-repository"]) == "false\n"
    assert run(["rev-parse", "--is-inside-work-tree"]) == "true\n"
    shallow = fake_git_history(shallow=True)
    assert shallow(["rev-parse", "--is-shallow-repository"]) == "true\n"
    assert gitio.is_repo(shallow)
