"""Unit tests for pragmatic_arch.core.globs."""

from __future__ import annotations

import time

import pytest

from pragmatic_arch.core.fs import path_matches_any
from pragmatic_arch.core.globs import (
    compile_glob,
    is_literal,
    literal_prefix,
    match_any,
    match_glob,
    match_path_or_parent,
)


@pytest.mark.parametrize(
    ("path", "pattern", "expected"),
    [
        ("a/b/c.py", "*.py", True),
        ("c.py", "*.py", True),
        ("a/b/Dockerfile", "Dockerfile", True),
        ("a/b/c.py", "a/*.py", False),
        ("a/c.py", "a/*.py", True),
        ("a/b/c.py", "a/**", True),
        ("a/b/c.py", "a/**/c.py", True),
        ("a/c.py", "a/**/c.py", True),
        ("c.py", "**/c.py", True),
        ("x/a/c.py", "a/**", False),
        ("legacy/x.py", "legacy/", True),
        ("legacy/x.py", "./legacy/**", True),
        ("legacy/x.py", "/legacy/**", True),
        ("a/b.py", "a/?.py", True),
        ("a/bc.py", "a/?.py", False),
        ("a/b.py", "a/[ab].py", True),
        ("a/c.py", "a/[!ab].py", True),
        ("a/b.py", "a/[!ab].py", False),
        ("a/[.py", "a/[.py", True),
        ("a/-.py", "a/[z-a].py", True),
        ("a/b.py", "a/[a-c].py", True),
        ("a/].py", "a/[]].py", True),
        ("a/[!].py", "a/[!].py", True),
        ("a/x/y", "a/[!b]/y", True),
        ("a/[[:alpha:]]", "a/[[:alpha:]]", False),
        ("a\\b.py", "a/*.py", True),
        ("a/b.py", "a\\*.py", True),
        ("src/modules/billing/api.py", "src/modules/billing/**", True),
        ("a/b/c.py", "**/**/**/c.py", True),
        ("a/b/c.py", "a/**/**", True),
        ("c.py", "**/**/c.py", True),
    ],
)
def test_match_glob(path: str, pattern: str, expected: bool) -> None:
    assert match_glob(path, pattern) is expected


def test_repeated_double_star_patterns_do_not_backtrack() -> None:
    path = "/".join(["segment"] * 60) + "/file.txt"
    started = time.perf_counter()
    assert not match_glob(path, "**/**/**/**/**/**/x.py")
    assert time.perf_counter() - started < 0.5


def test_path_matches_any_checks_ancestors() -> None:
    assert match_path_or_parent("legacy/a/b.py", ["legacy/*"])
    assert match_path_or_parent("legacy/a/b.py", ["legacy"])
    assert not match_path_or_parent("src/legacy.py", ["legacy"])
    assert not match_path_or_parent("src/a.py", [])


def test_fs_reexports_the_ancestor_matcher() -> None:
    assert path_matches_any is match_path_or_parent


def test_anchored_patterns_do_not_match_base_names_anywhere() -> None:
    assert match_glob("pkg/api.py", "api.py")
    assert not match_glob("pkg/api.py", "api.py", anchored=True)
    assert match_glob("api.py", "api.py", anchored=True)
    assert compile_glob("x", anchored=True).pattern == "^x$"


def test_match_any_is_case_sensitive() -> None:
    assert match_any("SRC/A.PY", ["SRC/*.PY"])
    assert not match_any("src/a.py", ["SRC/*.PY"])
    assert not match_any("src/a.py", [])


@pytest.mark.parametrize(
    ("pattern", "prefix", "literal"),
    [
        ("src/modules/billing/**", "src/modules/billing", False),
        ("src/*/api", "src", False),
        ("**/x.py", "", False),
        ("./lib/core/", "lib/core", True),
        ("a[bc]/d", "", False),
    ],
)
def test_literal_prefix_and_is_literal(pattern: str, prefix: str, literal: bool) -> None:
    assert literal_prefix(pattern) == prefix
    assert is_literal(pattern) is literal
