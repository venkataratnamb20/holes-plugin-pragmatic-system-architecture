r"""Java/Kotlin import strategy: ``import`` lines resolved through declared packages.

Kinds: ``import`` and ``static-import``. Each file's ``package`` declaration feeds two
indexes built once per snapshot: fully qualified type (``package`` + file stem) to file,
and package to its first file. A type import resolves to its file (nested types fall back
to the enclosing type), a wildcard import to the first file of the package; that is
enough to attribute the dependency to a module.

Examples:
    >>> parsed = parse("A.java", "package com.acme;\nimport com.acme.billing.Invoice;\n")
    >>> parsed.declares, [(i.target, i.line) for i in parsed.imports]
    (('com.acme',), [('com.acme.billing.Invoice', 2)])
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable, Mapping

from pragmatic_arch.core.facts import ImportEdge
from pragmatic_arch.lang.imports.resolve import (
    EMPTY_PARSE,
    ParsedFile,
    RawImport,
    RepoIndex,
    group_index,
    line_finder,
    nearest,
    under,
)

LANGUAGES: frozenset[str] = frozenset({"java", "kotlin"})

_IMPORT = re.compile(
    r"^[ \t]*import[ \t]+(static[ \t]+)?([A-Za-z_][\w.]{0,300}?)(\.\*)?[ \t]*(?:;|[ \t]as[ \t]|$)",
    re.MULTILINE,
)
_PACKAGE = re.compile(r"^[ \t]*package[ \t]+([A-Za-z_][\w.]{0,300})", re.MULTILINE)
_SUFFIXES = (".java", ".kt", ".kts")


def parse(path: str, text: str) -> ParsedFile:
    """Parse one Java/Kotlin file's package and imports.

    Args:
        path: Repository-relative path (unused; part of the strategy protocol).
        text: File content.

    Returns:
        Imports in order and the declared package.
    """
    del path
    if "import" not in text and "package" not in text:
        return EMPTY_PARSE
    package = _PACKAGE.search(text)
    line_of = line_finder(text)
    imports = []
    for match in _IMPORT.finditer(text):
        kind = "static-import" if match.group(1) else "import"
        target = match.group(2) + (".*" if match.group(3) else "")
        imports.append(RawImport(target, line_of(match.start()), kind))
    return ParsedFile(tuple(imports), (package.group(1),) if package else ())


def _stem(path: str) -> str:
    """Return a source file's type name.

    Args:
        path: File path.

    Returns:
        Base name without the Java/Kotlin suffix.
    """
    name = posixpath.basename(path)
    return next((name[: -len(s)] for s in _SUFFIXES if name.endswith(s)), name)


def build_indexes(
    declared: Iterable[tuple[str, str]],
) -> tuple[Mapping[str, tuple[str, ...]], Mapping[str, tuple[str, ...]]]:
    """Index declared packages.

    Args:
        declared: ``(file, package)`` pairs.

    Returns:
        ``(fully qualified type → files, package → files)``.
    """
    pairs = sorted(declared)
    types = group_index((path, f"{package}.{_stem(path)}") for path, package in pairs)
    return types, group_index(pairs)


def resolve(index: RepoIndex, raw: RawImport, path: str = "") -> str | None:
    """Resolve one import through the package indexes (nearest declaration wins).

    Args:
        index: Repository index.
        raw: Parsed import.
        path: Importing file (breaks ties between duplicated packages).

    Returns:
        A listed file, or ``None`` (JDK or third-party).
    """
    if raw.target.endswith(".*"):
        owner = raw.target[:-2]
        return nearest(path, index.java_types.get(owner) or index.java_packages.get(owner, ()))
    parts = raw.target.split(".")
    for depth in range(len(parts), 1, -1):
        found = index.java_types.get(".".join(parts[:depth]))
        if found:
            return nearest(path, found)
    return None


def resolve_file(path: str, parsed: ParsedFile, index: RepoIndex) -> tuple[ImportEdge, ...]:
    """Resolve one file's imports.

    Args:
        path: Importing file.
        parsed: Its parsed imports.
        index: Repository index.

    Returns:
        Edges in source order.
    """
    return tuple(
        dict.fromkeys(
            ImportEdge(path, raw.target, raw.line, raw.kind, resolve(index, raw, path))
            for raw in parsed.imports
        )
    )


def _type_path(target: str) -> str:
    """Cut a dotted import after its first capitalised segment (the top-level type).

    Static members and nested types live in the file of their top-level type.

    Args:
        target: Dotted import without a ``.*`` suffix.

    Returns:
        ``package.Type`` (unchanged when no segment is capitalised).
    """
    parts = target.split(".")
    cut = next((i for i, part in enumerate(parts) if part[:1].isupper()), len(parts) - 1)
    return ".".join(parts[: cut + 1])


def guess(path: str, raw: RawImport, roots: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """Guess the files an import names from module roots alone (hook mode).

    A root such as ``src/main/java/com/acme/billing`` is read as package
    ``com.acme.billing`` (every suffix of the root is tried, longest first, as long as the
    importing file shares the prefix), and the import's remaining segments become the
    path below the root.

    Args:
        path: Importing file.
        raw: Parsed import.
        roots: Literal module root directories.

    Returns:
        ``(target, candidate files)``.
    """
    target = _type_path(raw.target.removesuffix(".*"))
    best: tuple[int, str] | None = None
    for root in roots:
        parts = root.split("/")
        for split in range(len(parts)):
            prefix, package = "/".join(parts[:split]), ".".join(parts[split:])
            if under(path, prefix) and (target == package or target.startswith(package + ".")):
                rest = target[len(package) :].lstrip(".").replace(".", "/")
                base = f"{root}/{rest}" if rest else root
                if best is None or len(package) > best[0]:
                    best = (len(package), base)
    if best is None:
        return raw.target, ()
    if not target.rsplit(".", 1)[-1][:1].isupper():
        return raw.target, (f"{best[1]}/package-info.java",)
    return raw.target, tuple(best[1] + suffix for suffix in _SUFFIXES[:2])
