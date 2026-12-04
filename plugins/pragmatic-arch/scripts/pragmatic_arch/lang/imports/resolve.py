"""Shared vocabulary and path arithmetic for the import strategies.

Every strategy parses a file into :class:`RawImport` records (no file-system knowledge),
then resolves them against a :class:`RepoIndex` built once per snapshot. Resolution only
ever answers with paths that are listed in the snapshot, and :func:`join_inside` refuses
anything that would climb above the repository root, so a crafted ``../../etc/passwd``
import can never make an analyzer read or report a file outside the repository.

Examples:
    >>> join_inside("src/app", "../lib/x"), join_inside("src", "../../x")
    ('src/lib/x', None)
"""

from __future__ import annotations

import bisect
import posixpath
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from types import MappingProxyType

CODE_LANGUAGES: frozenset[str] = frozenset(
    {"python", "typescript", "javascript", "java", "kotlin", "csharp", "go", "ruby", "php"}
)
"""Languages whose files count as production code (module LOC, building blocks...)."""

_DRIVE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True)
class RawImport:
    """One import statement as written, before resolution.

    Attributes:
        target: Imported module, package, namespace or path as written (without the
            leading dots of a Python relative import).
        line: 1-based line of the statement.
        kind: Statement kind (``import``, ``from``, ``require``, ``using`` ...).
        names: Names imported by a Python ``from`` statement (or the private attribute
            of a ``private`` access).
        level: Number of leading dots of a Python relative import.
    """

    target: str
    line: int
    kind: str
    names: tuple[str, ...] = ()
    level: int = 0


@dataclass(frozen=True)
class ParsedFile:
    """What a strategy learned from one file.

    Attributes:
        imports: Import statements in source order.
        declares: Namespaces or packages the file declares (Java ``package``, C#
            ``namespace``), used to index cross-file resolution.
    """

    imports: tuple[RawImport, ...] = ()
    declares: tuple[str, ...] = ()


EMPTY_PARSE = ParsedFile()
"""Result for files without imports."""


@dataclass(frozen=True)
class TsPaths:
    """Module-resolution settings of one ``tsconfig.json``/``jsconfig.json``.

    Attributes:
        directory: Directory of the config file.
        base_url: Repository-relative ``baseUrl`` directory, if set.
        paths: ``compilerOptions.paths`` as ``(pattern, targets)`` pairs.
        paths_base: Directory the ``paths`` targets are relative to.
    """

    directory: str
    base_url: str | None = None
    paths: tuple[tuple[str, tuple[str, ...]], ...] = ()
    paths_base: str = ""


@dataclass(frozen=True)
class PackageEntry:
    """A workspace package (``package.json`` with a ``name``).

    Attributes:
        name: Package name (``@scope/name``).
        directory: Directory holding the ``package.json``.
        entries: Entry-point paths named by ``source``/``types``/``module``/``main``/
            ``exports``, relative to :attr:`directory`.
    """

    name: str
    directory: str
    entries: tuple[str, ...] = ()


def _no_paths() -> Mapping[str, TsPaths]:
    """Return an empty read-only mapping (dataclass default factory).

    Returns:
        Empty mapping.
    """
    return MappingProxyType({})


def _no_strings() -> Mapping[str, tuple[str, ...]]:
    """Return an empty read-only mapping (dataclass default factory).

    Returns:
        Empty mapping.
    """
    return MappingProxyType({})


@dataclass(frozen=True)
class RepoIndex:
    """Everything resolution needs to know about the repository (built once).

    Attributes:
        files: Every listed file path.
        python_roots: Directories Python absolute imports are resolved from.
        ts_configs: Directory to the TypeScript settings that apply below it.
        packages: Workspace packages, longest name first.
        java_types: Fully qualified Java/Kotlin type name to its files (sorted).
        java_packages: Java/Kotlin package to its files (sorted).
        cs_namespaces: C# namespace to its declaring files (sorted).
        cs_scopes: Directories holding a ``.sln``/``.slnx`` solution file.
    """

    files: frozenset[str]
    python_roots: tuple[str, ...] = ("",)
    ts_configs: Mapping[str, TsPaths] = field(default_factory=_no_paths)
    packages: tuple[PackageEntry, ...] = ()
    java_types: Mapping[str, tuple[str, ...]] = field(default_factory=_no_strings)
    java_packages: Mapping[str, tuple[str, ...]] = field(default_factory=_no_strings)
    cs_namespaces: Mapping[str, tuple[str, ...]] = field(default_factory=_no_strings)
    cs_scopes: frozenset[str] = frozenset()

    @cached_property
    def dirs(self) -> frozenset[str]:
        """Return every directory that holds a listed file (``""`` is the root).

        Returns:
            Directory paths.
        """
        found = {""}
        for path in self.files:
            parts = path.split("/")[:-1]
            for depth in range(1, len(parts) + 1):
                found.add("/".join(parts[:depth]))
        return frozenset(found)

    def first(self, candidates: Iterable[str | None]) -> str | None:
        """Return the first candidate that is a listed file.

        Args:
            candidates: Paths in preference order (``None`` entries are skipped).

        Returns:
            The first listed path, or ``None``.
        """
        return next((c for c in candidates if c is not None and c in self.files), None)


