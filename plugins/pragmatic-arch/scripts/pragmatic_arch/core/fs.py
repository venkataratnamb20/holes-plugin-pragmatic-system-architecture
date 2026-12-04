r"""Repository snapshot: fast listing plus a bounded, safe, lazily-read text source.

:func:`snapshot` lists files once and records only metadata:

* inside a git work tree it asks ``git ls-files -z -co --exclude-standard`` (honours
  ``.gitignore``; paths sorted before truncation), otherwise it walks with
  :func:`os.scandir` (iterative, sorted, pruning ignored directories before descending);
* :data:`DEFAULT_IGNORED_DIRS` and ``ignore_globs`` apply to both listings;
* symlinks, FIFOs, sockets and devices are skipped, as are files over
  :data:`MAX_FILE_BYTES` and binaries.

Contents are read on demand through a :class:`TextSource`. :class:`DiskSource` never
follows a symlink out of the root, never opens a non-regular file (a FIFO would hang a
hook), decodes UTF-8 (UTF-16 with a BOM) with replacement and keeps a byte-bounded LRU
cache. :func:`snapshot_from_texts` builds an in-memory snapshot for tests.

Binary detection is two-tiered for speed: files with a recognised source language are
trusted to be text (``read`` still returns ``""`` for NUL-containing content), files with
well-known binary extensions are skipped without opening them, and every other file is
sniffed for a NUL byte in its first 8 KiB.

Glob semantics live in :mod:`pragmatic_arch.core.globs` (re-exported here).

Examples:
    >>> snap = snapshot_from_texts({"src/app.py": "print(1)\n"})
    >>> [f.language for f in snap.files], snap.read("src/app.py")
    (['python'], 'print(1)\n')
"""

from __future__ import annotations

import codecs
import ntpath
import os
import posixpath
import re
import stat
from collections import Counter, OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Literal, Protocol, cast

from pragmatic_arch.core.gitio import GitError, GitRunner, ls_files, make_runner
from pragmatic_arch.core.globs import (
    compile_glob,
    match_glob,
    match_path_or_parent,
    normalise,
)

path_matches_any = match_path_or_parent
"""Backward-compatible alias of :func:`pragmatic_arch.core.globs.match_path_or_parent`."""

__all__ = [
    "DEFAULT_CACHE_BYTES",
    "DEFAULT_IGNORED_DIRS",
    "LANGUAGES",
    "MAX_CONFIG_BYTES",
    "MAX_FILE_BYTES",
    "DiskSource",
    "MemorySource",
    "RepoSnapshot",
    "SourceFile",
    "TextSource",
    "UnsafeFileError",
    "detect_language",
    "inside_root",
    "match_glob",
    "path_matches_any",
    "read_small_file",
    "rel_posix",
    "snapshot",
    "snapshot_from_texts",
]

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

DEFAULT_CACHE_BYTES = 64 << 20
"""Default byte budget of one snapshot's read cache."""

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


class TextSource(Protocol):
    """Where a snapshot's file contents come from (disk, memory, a VCS revision...)."""

    def read(self, path: str) -> str:
        """Return a file's text, or ``""`` when missing, binary, too big or unsafe.

        Args:
            path: Repository-relative path.
        """
        ...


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
    return data.decode("utf-8", "replace").removeprefix("\ufeff")


