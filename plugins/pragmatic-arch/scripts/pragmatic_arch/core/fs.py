"""Fast, immutable repository snapshot with lazy, bounded, cached reads.

:func:`snapshot` walks the tree once with :func:`os.scandir` (iterative, sorted, so the
result is deterministic), prunes ignored directories before descending, skips symlinks,
files larger than :data:`MAX_FILE_BYTES` and binaries, and records only metadata. File
contents are read on demand through :meth:`RepoSnapshot.read`, which caches decoded text
under a character budget (least-recently-used eviction) so 50k-file repositories stay
cheap in time and memory.

Binary detection is two-tiered for speed: files with a recognised source language are
trusted to be text (``read`` still returns ``""`` for NUL-containing content), files with
well-known binary extensions are skipped without opening them, and every other file is
sniffed for a NUL byte in its first 8 KiB (UTF-16 files with a BOM count as text).

Glob semantics (:func:`match_glob`) follow ``.gitignore`` intuition: ``*`` and ``?`` stay
within one path segment, ``**`` spans segments, a pattern without ``/`` matches the base
name anywhere, and a pattern with ``/`` is anchored at the repository root.

Examples:
    >>> detect_language("services/api/Dockerfile.prod")
    'dockerfile'
    >>> match_glob("src/modules/billing/api.py", "src/modules/*/api.py")
    True
"""

from __future__ import annotations

import codecs
import os
import re
from collections import Counter, OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path, PurePosixPath

DEFAULT_IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        "dist",
        "build",
        "out",
        "target",
        "bin",
        "obj",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        "coverage",
        "vendor",
        ".gradle",
        ".idea",
        ".next",
        # Additions beyond the SPEC list: other VCS metadata, tool caches, and the
        # plugin's own cache/baseline directory (its JSON must never be re-analyzed).
        ".hg",
        ".svn",
        ".ruff_cache",
        ".hypothesis",
        ".terraform",
        ".pragmatic-arch",
    }
)
"""Directory names never descended into, at any depth."""

LANGUAGES: frozenset[str] = frozenset(
    {
        "python",
        "typescript",
        "javascript",
        "java",
        "kotlin",
        "csharp",
        "go",
        "ruby",
        "php",
        "sql",
        "yaml",
        "json",
        "toml",
        "xml",
        "hcl",
        "dockerfile",
        "markdown",
        "shell",
        "other",
    }
)
"""Every value :func:`detect_language` can return."""

MAX_FILE_BYTES = 1_048_576
"""Files larger than this (1 MiB) are excluded from snapshots and never read."""

CACHE_BUDGET_CHARS = 64_000_000
"""Upper bound on decoded characters kept in one snapshot's read cache."""

_SNIFF_BYTES = 8192

_EXTENSIONS: dict[str, str] = {
    ".py": "python", ".pyi": "python", ".pyw": "python",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".java": "java",
    ".kt": "kotlin", ".kts": "kotlin",
    ".cs": "csharp",
    ".go": "go",
    ".rb": "ruby", ".rake": "ruby", ".gemspec": "ruby",
    ".php": "php",
    ".sql": "sql",
    ".yml": "yaml", ".yaml": "yaml",
    ".json": "json",
    ".toml": "toml",
    ".xml": "xml", ".csproj": "xml", ".fsproj": "xml", ".vbproj": "xml", ".props": "xml",
    ".targets": "xml", ".nuspec": "xml",
    ".tf": "hcl", ".tfvars": "hcl", ".hcl": "hcl",
    ".dockerfile": "dockerfile",
    ".md": "markdown", ".markdown": "markdown", ".mdx": "markdown",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell", ".ksh": "shell",
}  # fmt: skip
_FILENAMES: dict[str, str] = {
    "dockerfile": "dockerfile",
    "containerfile": "dockerfile",
    "gemfile": "ruby",
    "rakefile": "ruby",
    "vagrantfile": "ruby",
}
_DOCKERFILE_PREFIX = re.compile(r"^dockerfile[._-]")
_BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".ico",
        ".webp",
        ".tiff",
        ".psd",
        ".pdf",
        ".zip",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".tar",
        ".jar",
        ".war",
        ".ear",
        ".class",
        ".dll",
        ".exe",
        ".so",
        ".dylib",
        ".o",
        ".a",
        ".lib",
        ".pyc",
        ".pyo",
        ".whl",
        ".egg",
        ".bin",
        ".dat",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".mp3",
        ".mp4",
        ".mov",
        ".avi",
        ".wav",
        ".ogg",
        ".flac",
        ".mkv",
        ".webm",
        ".pdb",
        ".nupkg",
        ".snk",
        ".pfx",
        ".p12",
        ".keystore",
        ".jks",
        ".parquet",
        ".avro",
        ".pkl",
        ".npy",
        ".onnx",
    }
)


