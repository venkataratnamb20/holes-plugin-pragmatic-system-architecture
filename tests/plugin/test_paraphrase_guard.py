"""Paraphrase guard: no plugin markdown shares a 12-word run with the book (SPEC §6, R4 §4).

Only hashes of the book's word 12-grams are stored (``book_shingles.txt.gz``, built by
``pa_shingles.py``); the failure message shows the plugin-side text to rewrite.
"""

from __future__ import annotations

import pa_shingles
from pa_plugin_helpers import PLUGIN, plugin_markdown


def test_store_is_present_and_plausible() -> None:
    book = pa_shingles.load()
    assert len(book) > 50_000


def test_hashing_is_stable() -> None:
    assert pa_shingles.words("The Pragmatic, way!") == ["the", "pragmatic", "way"]
    text = " ".join(f"w{i}" for i in range(13))
    assert len(list(pa_shingles.shingles(text))) == 2
    assert pa_shingles.digest("a b c") == pa_shingles.digest("a b c")
    assert len(pa_shingles.digest("a b c")) == pa_shingles.DIGEST_BYTES * 2


def test_no_plugin_markdown_shares_a_12_gram_with_the_book() -> None:
    book = pa_shingles.load()
    hits = {}
    for path in plugin_markdown():
        found = pa_shingles.overlaps(path.read_text(encoding="utf-8"), book)
        if found:
            hits[path.relative_to(PLUGIN).as_posix()] = found[:3]
    assert not hits, "rewrite in your own words:\n" + "\n".join(
        f"{p}: {'; '.join(v)}" for p, v in hits.items()
    )