def _within(path: str, root: str) -> bool:
    """Tell whether a resolved path lies inside a resolved root.

    Args:
        path: Resolved, case-normalised path.
        root: Resolved, case-normalised root.

    Returns:
        ``True`` for the root itself or anything below it.
    """
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _read_regular(path: str) -> bytes | None:
    """Read a regular file without ever blocking on FIFOs or devices.

    The file is opened non-blocking and checked with ``fstat`` on the open descriptor,
    so a FIFO swapped in after listing cannot hang the caller.

    Args:
        path: Absolute path.

    Returns:
        Up to ``MAX_FILE_BYTES + 1`` bytes, or ``None`` for non-regular or unreadable files.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as handle:
            return handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)


MAX_CONFIG_BYTES = 256 * 1024
"""Cap for configuration-like files (project config, organisation policy)."""


class UnsafeFileError(OSError):
    """A file that must not be read: not regular, too large, or a symlink out of the root."""


def inside_root(root: Path | str, path: Path | str) -> bool:
    """Tell whether a path, with every symlink resolved, stays inside a root.

    Args:
        root: Repository root.
        path: Candidate path (it need not exist; existing symlinked parents count).

    Returns:
        ``True`` for the root itself or anything below it.
    """
    real = os.path.normcase(os.path.realpath(path))
    return _within(real, os.path.normcase(os.path.realpath(root)))


def _check_link(path: Path, root: Path | str | None) -> None:
    """Refuse a symlink whose target lies outside ``root`` (when a root is given).

    Args:
        path: The symlink.
        root: Directory the target must stay in, or ``None`` to allow any target.

    Raises:
        UnsafeFileError: When the target escapes ``root``.
    """
    if root is not None and not inside_root(root, path):
        raise UnsafeFileError(f"{path.name} is a symlink pointing outside the repository")


def read_small_file(path: Path | str, *, max_bytes: int, root: Path | str | None = None) -> bytes:
    """Read a small regular file defensively (configuration, policy, baseline).

    A repository controls these files, so a planted FIFO, a symlink to ``/dev/zero`` or
    a huge file must fail fast instead of hanging or exhausting memory: the path is
    ``lstat``-ed, symlinks may not leave ``root``, the file is opened non-blocking and
    re-checked with ``fstat`` on the descriptor, and at most ``max_bytes + 1`` bytes are
    read.

    Args:
        path: File to read.
        max_bytes: Largest accepted size.
        root: When given, a symlinked ``path`` must resolve inside this directory.

    Returns:
        The file content.

    Raises:
        FileNotFoundError: When the file (or a symlink's target) does not exist.
        UnsafeFileError: For non-regular, oversized or root-escaping files.
        OSError: When the file cannot be read.
    """
    target = Path(path)
    if stat.S_ISLNK(target.lstat().st_mode):
        _check_link(target, root)
    if not stat.S_ISREG(target.stat().st_mode):
        raise UnsafeFileError(f"{target.name} is not a regular file")
    too_large = UnsafeFileError(f"{target.name} is larger than {max_bytes} bytes")
    fd = os.open(target, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise UnsafeFileError(f"{target.name} is not a regular file")
        if info.st_size > max_bytes:
            raise too_large
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(max_bytes + 1)
    finally:
        os.close(fd)
    if len(data) > max_bytes:  # the file grew after fstat
        raise too_large
    return data


class DiskSource:
    """Reads files below a root with a byte-bounded LRU cache (lazy proxy over disk).

    Paths escaping the root (``..``, absolute paths, symlinks resolving outside) read as
    ``""``; so do non-regular, oversized, binary and unreadable files.
    """

    def __init__(self, root: Path, *, cache_bytes: int = DEFAULT_CACHE_BYTES) -> None:
        """Create a source.

        Args:
            root: Repository root.
            cache_bytes: Maximum raw bytes kept in the cache.
        """
        self.root = Path(root)
        self.cache_bytes = cache_bytes
        self._real_root = os.path.normcase(os.path.realpath(self.root))
        self._entries: OrderedDict[str, tuple[str, int]] = OrderedDict()
        self._bytes = 0

    def _load(self, key: str) -> tuple[str, int]:
        """Read and decode one file safely.

        Args:
            key: Normalised relative path.

        Returns:
            ``(text, raw byte count)``.
        """
        real = os.path.realpath(self.root / key)
        if not _within(os.path.normcase(real), self._real_root):
            return "", 0
        data = _read_regular(real)
        if data is None or len(data) > MAX_FILE_BYTES:
            return "", 0
        return _decode(data), len(data)

    def read(self, path: str) -> str:
        """Return a file's text, reading it at most once while it stays cached.

        Args:
            path: Repository-relative path.

        Returns:
            The decoded text or ``""``.
        """
        key = normalise(path)
        if not key or ".." in PurePosixPath(key).parts:
            return ""
        hit = self._entries.get(key)
        if hit is not None:
            self._entries.move_to_end(key)
            return hit[0]
        text, size = self._load(key)
        self._entries[key] = (text, size)
        self._bytes += size
        while self._bytes > self.cache_bytes and len(self._entries) > 1:
            _, (_, evicted) = self._entries.popitem(last=False)
            self._bytes -= evicted
        return text


class MemorySource:
    """In-memory :class:`TextSource` (tests, hook payloads, virtual files)."""

    def __init__(self, texts: Mapping[str, str]) -> None:
        """Store the texts.

        Args:
            texts: Relative path to content.
        """
        self._texts = {normalise(k): v for k, v in texts.items()}

    def read(self, path: str) -> str:
        """Return the stored text.

        Args:
            path: Relative path.

        Returns:
            The text, or ``""`` when unknown.
        """
        return self._texts.get(normalise(path), "")


@dataclass(frozen=True)
class RepoSnapshot:
    """Immutable listing of a repository plus the source its texts are read from.

    Attributes:
        root: Repository root directory.
        files: Files sorted by path.
        source: Text source (a :class:`DiskSource` on ``root`` when omitted).
        truncated: ``True`` when the listing stopped at ``max_files``.
        errors: Problems met while listing (unreadable directories...).
    """

    root: Path
    files: tuple[SourceFile, ...]
    source: TextSource | None = field(default=None, compare=False, repr=False)
    truncated: bool = False
    errors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Default the text source to the disk below ``root``."""
        if self.source is None:
            object.__setattr__(self, "source", DiskSource(self.root))

    @cached_property
    def _index(self) -> dict[str, SourceFile]:
        """Path to file metadata."""
        return {f.path: f for f in self.files}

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
        return normalise(path) in self._index

    def file(self, path: str) -> SourceFile | None:
        """Look up file metadata.

        Args:
            path: Relative path.

        Returns:
            The metadata, or ``None`` when not listed.
        """
        return self._index.get(normalise(path))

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
        """Select files whose path matches a glob (see :mod:`pragmatic_arch.core.globs`).

        Args:
            pattern: Glob such as ``**/*.py`` or ``Dockerfile``.

        Returns:
            Matching files in path order.
        """
        regex = compile_glob(pattern)
        return tuple(f for f in self.files if regex.match(f.path))

    def read(self, path: str) -> str:
        """Return a file's text through the snapshot's source.

        Args:
            path: Relative path (listed or not).

        Returns:
            The decoded text or ``""``.
        """
        return cast(TextSource, self.source).read(path)


def snapshot_from_texts(
    files: Mapping[str, str], *, root: Path = Path("/in-memory")
) -> RepoSnapshot:
    """Build an in-memory snapshot (no disk access; for tests and virtual inputs).

    Args:
        files: Relative path to text.
        root: Nominal root reported by the snapshot.

    Returns:
        A snapshot whose files are sorted and whose reads come from ``files``.
    """
    entries = sorted(
        (
            SourceFile(normalise(p), detect_language(p), len(t.encode("utf-8")))
            for p, t in files.items()
        ),
        key=lambda f: f.path,
    )
    return RepoSnapshot(Path(root), tuple(entries), MemorySource(files))


def _kind(entry: os.DirEntry[str]) -> str:
    """Classify a directory entry without following symlinks.

    Args:
        entry: Entry from :func:`os.scandir`.

    Returns:
        ``"dir"``, ``"file"`` (regular files only) or ``"skip"``.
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


def _regular_size(path: Path) -> int | None:
    """``lstat`` a listed path: size of a regular file, else ``None``.

    Args:
        path: Absolute path.

    Returns:
        Size in bytes, or ``None`` for symlinks, FIFOs, devices, directories or errors.
    """
    try:
        info = path.lstat()
    except OSError:
        return None
    return info.st_size if stat.S_ISREG(info.st_mode) else None


def _looks_binary(path: Path) -> bool:
    """Sniff the first 8 KiB for a NUL byte (UTF-16 with BOM counts as text).

    Args:
        path: File to sniff.

    Returns:
        ``True`` for binary or unreadable files.
    """
    data = _read_regular(str(path))
    if data is None:
        return True
    head = data[:_SNIFF_BYTES]
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return False
    return b"\x00" in head


def _classify(base: Path, rel: str, size: int | None) -> SourceFile | None:
    """Turn a listed regular file into metadata unless it must be skipped.

    Args:
        base: Repository root.
        rel: Repository-relative POSIX path.
        size: Size in bytes, or ``None`` when not a readable regular file.

    Returns:
        Metadata, or ``None`` for oversized or binary files.
    """
    if size is None or size > MAX_FILE_BYTES:
        return None
    language = detect_language(rel)
    if language == "other":
        suffix = PurePosixPath(rel).suffix.lower()
        if suffix in _BINARY_EXTENSIONS or _looks_binary(base / rel):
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
        match_path_or_parent(rel, globs) or any(match_glob(rel + "/", g) for g in globs)
    )


@dataclass(frozen=True)
class _Listing:
    """Result of one listing strategy."""

    files: tuple[SourceFile, ...]
    truncated: bool
    errors: tuple[str, ...]


def _walk(base: Path, globs: Sequence[str], max_files: int) -> _Listing:
    """List files with ``os.scandir`` (deterministic depth-first, sorted entries).

    Args:
        base: Repository root.
        globs: Ignore globs.
        max_files: Maximum number of files.

    Returns:
        The listing.
    """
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
            elif kind == "file" and not (globs and match_path_or_parent(rel, globs)):
                found = _classify(base, rel, _size(entry))
                if found is not None:
                    files.append(found)
                    truncated = len(files) > max_files
                    if truncated:
                        files.pop()
                        break
        stack.extend(reversed(subdirs))
    return _Listing(tuple(sorted(files, key=lambda f: f.path)), truncated, tuple(errors))


def _from_git(base: Path, run: GitRunner, globs: Sequence[str], max_files: int) -> _Listing:
    """List files with ``git ls-files`` (sorted before truncation).

    Args:
        base: Repository root.
        run: Git runner rooted at ``base``.
        globs: Ignore globs.
        max_files: Maximum number of files.

    Returns:
        The listing.

    Raises:
        GitError: When ``base`` is not inside a work tree or git fails.
    """
    files: list[SourceFile] = []
    for rel in sorted(ls_files(run)):
        directories = rel.split("/")[:-1]
        if DEFAULT_IGNORED_DIRS.intersection(directories) or ".." in directories:
            continue
        if globs and match_path_or_parent(rel, globs):
            continue
        found = _classify(base, rel, _regular_size(base / rel))
        if found is not None:
            files.append(found)
    return _Listing(tuple(files[:max_files]), len(files) > max_files, ())


GitChoice = GitRunner | Literal["auto"] | None


def _has_git_marker(base: Path) -> bool:
    """Cheaply tell whether ``base`` may be inside a git work tree (no process spawn).

    Args:
        base: Directory.

    Returns:
        ``True`` when ``base`` or an ancestor contains a ``.git`` entry.
    """
    resolved = base.resolve()
    return any((candidate / ".git").exists() for candidate in (resolved, *resolved.parents))


def snapshot(
    root: Path,
    *,
    ignore_globs: Sequence[str] = (),
    max_files: int = 50_000,
    cache_bytes: int = DEFAULT_CACHE_BYTES,
    git: GitChoice = "auto",
) -> RepoSnapshot:
    """List a repository once and capture file metadata.

    Args:
        root: Repository root.
        ignore_globs: Extra ignore globs (typically ``Config.ignore_paths``).
        max_files: Stop after this many files (``truncated`` is then ``True``).
        cache_bytes: Byte budget of the read cache.
        git: ``"auto"`` tries ``git ls-files`` and falls back to a directory walk,
            ``None`` always walks, a runner forces that runner.

    Returns:
        The snapshot; listing problems are recorded in ``errors``.
    """
    base = Path(root)
    globs = tuple(ignore_globs)
    run = (make_runner(base) if _has_git_marker(base) else None) if git == "auto" else git
    listing: _Listing | None = None
    if run is not None and base.is_dir():
        try:
            listing = _from_git(base, run, globs, max_files)
        except GitError:
            listing = None
    if listing is None:
        listing = _walk(base, globs, max_files)
    return RepoSnapshot(
        base,
        listing.files,
        DiskSource(base, cache_bytes=cache_bytes),
        listing.truncated,
        listing.errors,
    )


def rel_posix(root: Path | str, file_path: str, *, is_windows: bool | None = None) -> str | None:
    r"""Express a (possibly absolute) file path relative to a root, in POSIX form.

    Both paths are resolved (symlinks, ``/private/var`` vs ``/var``, ``C:/`` vs ``C:\``)
    and compared case-insensitively on Windows.

    Args:
        root: Repository root.
        file_path: Absolute path, or a path relative to ``root``.
        is_windows: Platform override (defaults to ``os.name == "nt"``).

    Returns:
        ``src/a.py`` style path, or ``None`` when the path is the root itself or lies
        outside it.

    Examples:
        >>> rel_posix("/repo", "/repo/src/a.py", is_windows=False)
        'src/a.py'
        >>> rel_posix("C:\\repo", "c:/Repo/src/a.py", is_windows=True)
        'src/a.py'
    """
    windows = os.name == "nt" if is_windows is None else is_windows
    mod = ntpath if windows else posixpath
    native = windows == (os.name == "nt")
    resolve: Callable[[str], str] = os.path.realpath if native else mod.abspath
    base = resolve(str(root))
    full = resolve(mod.join(base, str(file_path)))
    base_key, full_key = mod.normcase(base), mod.normcase(full)
    sep = mod.sep
    if full_key == base_key or not full_key.startswith(base_key.rstrip(sep) + sep):
        return None
    return full[len(base.rstrip(sep)) + 1 :].replace("\\", "/")
