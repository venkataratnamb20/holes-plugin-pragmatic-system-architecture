"""Unit tests for pragmatic_arch.core.paths."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from pragmatic_arch.core import paths
from pragmatic_arch.core.paths import (
    atomic_write_text,
    cache_dir,
    ensure_private_dir,
    plugin_data_dir,
    policy_path,
    repo_key,
    review_cache_path,
    state_dir,
)


@pytest.mark.parametrize(
    ("env", "windows", "expected"),
    [
        ({"CLAUDE_PLUGIN_DATA": "/plugin/data"}, False, "/plugin/data"),
        ({"XDG_DATA_HOME": "/xdg"}, False, "/xdg/pragmatic-arch"),
        ({"HOME": "/home/ada"}, False, "/home/ada/.local/share/pragmatic-arch"),
        (
            {"LOCALAPPDATA": "C:/Users/ada/AppData/Local"},
            True,
            "C:/Users/ada/AppData/Local/pragmatic-arch",
        ),
        ({"USERPROFILE": "C:/Users/ada"}, True, "C:/Users/ada/AppData/Local/pragmatic-arch"),
    ],
)
def test_plugin_data_dir(env: dict[str, str], windows: bool, expected: str) -> None:
    assert plugin_data_dir(env, is_windows=windows).as_posix() == expected


def test_plugin_data_dir_falls_back_to_real_home_then_temp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path))
    assert plugin_data_dir({}, is_windows=False) == tmp_path / ".local/share/pragmatic-arch"

    def no_home(cls: type) -> Path:
        raise RuntimeError("no home")

    monkeypatch.setattr(Path, "home", classmethod(no_home))
    monkeypatch.setattr(paths.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    assert plugin_data_dir({}, is_windows=False) == tmp_path / "tmp/.local/share/pragmatic-arch"


def test_cache_dir_is_keyed_by_resolved_root(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real)
    env = {"CLAUDE_PLUGIN_DATA": str(tmp_path / "data")}
    assert repo_key(real) == repo_key(alias)
    assert len(repo_key(real)) == 16
    assert cache_dir(alias, env) == tmp_path / "data" / "cache" / repo_key(real)
    assert review_cache_path(real, env) == cache_dir(real, env) / "last-review.json"
    assert repo_key(tmp_path / "other") != repo_key(real)


def test_state_and_policy_paths(tmp_path: Path) -> None:
    env = {"CLAUDE_PLUGIN_DATA": str(tmp_path)}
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
