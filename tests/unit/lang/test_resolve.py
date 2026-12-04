"""Unit tests for the shared resolution helpers."""

from __future__ import annotations

import pytest

from pragmatic_arch.lang.imports.resolve import (
    RepoIndex,
    ancestor_dirs,
    group_index,
    is_comment_prefix,
    join_inside,
    line_finder,
    nearest,
    parent_dir,
    under,
)


@pytest.mark.parametrize(
    ("base", "rel", "expected"),
    [
        ("src/app", "../lib/x", "src/lib/x"),
        ("", "./a/../b", "b"),
        ("src", "..", ""),
        ("src", "../..", None),
        ("", "../x", None),
        ("src", "/etc/passwd", None),
        ("src", "C:/x", None),
        ("src", "", None),
        ("a", "b\\c", "a/b/c"),
        ("", ".", ""),
    ],
)
def test_join_inside_never_escapes(base: str, rel: str, expected: str | None) -> None:
    assert join_inside(base, rel) == expected


def test_path_helpers() -> None:
    assert parent_dir("a/b.py") == "a"
    assert parent_dir("b.py") == ""
    assert ancestor_dirs("a/b/c.py") == ("a/b", "a", "")
    assert ancestor_dirs("c.py") == ("",)
    assert under("a/b", "")
    assert under("a/b", "a")
    assert under("a", "a")
    assert not under("ab/c", "a")


def test_line_finder_and_comment_prefix() -> None:
    text = "a\n  // x\n# y\nz"
    find = line_finder(text)
    assert [find(0), find(1), find(2), find(len(text) - 1)] == [1, 1, 2, 4]
    assert is_comment_prefix(text, text.index("x"))
    assert is_comment_prefix(text, text.index("y"))
    assert not is_comment_prefix(text, text.index("z"))


def test_repo_index_dirs_and_first() -> None:
    index = RepoIndex(frozenset({"a/b/c.py", "d.py"}))
    assert index.dirs == frozenset({"", "a", "a/b"})
    assert index.first([None, "x.py", "d.py"]) == "d.py"
    assert index.first(["nope"]) is None


def test_nearest_prefers_shared_directories() -> None:
    assert nearest("b/x/A.cs", ["a/x/B.cs", "b/x/B.cs"]) == "b/x/B.cs"
    assert nearest("b/x/A.cs", ["a/B.cs", "c/B.cs"]) == "a/B.cs"
    assert nearest("A.cs", ["a/B.cs"]) == "a/B.cs"
    assert nearest("a/A.cs", []) is None


def test_group_index_sorts_files() -> None:
    index = group_index([("b.cs", "N"), ("a.cs", "N"), ("c.cs", "M")])
    assert dict(index) == {"M": ("c.cs",), "N": ("a.cs", "b.cs")}
