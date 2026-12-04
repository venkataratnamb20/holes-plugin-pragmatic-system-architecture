"""Property tests for pragmatic_arch.core.gitio (parser robustness and round-trips)."""

from __future__ import annotations

import string

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.core.gitio import (
    FIELD_SEP,
    RECORD_SEP,
    Commit,
    FileChange,
    Ref,
    format_log,
    format_refs,
    parse_log,
    parse_numstat_path,
    parse_refs,
)

_bad = {
    RECORD_SEP,
    FIELD_SEP,
    "\x00",  # git output is C strings: NUL never occurs inside a field (-z uses it)
    "\n",
    "\r",
    "\x0b",
    "\x0c",
    "\x1c",
    "\x1d",
    "\x85",
    "\u2028",
    "\u2029",
}
_field = st.text(max_size=30).filter(lambda s: not (set(s) & _bad))
_sha = st.text(alphabet="0123456789abcdef", min_size=40, max_size=40)
_segment = st.text(
    alphabet=string.ascii_letters + string.digits + "._- é", min_size=1, max_size=10
).filter(lambda s: s.strip() == s and "=>" not in s)
_path = st.lists(_segment, min_size=1, max_size=4).map("/".join)
_count = st.none() | st.integers(0, 10_000)


@st.composite
def _changes(draw: st.DrawFn) -> FileChange:
    binary = draw(st.booleans())
    added = None if binary else draw(st.integers(0, 10_000))
    deleted = None if binary else draw(st.integers(0, 10_000))
    return FileChange(draw(_path), added, deleted, draw(st.none() | _path))


_commits = st.builds(
    Commit,
    sha=_sha,
    author=_field,
    email=_field,
    timestamp=st.integers(0, 4_000_000_000),
    subject=_field,
    parents=st.lists(_sha, max_size=3).map(tuple),
    files=st.lists(_changes(), max_size=5).map(tuple),
)


@given(commits=st.lists(_commits, max_size=6))
def test_log_round_trips(commits: list[Commit]) -> None:
    assert parse_log(format_log(commits)) == tuple(commits)


@given(text=st.text(max_size=500))
def test_parse_log_never_crashes(text: str) -> None:
    for commit in parse_log(text):
        assert isinstance(commit.timestamp, int)


@given(text=st.text(max_size=200))
def test_parse_numstat_path_never_crashes(text: str) -> None:
    new, old = parse_numstat_path(text)
    assert isinstance(new, str)
    assert old is None or isinstance(old, str)


_ref_name = st.text(alphabet=string.ascii_letters + string.digits + "/._-", min_size=1, max_size=20)


@given(
    refs=st.lists(
        st.builds(Ref, name=_ref_name, sha=_sha, timestamp=st.integers(0, 4_000_000_000)),
        max_size=6,
    )
)
def test_refs_round_trip(refs: list[Ref]) -> None:
    assert parse_refs(format_refs(refs)) == tuple(refs)


@given(text=st.text(max_size=300))
def test_parse_refs_never_crashes(text: str) -> None:
    assert isinstance(parse_refs(text), tuple)