def join_inside(base_dir: str, relative: str) -> str | None:
    r"""Join a relative path to a directory and normalise it, staying inside the root.

    Args:
        base_dir: Repository-relative directory (``""`` for the root).
        relative: Relative path as written (``\\`` separators accepted).

    Returns:
        Normalised repository-relative path (``""`` for the root itself), or ``None`` for
        absolute paths, drive letters and paths escaping the root.

    Examples:
        >>> join_inside("", "./a/../b")
        'b'
    """
    text = relative.replace("\\", "/")
    if not text or text.startswith("/") or _DRIVE.match(text):
        return None
    joined = posixpath.normpath(posixpath.join(base_dir, text) if base_dir else text)
    if joined == ".":
        return ""
    if joined == ".." or joined.startswith("../"):
        return None
    return joined


def parent_dir(path: str) -> str:
    """Return the directory of a repository-relative path.

    Args:
        path: File or directory path.

    Returns:
        Parent directory (``""`` for top-level entries).
    """
    return posixpath.dirname(path)


def ancestor_dirs(path: str) -> tuple[str, ...]:
    """List the directories above a path, nearest first, ending with the root ``""``.

    Args:
        path: Repository-relative file path.

    Returns:
        Ancestor directories.

    Examples:
        >>> ancestor_dirs("a/b/c.py")
        ('a/b', 'a', '')
    """
    parts = path.split("/")[:-1]
    return (*("/".join(parts[:depth]) for depth in range(len(parts), 0, -1)), "")


def under(path: str, directory: str) -> bool:
    """Tell whether a path lies inside (or is) a directory.

    Args:
        path: Repository-relative path.
        directory: Repository-relative directory (``""`` is the root).

    Returns:
        ``True`` when ``path`` is ``directory`` or below it.
    """
    return not directory or path == directory or path.startswith(directory + "/")


_NEWLINE = re.compile("\n")


def line_finder(text: str) -> Callable[[int], int]:
    r"""Map character offsets to 1-based lines in O(log n) after one C-speed scan.

    Args:
        text: File content.

    Returns:
        ``offset -> line`` function.

    Examples:
        >>> line_finder("a\nb\nc")(4)
        3
    """
    starts = [match.start() for match in _NEWLINE.finditer(text)]
    return lambda offset: bisect.bisect_left(starts, offset) + 1


def is_comment_prefix(text: str, offset: int) -> bool:
    """Tell whether a match starts on a line that is a ``//``, ``#`` or ``*`` comment.

    Args:
        text: File content.
        offset: Start of the match.

    Returns:
        ``True`` when the text between the line start and ``offset`` opens a comment.
    """
    head = text[text.rfind("\n", 0, offset) + 1 : offset].lstrip()
    return head.startswith(("//", "/*", "*", "#"))


def nearest(source: str, candidates: Iterable[str]) -> str | None:
    """Pick the candidate sharing the longest directory prefix with a source file.

    Duplicated packages or namespaces (copies of a project side by side) then resolve
    inside the importing file's own tree.

    Args:
        source: Importing file.
        candidates: Sorted candidate files.

    Returns:
        The nearest candidate (first on ties), or ``None`` when there is none.

    Examples:
        >>> nearest("b/x/A.cs", ["a/x/B.cs", "b/x/B.cs"])
        'b/x/B.cs'
    """
    parts = source.split("/")[:-1]
    best: tuple[int, str] | None = None
    for candidate in candidates:
        other = candidate.split("/")[:-1]
        shared = next(
            (i for i, (a, b) in enumerate(zip(parts, other, strict=False)) if a != b),
            min(len(parts), len(other)),
        )
        if best is None or shared > best[0]:
            best = (shared, candidate)
    return None if best is None else best[1]


def group_index(pairs: Iterable[tuple[str, str]]) -> Mapping[str, tuple[str, ...]]:
    """Group ``(file, key)`` pairs into ``key → sorted files``.

    Args:
        pairs: Declarations.

    Returns:
        Read-only index.
    """
    grouped: dict[str, set[str]] = {}
    for path, key in pairs:
        grouped.setdefault(key, set()).add(path)
    return MappingProxyType({k: tuple(sorted(v)) for k, v in sorted(grouped.items())})