def detect_language(path: str) -> str:
    """Classify a file by name and extension (total: always returns a known language).

    Args:
        path: File path in POSIX or Windows form.

    Returns:
        One of :data:`LANGUAGES`; ``"other"`` when nothing matches.

    Examples:
        >>> detect_language("web/App.tsx")
        'typescript'
    """
    name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    suffix = name[name.rfind(".") :] if "." in name else ""
    by_extension = _EXTENSIONS.get(suffix)
    if name in _FILENAMES:
        return _FILENAMES[name]
    if by_extension is None and _DOCKERFILE_PREFIX.match(name):
        return "dockerfile"
    return by_extension or "other"


def _normalise(path: str) -> str:
    r"""Normalise a user-supplied relative path or pattern to POSIX form.

    Args:
        path: Path such as ``./src\a.py`` or ``/legacy/**``.

    Returns:
        ``src/a.py`` style text without a leading ``./`` or ``/``.
    """
    text = path.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def _char_class(body: str) -> str | None:
    """Translate the body of a ``[...]`` glob class into a safe regex class.

    Every character is escaped; ``a-z`` stays a range only when it is ascending, and
    negated classes never match ``/`` so they stay inside one path segment.

    Args:
        body: Text between the brackets (``!`` prefix means negation).

    Returns:
        Regex character class, or ``None`` when the class is empty (then ``[`` is literal).
    """
    negate = body.startswith("!")
    chars = body[1:] if negate else body
    if not chars:
        return None
    parts, i = [], 0
    while i < len(chars):
        if i + 2 < len(chars) and chars[i + 1] == "-" and chars[i] <= chars[i + 2]:
            parts.append(f"{re.escape(chars[i])}-{re.escape(chars[i + 2])}")
            i += 3
        else:
            parts.append(re.escape(chars[i]))
            i += 1
    return ("[^/" if negate else "[") + "".join(parts) + "]"


def _translate(pattern: str) -> str:
    """Translate one glob into a regular-expression body.

    Args:
        pattern: Normalised glob.

    Returns:
        Regex source (without anchors).
    """
    out, i = [], 0
    while i < len(pattern):
        char = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif char == "*":
            out.append("[^/]*")
            i += 1
        elif char == "?":
            out.append("[^/]")
            i += 1
        elif char == "[" and "]" in pattern[i + 2 :]:
            end = pattern.index("]", i + 2)
            klass = _char_class(pattern[i + 1 : end])
            out.append(klass or re.escape(char))
            i = end + 1 if klass else i + 1
        else:
            out.append(re.escape(char))
            i += 1
    return "".join(out)


@lru_cache(maxsize=2048)
def _compile_glob(pattern: str) -> re.Pattern[str]:
    """Compile a glob with base-name or root-anchored semantics.

    Args:
        pattern: Glob as written by the user.

    Returns:
        Compiled, fully anchored regular expression.
    """
    text = _normalise(pattern)
    if text.endswith("/"):
        text += "**"
    # Repeated ``**`` segments add nothing but nested backtracking: collapse them.
    text = re.sub(r"(?:\*\*/)+\*\*(?=/|$)", "**", re.sub(r"(?:\*\*/){2,}", "**/", text))
    prefix = "^" if "/" in text else "^(?:.*/)?"
    return re.compile(prefix + _translate(text) + "$")


def match_glob(path: str, pattern: str) -> bool:
    """Match a repository-relative path against one glob.

    Args:
        path: POSIX (or Windows) relative path.
        pattern: Glob (see module docstring for semantics).

    Returns:
        ``True`` on a match.
    """
    return bool(_compile_glob(pattern).match(_normalise(path)))


def path_matches_any(path: str, patterns: Iterable[str]) -> bool:
    """Tell whether a path or any of its ancestor directories matches any glob.

    This gives ``ignore_paths`` the intuitive ``.gitignore`` meaning: ignoring a
    directory ignores everything below it.

    Args:
        path: Repository-relative path.
        patterns: Globs.

    Returns:
        ``True`` when the path or an ancestor matches.
    """
    globs = tuple(patterns)
    if not globs:
        return False
    parts = _normalise(path).split("/")
    prefixes = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    return any(match_glob(prefix, glob) for prefix in prefixes for glob in globs)


