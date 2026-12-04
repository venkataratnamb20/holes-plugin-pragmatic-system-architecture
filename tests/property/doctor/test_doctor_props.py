"""Property tests: doctor's parsers never crash on arbitrary text."""

from __future__ import annotations

import argparse

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch import doctor

_LINES = st.lists(
    st.one_of(
        st.text(max_size=40),
        st.sampled_from(
            ["---", "name: x", "  - item", "key: |", "  body", 'd: "open', "k: [a, b", "-", ""]
        ),
    ),
    max_size=12,
)


@given(lines=_LINES)
def test_parse_frontmatter_is_total(lines: list[str]) -> None:
    data, error, count = doctor.parse_frontmatter("\n".join(["---", *lines, "---", "body"]))
    assert (data is None) != (error is None)
    assert count >= 2


@given(text=st.text(max_size=200), args=st.lists(st.text(max_size=12), max_size=8))
def test_invocation_parsing_is_total(text: str, args: list[str]) -> None:
    line = f'sh "${{CLAUDE_PLUGIN_ROOT}}/scripts/pa" {text}'
    found = doctor.extract_invocations(line, "x.md")
    assert len(found) >= 1
    root = argparse.ArgumentParser()
    sub = root.add_subparsers()
    leaf = sub.add_parser("leaf")
    leaf.add_argument("--opt")
    leaf.add_argument("items", nargs="*", choices=None)
    leaf.set_defaults(func=print)
    for invocation in found:
        result = doctor.check_invocation(root, invocation.args)
        assert result is None or isinstance(result, str)
    direct = doctor.check_invocation(root, args)
    assert direct is None or isinstance(direct, str)
