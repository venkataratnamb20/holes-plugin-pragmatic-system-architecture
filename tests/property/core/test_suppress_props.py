"""Property tests for pragmatic_arch.core.suppress (fingerprints survive line shifts)."""

from __future__ import annotations

import string

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.core.model import Finding, Location, Severity
from pragmatic_arch.core.suppress import inline_suppressed
from pragmatic_arch.core.textutil import evidence_at

_line = st.text(
    alphabet=string.printable.replace("\n", "")
    .replace("\r", "")
    .replace("\x0b", "")
    .replace("\x0c", ""),
    max_size=60,
)


def _finding_at(text: str, line: int) -> Finding:
    return Finding(
        rule_id="SEC-TEST",
        category="xss",
        severity=Severity.MEDIUM,
        message=f"Problem at line {line}.",
        remedy="Fix it.",
        step=8,
        location=Location("src/x.py", line),
        evidence=evidence_at(text, line),
    )


@given(
    before=st.lists(_line, max_size=10),
    target=_line,
    after=st.lists(_line, max_size=10),
    inserted=st.lists(_line, min_size=1, max_size=10),
)
def test_fingerprint_stable_when_lines_are_inserted_above(
    before: list[str], target: str, after: list[str], inserted: list[str]
) -> None:
    original = "\n".join([*before, target, *after])
    shifted = "\n".join([*inserted, *before, target, *after])
    line = len(before) + 1
    first = _finding_at(original, line)
    second = _finding_at(shifted, line + len(inserted))
    assert first.fingerprint() == second.fingerprint()


@given(
    before=st.lists(_line.filter(lambda s: "pa-ignore" not in s), max_size=10),
    inserted=st.lists(_line.filter(lambda s: "pa-ignore" not in s), max_size=10),
    rule=st.from_regex(r"[A-Z]{2,4}-[A-Z0-9]{1,6}", fullmatch=True),
)
def test_inline_suppression_moves_with_the_code(
    before: list[str], inserted: list[str], rule: str
) -> None:
    body = [*before, f"call()  # pa-ignore[{rule}]: reviewed"]
    line = len(body)
    assert inline_suppressed("\n".join(body), line, rule)
    assert inline_suppressed("\n".join([*inserted, *body]), line + len(inserted), rule)


@given(before=st.lists(_line, max_size=10), target=_line, after=st.lists(_line, max_size=10))
def test_fingerprint_stable_under_crlf_line_endings(
    before: list[str], target: str, after: list[str]
) -> None:
    lines = [*before, target, *after]
    line = len(before) + 1
    lf = _finding_at("\n".join(lines), line)
    crlf = _finding_at("\r\n".join(lines), line)
    assert lf.fingerprint() == crlf.fingerprint()
