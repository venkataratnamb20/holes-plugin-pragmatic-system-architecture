"""Hashed word 12-gram shingles for the paraphrase guard (no book text is stored).

The guard compares every markdown file shipped in the plugin against the book: any shared
run of 12 consecutive normalised words fails the test. Only keyed, truncated BLAKE2b hashes
of the book's shingles are committed (``book_shingles.txt.gz``), so the repository never
contains the book's prose.

Rebuild after the book text changes::

    .venv/bin/python tests/plugin/pa_shingles.py /path/to/book/full.txt
"""

from __future__ import annotations

import gzip
import hashlib
import re
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

N = 12
DIGEST_BYTES = 5  # 40-bit hashes: ~92k book shingles x ~100k plugin shingles -> ~0.01 false hits
KEY = b"pragmatic-arch/paraphrase-guard/v1"
STORE = Path(__file__).with_name("book_shingles.txt.gz")
_WORD = re.compile(r"[a-z0-9]+")


def words(text: str) -> list[str]:
    """Normalise text to lowercase alphanumeric words.

    Args:
        text: Any text.

    Returns:
        Words in order.
    """
    return _WORD.findall(text.lower())


def shingles(text: str, n: int = N) -> Iterator[tuple[int, str]]:
    """Yield ``(word index, n-gram)`` pairs.

    Args:
        text: Any text.
        n: Shingle length in words.

    Yields:
        Word offset and the space-joined n-gram.
    """
    w = words(text)
    for i in range(len(w) - n + 1):
        yield i, " ".join(w[i : i + n])


def digest(shingle: str) -> str:
    """Hash one shingle (keyed, truncated).

    Args:
        shingle: Space-joined n-gram.

    Returns:
        Hex digest.
    """
    return hashlib.blake2b(shingle.encode(), digest_size=DIGEST_BYTES, key=KEY).hexdigest()


def build(book: Path, store: Path = STORE) -> int:
    """Write the sorted hash store for a book.

    Args:
        book: Plain-text book.
        store: Output ``.txt.gz``.

    Returns:
        Number of distinct hashes written.
    """
    hashes = sorted({digest(s) for _, s in shingles(book.read_text(encoding="utf-8"))})
    header = f"# paraphrase guard: blake2b-{DIGEST_BYTES * 8} of word {N}-grams, keyed\n"
    with gzip.open(store, "wt", encoding="ascii", compresslevel=9, newline="\n") as out:
        out.write(header)
        out.write("\n".join(hashes) + "\n")
    return len(hashes)


def load(store: Path = STORE) -> frozenset[str]:
    """Load the hash store.

    Args:
        store: ``.txt.gz`` written by :func:`build`.

    Returns:
        The set of hashes.
    """
    with gzip.open(store, "rt", encoding="ascii") as fh:
        return frozenset(line.strip() for line in fh if line.strip() and not line.startswith("#"))


def overlaps(text: str, book: frozenset[str]) -> Iterable[str]:
    """Return the n-grams of ``text`` whose hash is in the book store.

    Args:
        text: Plugin markdown.
        book: Hash store.

    Returns:
        Matching n-grams (plugin-side text).
    """
    return [s for _, s in shingles(text) if digest(s) in book]


if __name__ == "__main__":
    count = build(Path(sys.argv[1]))
    print(f"wrote {count} hashes to {STORE}")
