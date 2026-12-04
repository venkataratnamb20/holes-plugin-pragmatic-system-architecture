"""The ReDoS-safe marker patterns behave exactly like the originals they replaced.

``(?<!\\s)`` only skips start positions inside a whitespace run, and a match found from
such a position is always also found from the run's first character (the leading ``\\s*``
absorbs the extra space), so leftmost matches and substitutions are unchanged.
"""

from __future__ import annotations

import re

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.domain.board_lint import _PIVOTAL
from pragmatic_arch.domain.coverage import _MARKER
from pragmatic_arch.domain.story_lint import _KIND_SUFFIX

OLD_MARKER = re.compile(
    r"\s*(?:[(\[]\s*(critical|normal)\s*[)\]]|[-:—]\s*(critical|normal))\s*$", re.IGNORECASE
)
OLD_PIVOTAL = re.compile(
    r"\s*[\[(]\s*(?:p|pivotal)\s*[\])]\s*$|^\s*[\[(]\s*(?:p|pivotal)\s*[\])]\s*", re.IGNORECASE
)
OLD_KIND_SUFFIX = re.compile(r"\s*\((?:person|group|system|role)\)\s*$", re.IGNORECASE)

PIECES = st.sampled_from(
    [
        " ",
        "  ",
        "\t",
        "\n",
        "(",
        ")",
        "[",
        "]",
        "-",
        ":",
        "—",
        "x",
        "Pay",
        "critical",
        "Normal",
        "p",
        "P",
        "pivotal",
        "person",
        "role",
        "(person)",
        "[critical]",
        "(p)",
    ]
)
TEXT = st.lists(PIECES, max_size=12).map("".join)


def _shape(match: re.Match[str] | None) -> tuple[int, int, tuple[str | None, ...]] | None:
    return None if match is None else (match.start(), match.end(), match.groups())


@given(TEXT)
def test_marker_search_is_unchanged(text: str) -> None:
    assert _shape(_MARKER.search(text)) == _shape(OLD_MARKER.search(text))


@given(TEXT)
def test_pivotal_search_and_sub_are_unchanged(text: str) -> None:
    assert _shape(_PIVOTAL.search(text)) == _shape(OLD_PIVOTAL.search(text))
    assert _PIVOTAL.sub("", text) == OLD_PIVOTAL.sub("", text)


@given(TEXT)
def test_kind_suffix_sub_is_unchanged(text: str) -> None:
    assert _KIND_SUFFIX.sub("", text) == OLD_KIND_SUFFIX.sub("", text)
