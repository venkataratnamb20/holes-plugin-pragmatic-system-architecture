"""Integration tests: pragmatic_arch.core.gitio against a real git repository."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from pragmatic_arch.core.gitio import (
    FileChange,
    GitError,
    branches,
    is_repo,
    log,
    ls_files,
    make_runner,
    merge_commits,
    tags,
)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def _git(root: Path, *args: str, when: int = 1_700_000_000) -> None:
    stamp = f"@{when} +0000"
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Ada Lovelace",
        "GIT_AUTHOR_EMAIL": "ada@example.invalid",
        "GIT_COMMITTER_NAME": "Ada Lovelace",
        "GIT_COMMITTER_EMAIL": "ada@example.invalid",
        "GIT_AUTHOR_DATE": stamp,
        "GIT_COMMITTER_DATE": stamp,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "HOME": str(root.parent),
    }
    argv = ["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args]
    subprocess.run(argv, cwd=root, env=env, check=True, capture_output=True)


@pytest.fixture
def history_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "log.showSignature", "true")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    (root / "logo.png").write_bytes(b"\x89PNG\x00\x01\x02")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "feat: initial | with pipe", when=1_700_000_000)
    _git(root, "tag", "v0.1.0")
    _git(root, "checkout", "-q", "-b", "feature/rename")
    (root / "lib").mkdir()
    _git(root, "mv", "src/app.py", "lib/app.py")
    _git(root, "commit", "-q", "-m", "refactor: move app => lib", when=1_700_000_100)
    _git(root, "checkout", "-q", "main")
    (root / "café notes.md").write_text("hi\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "docs: notes", when=1_700_000_200)
    _git(
        root,
        "merge",
        "-q",
        "--no-ff",
        "-m",
        "Merge branch 'feature/rename'",
        "feature/rename",
        when=1_700_000_300,
    )
    _git(root, "tag", "-a", "v0.2.0", "-m", "release 0.2.0", when=1_700_000_400)
    return root


def test_log_reads_real_history(history_repo: Path) -> None:
    run = make_runner(history_repo)
    assert is_repo(run)
    commits = log(run)
    subjects = [c.subject for c in commits]
    assert subjects[0] == "Merge branch 'feature/rename'"
    assert set(subjects[1:]) == {
        "docs: notes",
        "refactor: move app => lib",
        "feat: initial | with pipe",
    }
    by_subject = {c.subject: c for c in commits}
    assert by_subject["refactor: move app => lib"].files == (
        FileChange("lib/app.py", 0, 0, old_path="src/app.py"),
    )
    initial = by_subject["feat: initial | with pipe"]
    assert FileChange("logo.png", None, None) in initial.files
    assert FileChange("src/app.py", 2, 0) in initial.files
    assert by_subject["docs: notes"].files == (FileChange("café notes.md", 1, 0),)
    assert initial.author == "Ada Lovelace"
    assert initial.timestamp == 1_700_000_000
    assert merge_commits(commits) == (commits[0],)
    assert len(commits[0].parents) == 2


def test_log_filters_by_time_count_and_path(history_repo: Path) -> None:
    run = make_runner(history_repo)
    assert len(log(run, max_commits=2)) == 2
    recent = log(run, since_epoch=1_700_000_150)
    assert {c.subject for c in recent} == {"docs: notes", "Merge branch 'feature/rename'"}
    only_lib = log(run, paths=["lib"])
    assert [c.subject for c in only_lib] == ["refactor: move app => lib"]


def test_tags_and_branches(history_repo: Path) -> None:
    run = make_runner(history_repo)
    found = {t.name: t for t in tags(run)}
    assert set(found) == {"v0.1.0", "v0.2.0"}
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=history_repo, capture_output=True, text=True, check=True
    ).stdout.strip()
    assert found["v0.2.0"].sha == head
    assert found["v0.2.0"].timestamp == 1_700_000_400
    assert {b.name for b in branches(run)} == {"main", "feature/rename"}
    assert branches(run, remote=True) == ()


def test_log_paths_are_relative_to_a_subdirectory_root(history_repo: Path) -> None:
    commits = log(make_runner(history_repo / "lib"))
    files = [f for c in commits for f in c.files]
    assert files == [FileChange("app.py", 2, 0)]


def test_runner_errors_outside_a_repository(tmp_path: Path) -> None:
    run = make_runner(tmp_path)
    assert not is_repo(run)
    with pytest.raises(GitError):
        log(run)


def test_ls_files_lists_tracked_and_untracked_but_not_ignored(history_repo: Path) -> None:
    (history_repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
    (history_repo / "debug.log").write_text("x", encoding="utf-8")
    (history_repo / "new file.txt").write_text("x", encoding="utf-8")
    listed = set(ls_files(make_runner(history_repo)))
    assert {"lib/app.py", "logo.png", "new file.txt", ".gitignore", "caf\u00e9 notes.md"} <= listed
    assert "debug.log" not in listed


def test_repository_hooks_and_fsmonitor_are_never_run(history_repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    hook = history_repo / ".git" / "hooks" / "fsmonitor-watchman"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    hook.chmod(0o755)
    _git(history_repo, "config", "core.fsmonitor", str(hook))
    ls_files(make_runner(history_repo))
    log(make_runner(history_repo), max_commits=1)
    assert not marker.exists()
