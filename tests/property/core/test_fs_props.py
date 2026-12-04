"""Property tests for pragmatic_arch.core.fs (totality and glob invariants)."""

from __future__ import annotations

import string

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.core.fs import LANGUAGES, detect_language, match_glob, path_matches_any

_segment = st.text(alphabet=string.ascii_letters + string.digits + "._-", min_size=1, max_size=12)
_paths = st.lists(_segment, min_size=1, max_size=5).map("/".join)


@given(path=st.text(max_size=120))
def test_detect_language_is_total(path: str) -> None:
    assert detect_language(path) in LANGUAGES


@given(path=st.text(max_size=120))
def test_detect_language_ignores_directories(path: str) -> None:
    assert detect_language("some/dir/" + path.replace("/", "_").replace("\\", "_")) == (
        detect_language(path.replace("/", "_").replace("\\", "_"))
    )


@given(path=_paths)
def test_double_star_matches_everything_and_exact_path_matches_itself(path: str) -> None:
    assert match_glob(path, "**")
    assert match_glob(path, path.replace("[", "?").replace("]", "?"))


@given(
    path=_paths,
    pattern=st.text(alphabet=string.ascii_letters + "[]!-*?/\\^.()+{}$|", max_size=20)
    | st.text(max_size=20),
)
def test_match_glob_never_crashes(path: str, pattern: str) -> None:
    assert match_glob(path, pattern) in (True, False)


@given(path=_paths)
def test_ignoring_a_parent_ignores_descendants(path: str) -> None:
    top = path.split("/", 1)[0]
    assert path_matches_any(path, [top + "/**"]) or path == top
    assert path_matches_any(path, [top])
