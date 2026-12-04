"""Property tests: extractors never crash and resolution never leaves the repository."""

from __future__ import annotations

import posixpath

from hypothesis import given, settings
from hypothesis import strategies as st

from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.lang.imports import STRATEGIES, extract_all, guess_file
from pragmatic_arch.lang.imports.resolve import ParsedFile, join_inside
from pragmatic_arch.lang.imports.typescript import parse_jsonc

SEGMENT = st.sampled_from(["a", "b", "src", "..", ".", "modules", "pkg", "x.y", "_z"])
REL_PATH = st.lists(SEGMENT, min_size=0, max_size=6).map("/".join)
IMPORTISH = st.sampled_from(
    [
        "import ",
        "from ",
        " import ",
        "require(",
        "export * from ",
        "using ",
        "namespace ",
        "package ",
        "<ProjectReference Include=",
        '"',
        "'",
        "..",
        "../",
        "./",
        "\\",
        "/",
        ".",
        "\n",
        "(",
        ")",
        ";",
        "*",
        "_",
        "TYPE_CHECKING",
        "if ",
        ":",
        "a",
        "b.c",
        "<!DOCTYPE",
        "\x00",
    ]
)
SOURCE_TEXT = st.one_of(st.text(max_size=300), st.lists(IMPORTISH, max_size=60).map("".join))
FILE_NAMES = st.sampled_from(
    ["a.py", "b/c.py", "src/d.ts", "e.tsx", "F.java", "G.kt", "H.cs", "I.csproj", "j.js"]
)


def _escapes(path: str) -> bool:
    return path.startswith("/") or ".." in path.split("/")


@given(base=REL_PATH, rel=st.one_of(REL_PATH, st.text(max_size=40)))
def test_join_inside_never_escapes(base: str, rel: str) -> None:
    base = posixpath.normpath(base).lstrip("./") if base else ""
    if _escapes(base):
        return
    joined = join_inside(base, rel)
    assert joined is None or not _escapes(joined)


@given(name=FILE_NAMES, text=SOURCE_TEXT)
@settings(max_examples=150)
def test_every_parser_survives_arbitrary_text(name: str, text: str) -> None:
    for strategy in STRATEGIES:
        parsed = strategy.parse(name, text)
        assert isinstance(parsed, ParsedFile)
        assert all(1 <= raw.line <= text.count("\n") + 1 for raw in parsed.imports)


@given(files=st.dictionaries(FILE_NAMES, SOURCE_TEXT, max_size=6))
@settings(max_examples=80)
def test_resolution_stays_inside_the_snapshot(files: dict[str, str]) -> None:
    snap = snapshot_from_texts(files)
    for source, edges in extract_all(snap).items():
        assert source in snap.paths
        for edge in edges:
            assert edge.resolved is None or edge.resolved in snap.paths


@given(
    name=FILE_NAMES,
    text=SOURCE_TEXT,
    roots=st.lists(REL_PATH.filter(lambda p: not _escapes(p)), max_size=4),
)
@settings(max_examples=120)
def test_hook_guesses_never_escape_the_root(name: str, text: str, roots: list[str]) -> None:
    for guessed in guess_file(name, text, tuple(roots)):
        assert not any(_escapes(candidate) for candidate in guessed.candidates)


@given(text=SOURCE_TEXT)
def test_jsonc_parser_never_raises(text: str) -> None:
    parse_jsonc(text)