@dataclass(frozen=True)
class SourceFile:
    """Metadata of one file in a snapshot.

    Attributes:
        path: POSIX path relative to the repository root.
        language: Result of :func:`detect_language`.
        size: Size in bytes.
    """

    path: str
    language: str
    size: int


def _decode(data: bytes) -> str:
    """Decode file bytes, treating NUL-containing content as binary.

    Args:
        data: Raw bytes (at most :data:`MAX_FILE_BYTES`).

    Returns:
        Decoded text, or ``""`` for binary content.
    """
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", "replace")
    if b"\x00" in data[:_SNIFF_BYTES]:
        return ""
    return data.decode("utf-8", "replace").removeprefix("﻿")


def _read_text(root: Path, rel: str) -> str:
    """Read and decode one file below ``root`` without ever raising.

    Args:
        root: Repository root.
        rel: Normalised relative path.

    Returns:
        The text, or ``""`` when the path escapes the root, is unreadable, too large
        or binary.
    """
    if not rel or ".." in PurePosixPath(rel).parts:
        return ""
    try:
        with (root / rel).open("rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        return ""
    return "" if len(data) > MAX_FILE_BYTES else _decode(data)


class _TextCache:
    """Least-recently-used text cache bounded by :data:`CACHE_BUDGET_CHARS` characters.

    A tiny mutable helper owned by one snapshot; it keeps a running size so inserts
    stay O(1) amortised even for tens of thousands of files.
    """

    def __init__(self) -> None:
        """Create an empty cache."""
        self._entries: OrderedDict[str, str] = OrderedDict()
        self._chars = 0

    def get(self, key: str) -> str | None:
        """Return a cached text and mark it recently used.

        Args:
            key: Normalised path.

        Returns:
            The text, or ``None`` when not cached.
        """
        text = self._entries.get(key)
        if text is not None:
            self._entries.move_to_end(key)
        return text

    def put(self, key: str, text: str) -> None:
        """Insert a text, evicting the least recently used entries over budget.

        Args:
            key: Normalised path (not yet cached).
            text: Decoded content.
        """
        self._entries[key] = text
        self._chars += len(text)
        while self._chars > CACHE_BUDGET_CHARS and len(self._entries) > 1:
            _, evicted = self._entries.popitem(last=False)
            self._chars -= len(evicted)


@dataclass(frozen=True)
class RepoSnapshot:
    """Immutable listing of a repository plus a lazy text cache.

    Attributes:
        root: Repository root directory.
        files: Files sorted by path.
        truncated: ``True`` when the walk stopped at ``max_files``.
        errors: Directories that could not be listed.
    """

    root: Path
    files: tuple[SourceFile, ...]
    truncated: bool = False
    errors: tuple[str, ...] = ()

    @cached_property
    def _index(self) -> dict[str, SourceFile]:
        """Path to file metadata."""
        return {f.path: f for f in self.files}

    @cached_property
    def _cache(self) -> _TextCache:
        """LRU cache of decoded file contents."""
        return _TextCache()

    @cached_property
    def paths(self) -> frozenset[str]:
        """Return every file path in the snapshot.

        Returns:
            Frozen set of POSIX relative paths.
        """
        return frozenset(self._index)

    @cached_property
    def language_counts(self) -> dict[str, int]:
        """Return the number of files per language.

        Returns:
            Language to file count, sorted by language.
        """
        return dict(sorted(Counter(f.language for f in self.files).items()))

    def has(self, path: str) -> bool:
        """Tell whether a file is part of the snapshot.

        Args:
            path: Relative path.

        Returns:
            ``True`` when listed.
        """
        return _normalise(path) in self._index

    def file(self, path: str) -> SourceFile | None:
        """Look up file metadata.

        Args:
            path: Relative path.

        Returns:
            The metadata, or ``None`` when not listed.
        """
        return self._index.get(_normalise(path))

    def by_language(self, *langs: str) -> tuple[SourceFile, ...]:
        """Select files written in any of the given languages.

        Args:
            *langs: Language names from :data:`LANGUAGES`.

        Returns:
            Matching files in path order.
        """
        wanted = frozenset(langs)
        return tuple(f for f in self.files if f.language in wanted)

    def glob(self, pattern: str) -> tuple[SourceFile, ...]:
        """Select files whose path matches a glob (see :func:`match_glob`).

        Args:
            pattern: Glob such as ``**/*.py`` or ``Dockerfile``.

        Returns:
            Matching files in path order.
        """
        regex = _compile_glob(pattern)
        return tuple(f for f in self.files if regex.match(f.path))

    def read(self, path: str) -> str:
        """Return a file's text, reading it at most once while it stays cached.

        Decoding uses UTF-8 with replacement (UTF-16 when a BOM is present); a UTF-8
        BOM is dropped. Paths outside the root, unreadable, binary or oversized files
        yield ``""``. Unlisted paths below the root may also be read.

        Args:
            path: Relative path.

        Returns:
            The decoded text or ``""``.
        """
        key = _normalise(path)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        text = _read_text(self.root, key)
        self._cache.put(key, text)
        return text


def _kind(entry: os.DirEntry[str]) -> str:
    """Classify a directory entry without following symlinks.

    Args:
        entry: Entry from :func:`os.scandir`.

    Returns:
        ``"dir"``, ``"file"`` or ``"skip"`` (symlinks, specials, unreadable entries).
    """
    try:
        if entry.is_symlink():
            return "skip"
        if entry.is_dir(follow_symlinks=False):
            return "dir"
        return "file" if entry.is_file(follow_symlinks=False) else "skip"
    except OSError:
        return "skip"


def _size(entry: os.DirEntry[str]) -> int | None:
    """Return an entry's size, or ``None`` when it vanished or cannot be stat-ed.

    Args:
        entry: Directory entry.

    Returns:
        Size in bytes or ``None``.
    """
    try:
        return entry.stat(follow_symlinks=False).st_size
    except OSError:
        return None


def _looks_binary(path: Path) -> bool:
    """Sniff the first 8 KiB for a NUL byte (UTF-16 with BOM counts as text).

    Args:
        path: File to sniff.

    Returns:
        ``True`` for binary or unreadable files.
    """
    try:
        with path.open("rb") as handle:
            head = handle.read(_SNIFF_BYTES)
    except OSError:
        return True
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return False
    return b"\x00" in head


def _source_file(entry: os.DirEntry[str], rel: str, globs: Sequence[str]) -> SourceFile | None:
    """Turn a file entry into metadata unless it must be skipped.

    Args:
        entry: File entry.
        rel: Its repository-relative path.
        globs: Ignore globs.

    Returns:
        Metadata, or ``None`` for ignored, oversized or binary files.
    """
    if globs and path_matches_any(rel, globs):
        return None
    size = _size(entry)
    if size is None or size > MAX_FILE_BYTES:
        return None
    language = detect_language(rel)
    if language == "other":
        suffix = os.path.splitext(entry.name)[1].lower()  # noqa: PTH122 - str, no Path churn
        if suffix in _BINARY_EXTENSIONS or _looks_binary(Path(entry.path)):
            return None
    return SourceFile(rel, language, size)


def _prune(name: str, rel: str, globs: Sequence[str]) -> bool:
    """Decide whether a directory must not be descended into.

    Args:
        name: Directory base name.
        rel: Repository-relative directory path.
        globs: Ignore globs.

    Returns:
        ``True`` when the directory is ignored by name or by glob.
    """
    if name in DEFAULT_IGNORED_DIRS:
        return True
    return bool(globs) and (
        path_matches_any(rel, globs) or any(match_glob(rel + "/", g) for g in globs)
    )


def snapshot(
    root: Path, *, ignore_globs: Sequence[str] = (), max_files: int = 50_000
) -> RepoSnapshot:
    """Walk a repository once and capture file metadata.

    Args:
        root: Repository root.
        ignore_globs: Extra ignore globs (typically ``Config.ignore_paths``).
        max_files: Stop after this many files (``truncated`` is then ``True``).

    Returns:
        The snapshot; unreadable directories are listed in ``errors``.
    """
    base = Path(root)
    globs = tuple(ignore_globs)
    files: list[SourceFile] = []
    errors: list[str] = []
    stack = [""]
    truncated = False
    while stack and not truncated:
        rel_dir = stack.pop()
        try:
            with os.scandir(base / rel_dir) as listing:
                entries = sorted(listing, key=lambda e: e.name)
        except OSError as exc:
            errors.append(f"{rel_dir or '.'}: {exc.strerror or exc}")
            continue
        subdirs = []
        for entry in entries:
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            kind = _kind(entry)
            if kind == "dir" and not _prune(entry.name, rel, globs):
                subdirs.append(rel)
            elif kind == "file":
                found = _source_file(entry, rel, globs)
                if found is not None:
                    files.append(found)
                    truncated = len(files) > max_files
                    if truncated:
                        files.pop()
                        break
        stack.extend(reversed(subdirs))
    files.sort(key=lambda f: f.path)
    return RepoSnapshot(base, tuple(files), truncated, tuple(errors))
