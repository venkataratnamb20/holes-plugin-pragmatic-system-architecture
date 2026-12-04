"""Unit tests for the decision-log I/O edge (``pragmatic_arch.adr.store``)."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from pragmatic_arch.adr.store import (
    create_file,
    display_path,
    first_committed_text,
    git_history,
    known_drivers,
    load_log,
    read_utf8,
    record_names,
    resolve_dir,
    write_if_changed,
)
from pragmatic_arch.core.config import Config
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.gitio import GitError

MakeRepo = Callable[..., Path]

RECORD = "# 1. Use X\n\nDate: 2026-01-01\n"


def test_resolve_dir_precedence(make_repo: MakeRepo) -> None:
    root = make_repo({"docs/adr/0001-x.md": RECORD, "adr/0001-y.md": RECORD})
    assert resolve_dir(root, Config(), "custom") == root / "custom"
    assert resolve_dir(root, Config(adr_dir="decisions"), None) == root / "decisions"
    assert resolve_dir(root, Config(), None) == root / "docs/adr"
    (root / "architecture-decision-log").mkdir()
    assert resolve_dir(root, Config(), None) == root / "architecture-decision-log"


def test_resolve_dir_default_when_nothing_exists(tmp_path: Path) -> None:
    assert resolve_dir(tmp_path, Config(), None) == tmp_path / "architecture-decision-log"


def test_display_path(tmp_path: Path) -> None:
    inside = tmp_path / "a" / "b"
    assert display_path(tmp_path, inside) == "a/b"
    assert display_path(tmp_path, tmp_path) == ""
    outside = tmp_path.parent / "elsewhere"
    assert display_path(tmp_path, outside) == outside.resolve().as_posix()


def test_record_names_filters_non_records(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "adl/0002-b.adoc": RECORD,
            "adl/0001-a.md": RECORD,
            "adl/README.md": "# index\n",
            "adl/0000-template.md": RECORD,
            "adl/0003-diagram.png": b"\x89PNG",
            "adl/0004-sub/0005-nested.md": RECORD,
            "outside.md": RECORD,
        }
    )
    with contextlib.suppress(OSError, NotImplementedError):  # platforms without symlinks
        (root / "adl" / "0006-link.md").symlink_to(root / "outside.md")
    assert record_names(root / "adl") == ("0001-a.md", "0002-b.adoc")
    assert record_names(root / "missing") == ()


def test_load_log_missing_directory(tmp_path: Path) -> None:
    log = load_log(tmp_path, tmp_path / "architecture-decision-log")
    assert (log.exists, log.records, dict(log.texts), log.display) == (
        False,
        (),
        {},
        "architecture-decision-log",
    )


def test_load_log_parses_records_and_marks_unreadable_files(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "adl/0001-a.md": RECORD,
            "adl/0002-binary.md": b"\x00\x01\x02 binary",
            "adl/0003-empty.md": "",
        }
    )
    log = load_log(root, root / "adl")
    assert log.exists
    assert log.display == "adl"
    assert [r.filename for r in log.records] == ["0001-a.md", "0002-binary.md", "0003-empty.md"]
    assert [r.readable for r in log.records] == [True, False, True]
    assert log.records[0].title == "Use X"
    assert log.texts["0001-a.md"] == RECORD


def test_create_file_never_overwrites(tmp_path: Path) -> None:
    target = tmp_path / "adl" / "0001-x.md"
    assert create_file(target, "a\n") == target
    assert target.read_bytes() == b"a\n"
    with pytest.raises(ConfigError, match="already exists"):
        create_file(target, "b\n")
    assert target.read_text(encoding="utf-8") == "a\n"


def test_read_utf8_and_write_if_changed(tmp_path: Path) -> None:
    path = tmp_path / "README.md"
    assert read_utf8(path) is None
    assert write_if_changed(path, "x\n") is True
    assert write_if_changed(path, "x\n") is False
    path.write_bytes(b"\xef\xbb\xbfhello\n")
    assert read_utf8(path) == "hello\n"
    path.write_bytes(b"\xff\xfe bad")
    with pytest.raises(ConfigError, match="not UTF-8"):
        write_if_changed(path, "y\n")
    assert path.read_bytes() == b"\xff\xfe bad"


def test_first_committed_text_follows_renames(fake_git: Callable[..., object]) -> None:
    run = fake_git(
        {
            "log": "\x1enewsha\n\n0002-b.md\n\x1eoldsha\n\n0002-a.md\n",
            ("show", "oldsha:./0002-a.md"): "first\r\nversion\n",
        }
    )
    assert first_committed_text(run, "0002-b.md") == "first\nversion\n"  # type: ignore[arg-type]
    assert run.calls[0][-2:] == ("--", "0002-b.md")  # type: ignore[attr-defined]


def test_first_committed_text_without_path_line_and_uncommitted(
    fake_git: Callable[..., object],
) -> None:
    run = fake_git({"log": "\x1eabc\n", ("show", "abc:./0001-x.md"): "v1\n"})
    assert first_committed_text(run, "0001-x.md") == "v1\n"  # type: ignore[arg-type]
    assert first_committed_text(fake_git({"log": ""}), "0001-x.md") is None  # type: ignore[arg-type]


def test_git_history_outside_a_repository(fake_git: Callable[..., object]) -> None:
    run = fake_git({"rev-parse": GitError("not a repo")})
    history, notes = git_history(run, ["0001-x.md"], {"0001-x.md": "now"})  # type: ignore[arg-type]
    assert history == {}
    assert "not inside a git work tree" in notes[0]


def test_git_history_collects_committed_records_and_notes_failures(
    fake_git: Callable[..., object],
) -> None:
    def run(args: Sequence[str]) -> str:
        if args[0] == "rev-parse":
            return "true\n"
        name = args[-1]
        if args[0] == "show":
            return "first\n"
        if name == "0002-new.md":
            return ""
        if name == "0003-broken.md":
            raise GitError("boom")
        return "\x1esha\n\n0001-old.md\n"

    texts = {"0001-old.md": "now\n", "0002-new.md": "x", "0003-broken.md": "y"}
    history, notes = git_history(run, list(texts), texts)
    assert history == {"0001-old.md": ("first\n", "now\n")}
    assert notes == ("git immutability check skipped for 0003-broken.md: boom",)


def test_known_drivers(make_repo: MakeRepo) -> None:
    block = (
        "```pragmatic-arch drivers\n"
        '{"drivers": [{"id": "QA-1", "type": "QA"}, {"id": " FR-2 "}, {"id": 3}, "x"]}\n'
        "```\n"
    )
    root = make_repo(
        {
            "docs/architecture/drivers.md": f"# Drivers\n\n{block}",
            "docs/architecture/broken.md": "```pragmatic-arch drivers\n{oops\n```\n",
            "docs/architecture/other.md": '```pragmatic-arch drivers\n{"drivers": {}}\n```\n',
        }
    )
    assert known_drivers(root, "docs/architecture") == frozenset({"QA-1", "FR-2"})
    assert known_drivers(root, "nowhere") is None


def test_known_drivers_without_a_valid_register(make_repo: MakeRepo) -> None:
    root = make_repo({"docs/architecture/x.md": '```pragmatic-arch drivers\n{"a": 1}\n```\n'})
    assert known_drivers(root, "docs/architecture") is None
