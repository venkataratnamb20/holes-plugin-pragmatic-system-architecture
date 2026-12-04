"""Unit tests for pragmatic_arch.core.paths."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from pragmatic_arch.core import paths
from pragmatic_arch.core.paths import (
    HOME_ENV,
    atomic_write_text,
    cache_dir,
    ensure_private_dir,
    plugin_data_dir,
    plugin_home,
    policy_path,
    repo_key,
    review_cache_path,
    state_dir,
)


@pytest.mark.parametrize(
    ("env", "platform", "expected"),
    [
        ({"PRAGMATIC_ARCH_HOME": "/pa/home", "XDG_DATA_HOME": "/xdg"}, "linux", "/pa/home"),
        ({"PRAGMATIC_ARCH_HOME": "C:/pa", "LOCALAPPDATA": "C:/L"}, "win32", "C:/pa"),
        ({"XDG_DATA_HOME": "/xdg", "HOME": "/home/ada"}, "linux", "/xdg/pragmatic-arch"),
        (
            {"XDG_DATA_HOME": "rel/xdg", "HOME": "/home/ada"},
            "linux",
            "/home/ada/.local/share/pragmatic-arch",
        ),
        ({"HOME": "/home/ada"}, "linux", "/home/ada/.local/share/pragmatic-arch"),
        ({"HOME": "/home/ada"}, "freebsd14", "/home/ada/.local/share/pragmatic-arch"),
        (
            {"HOME": "/Users/ada", "XDG_DATA_HOME": "/xdg"},
            "darwin",
            "/Users/ada/Library/Application Support/pragmatic-arch",
        ),
        (
            {"LOCALAPPDATA": "C:/Users/ada/AppData/Local"},
            "win32",
            "C:/Users/ada/AppData/Local/pragmatic-arch",
        ),
        ({"USERPROFILE": "C:/Users/ada"}, "win32", "C:/Users/ada/AppData/Local/pragmatic-arch"),
    ],
)
def test_plugin_home_per_platform(env: dict[str, str], platform: str, expected: str) -> None:
    assert plugin_home(env, platform=platform).as_posix() == expected


def test_plugin_home_ignores_claude_plugin_data() -> None:
    # Hooks get CLAUDE_PLUGIN_DATA, the Bash tool running `pa` does not: both must agree.
    hook_env = {"HOME": "/home/ada", "CLAUDE_PLUGIN_DATA": "/claude/data/pragmatic-arch"}
    bash_env = {"HOME": "/home/ada"}
    assert plugin_home(hook_env, platform="linux") == plugin_home(bash_env, platform="linux")
    assert state_dir(hook_env) == state_dir(bash_env)
    assert policy_path(hook_env) == policy_path(bash_env)
    assert review_cache_path("/repo", hook_env) == review_cache_path("/repo", bash_env)


def test_plugin_home_defaults_to_the_running_platform() -> None:
    env = {"HOME": "/home/ada", "USERPROFILE": "/home/ada", "LOCALAPPDATA": "/local"}
    assert plugin_home(env) == plugin_home(env, platform=sys.platform)


def test_plugin_data_dir_is_a_stable_alias() -> None:
    assert plugin_data_dir is plugin_home
    assert HOME_ENV == "PRAGMATIC_ARCH_HOME"


def test_plugin_home_falls_back_to_real_home_then_temp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path))
    assert plugin_home({}, platform="linux") == tmp_path / ".local/share/pragmatic-arch"

    def no_home(cls: type) -> Path:
        raise RuntimeError("no home")

    monkeypatch.setattr(Path, "home", classmethod(no_home))
    monkeypatch.setattr(paths.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    assert plugin_home({}, platform="linux") == tmp_path / "tmp/.local/share/pragmatic-arch"


def test_cache_dir_is_keyed_by_resolved_root(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real)
    env = {"PRAGMATIC_ARCH_HOME": str(tmp_path / "data")}
    assert repo_key(real) == repo_key(alias)
    assert len(repo_key(real)) == 16
    assert cache_dir(alias, env) == tmp_path / "data" / "cache" / repo_key(real)
    assert review_cache_path(real, env) == cache_dir(real, env) / "last-review.json"
    assert repo_key(tmp_path / "other") != repo_key(real)


def test_state_and_policy_paths(tmp_path: Path) -> None:
    env = {"PRAGMATIC_ARCH_HOME": str(tmp_path)}
    assert state_dir(env) == tmp_path / "state"
    assert policy_path(env) == tmp_path / "policy.json"
    assert policy_path({**env, "PRAGMATIC_ARCH_POLICY": "/etc/pa.json"}) == Path("/etc/pa.json")


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_ensure_private_dir_is_0700(tmp_path: Path) -> None:
    target = ensure_private_dir(tmp_path / "a" / "b")
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    assert ensure_private_dir(target) == target


def test_atomic_write_text_uses_lf_and_utf8(tmp_path: Path) -> None:
    target = atomic_write_text(tmp_path / "out" / "r.md", "héllo\r\nworld\n")
    assert target.read_bytes() == "héllo\r\nworld\n".encode()
    atomic_write_text(target, "a\nb\n")
    assert target.read_text(encoding="utf-8") == "a\nb\n"
    assert [p.name for p in target.parent.iterdir()] == ["r.md"]


def test_atomic_write_text_cleans_up_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(src: str, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(paths.os, "replace", boom)
    with pytest.raises(OSError, match="disk full"):
        atomic_write_text(tmp_path / "x.txt", "data")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_atomic_write_text_modes_follow_umask_or_stay_private(tmp_path: Path) -> None:
    old = os.umask(0o022)
    try:
        shared = atomic_write_text(tmp_path / "shared.md", "x")
        private = atomic_write_text(tmp_path / "private.json", "x", private=True)
        os.umask(0o077)
        strict = atomic_write_text(tmp_path / "strict.md", "x")
    finally:
        os.umask(old)
    assert stat.S_IMODE(shared.stat().st_mode) == 0o644
    assert stat.S_IMODE(private.stat().st_mode) == 0o600
    assert stat.S_IMODE(strict.stat().st_mode) == 0o600


def test_atomic_write_text_refuses_symlinked_targets(tmp_path: Path) -> None:
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    link = tmp_path / "link.txt"
    link.symlink_to(victim)
    with pytest.raises(OSError, match="symlink"):
        atomic_write_text(link, "evil", refuse_symlink=True)
    assert victim.read_text(encoding="utf-8") == "keep"
    assert link.is_symlink()


def test_create_new_text_never_replaces_and_leaves_no_temp_files(tmp_path: Path) -> None:
    from pragmatic_arch.core.paths import create_new_text

    target = create_new_text(tmp_path / "d" / "0001-a.md", "a\n")
    assert target.read_bytes() == b"a\n"
    with pytest.raises(FileExistsError):
        create_new_text(target, "b\n")
    link = tmp_path / "d" / "0002-b.md"
    link.symlink_to(tmp_path / "elsewhere.md")
    with pytest.raises(FileExistsError):
        create_new_text(link, "c\n")
    assert not (tmp_path / "elsewhere.md").exists()
    assert sorted(p.name for p in target.parent.iterdir()) == ["0001-a.md", "0002-b.md"]
    assert target.read_text(encoding="utf-8") == "a\n"


def test_create_new_text_falls_back_to_exclusive_create_without_hard_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pragmatic_arch.core.paths import create_new_text

    def no_links(src: object, dst: object) -> None:
        raise PermissionError("hard links unsupported")

    monkeypatch.setattr(paths.os, "link", no_links)
    target = create_new_text(tmp_path / "x.md", "a\n")
    assert target.read_bytes() == b"a\n"
    with pytest.raises(FileExistsError):
        create_new_text(target, "b\n")
    (tmp_path / "planted.md").symlink_to(tmp_path / "victim.md")
    with pytest.raises(FileExistsError):
        create_new_text(tmp_path / "planted.md", "c\n")
    assert not (tmp_path / "victim.md").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["planted.md", "x.md"]


def test_relative_plugin_home_is_ignored(tmp_path: Path) -> None:
    env = {"PRAGMATIC_ARCH_HOME": "relative/home", "HOME": str(tmp_path)}
    assert plugin_home(env, platform="linux") == tmp_path / ".local/share/pragmatic-arch"


def test_atomic_write_text_cleans_up_when_permissions_cannot_be_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse() -> int:
        raise OSError("no umask")

    monkeypatch.setattr(paths, "shared_file_mode", refuse)
    with pytest.raises(OSError, match="no umask"):
        atomic_write_text(tmp_path / "x.md", "data")
    assert list(tmp_path.iterdir()) == []
