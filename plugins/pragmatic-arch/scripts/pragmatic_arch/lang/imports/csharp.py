r"""C# import strategies: ``using`` directives and MSBuild ``<ProjectReference>`` items.

``using`` (kinds ``using``/``using-static``) names namespaces, so each ``.cs`` file's
``namespace`` declarations (block or file-scoped) feed an index ``namespace → first
declaring file``; a directive resolves to that file, which is enough to attribute it to
a module. Aliases and ``using static`` may name a type, so they fall back to the
enclosing namespace.

Project files (``.csproj``/``.fsproj``/``.vbproj``) yield ``project-reference`` edges.
They are parsed with :mod:`xml.etree.ElementTree` only after rejecting any DTD or entity
declaration (no external entities, no entity expansion), with a regex fallback for
malformed XML. ``Include`` paths are resolved relative to the project file;
``$(MSBuildThisFileDirectory)``/``$(MSBuildProjectDirectory)`` are understood, other
properties and wildcards are left unresolved.

Examples:
    >>> parse("A.cs", "using Acme.Billing;\nnamespace Acme.Orders;\n").declares
    ('Acme.Orders',)
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping

from pragmatic_arch.core.facts import ImportEdge
from pragmatic_arch.lang.imports.resolve import (
    EMPTY_PARSE,
    ParsedFile,
    RawImport,
    RepoIndex,
    ancestor_dirs,
    group_index,
    join_inside,
    line_finder,
    nearest,
    parent_dir,
    under,
)

LANGUAGES: frozenset[str] = frozenset({"csharp"})
PROJECT_SUFFIXES: tuple[str, ...] = (".csproj", ".fsproj", ".vbproj")

_USING = re.compile(
    r"^[ \t]*(?:global[ \t]+)?using[ \t]+(static[ \t]+)?(?:(\w+)[ \t]*=[ \t]*)?"
    r"([A-Za-z_][\w.]{0,300})[ \t]*;",
    re.MULTILINE,
)
_NAMESPACE = re.compile(r"^[ \t]*namespace[ \t]+([A-Za-z_][\w.]{0,300})", re.MULTILINE)
_DANGEROUS_XML = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)", re.IGNORECASE)
_REFERENCE = re.compile(r"<ProjectReference\b[^>]{0,500}?\bInclude\s*=\s*\"([^\"]{1,500})\"")
_DIR_PROPERTIES = ("$(MSBuildThisFileDirectory)", "$(MSBuildProjectDirectory)")


def parse(path: str, text: str) -> ParsedFile:
    """Parse one C# file's ``using`` directives and namespace declarations.

    Args:
        path: Repository-relative path (unused; part of the strategy protocol).
        text: File content.

    Returns:
        Directives in order and declared namespaces.
    """
    del path
    if "using" not in text and "namespace" not in text:
        return EMPTY_PARSE
    line_of = line_finder(text)
    imports = []
    for match in _USING.finditer(text):
        typed = bool(match.group(1) or match.group(2))
        kind = "using-static" if match.group(1) else ("using-alias" if typed else "using")
        imports.append(RawImport(match.group(3), line_of(match.start()), kind))
    declares = tuple(dict.fromkeys(m.group(1) for m in _NAMESPACE.finditer(text)))
    return ParsedFile(tuple(imports), declares)


def build_index(declared: Iterable[tuple[str, str]]) -> Mapping[str, tuple[str, ...]]:
    """Index namespaces by their declaring files.

    Args:
        declared: ``(file, namespace)`` pairs.

    Returns:
        Namespace to sorted files.
    """
    return group_index(declared)


def resolve(index: RepoIndex, raw: RawImport, path: str = "") -> str | None:
    """Resolve one ``using`` directive through the namespace index.

    Args:
        index: Repository index.
        raw: Parsed directive.
        path: Importing file (the nearest declaring file in its solution wins).

    Returns:
        A declaring file, or ``None`` (framework or third-party namespace).
    """
    found = index.cs_namespaces.get(raw.target)
    if found is None and raw.kind != "using" and "." in raw.target:
        found = index.cs_namespaces.get(raw.target.rsplit(".", 1)[0])
    scope = next((d for d in ancestor_dirs(path) if d in index.cs_scopes), None)
    if scope is not None:
        # Namespaces are global only within one solution; side-by-side copies of a
        # solution must not resolve into each other.
        found = tuple(f for f in found or () if under(f, scope))
    return nearest(path, found or ())


def solution_dirs(files: Iterable[str]) -> frozenset[str]:
    """Find directories holding a Visual Studio solution file.

    Args:
        files: Listed paths.

    Returns:
        Directories of ``*.sln``/``*.slnx`` files.
    """
    return frozenset(parent_dir(f) for f in files if f.lower().endswith((".sln", ".slnx")))


def resolve_file(path: str, parsed: ParsedFile, index: RepoIndex) -> tuple[ImportEdge, ...]:
    """Resolve one C# file's directives.

    Args:
        path: Importing file.
        parsed: Its parsed directives.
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


def _segments(root: str) -> tuple[str, ...]:
    """Split a root path into namespace-like segments (dots inside folder names split too).

    Args:
        root: Module root directory.

    Returns:
        Segments in order.
    """
    return tuple(seg for part in root.split("/") for seg in part.split(".") if seg)


def _find(haystack: tuple[str, ...], needle: tuple[str, ...]) -> int:
    """Find a contiguous run of segments.

    Args:
        haystack: Namespace segments.
        needle: Segments to find.

    Returns:
        Start index (>= 1, so the product prefix never matches alone), or -1.
    """
    size = len(needle)
    return next(
        (i for i in range(1, len(haystack) - size + 1) if haystack[i : i + size] == needle), -1
    )


def guess(path: str, raw: RawImport, roots: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """Guess the folder a namespace lives in from module roots alone (hook mode).

    The longest tail of a root's folder names found inside the namespace (after its
    first segment) anchors the namespace on that root; the remaining segments become
    sub-folders, matching the usual "namespace follows folders" convention.

    Args:
        path: Importing file (unused; namespaces are global).
        raw: Parsed directive.
        roots: Literal module root directories.

    Returns:
        ``(namespace, candidate files)``.
    """
    del path
    segs = tuple(raw.target.split("."))
    best: tuple[int, str, tuple[str, ...]] | None = None
    for root in roots:
        parts = _segments(root)
        for size in range(len(parts), 0, -1):
            start = _find(segs, parts[-size:])
            if start >= 0:
                if best is None or size > best[0]:
                    best = (size, root, segs[start + size :])
                break
    if best is None:
        return raw.target, ()
    base = "/".join((best[1], *best[2]))
    return raw.target, (f"{base}/{segs[-1]}.cs",)


def parse_project(path: str, text: str) -> ParsedFile:
    """Parse ``<ProjectReference Include="…">`` items of an MSBuild project file.

    Args:
        path: Repository-relative path (unused; part of the strategy protocol).
        text: File content.

    Returns:
        One ``project-reference`` import per item (none for DTD/entity documents).
    """
    del path
    if "ProjectReference" not in text or _DANGEROUS_XML.search(text):
        return EMPTY_PARSE
    try:
        root = ET.fromstring(text)  # noqa: S314 - DTDs and entities are rejected above
        includes = [
            el.attrib["Include"]
            for el in root.iter()
            if isinstance(el.tag, str)
            and el.tag.rsplit("}", 1)[-1] == "ProjectReference"
            and "Include" in el.attrib
        ]
    except (ET.ParseError, ValueError):
        includes = [m.group(1) for m in _REFERENCE.finditer(text)]
    line_of = line_finder(text)
    imports, cursor = [], 0
    for include in includes:
        at = text.find(include, cursor)
        cursor = at + 1 if at >= 0 else cursor
        imports.append(RawImport(include, line_of(max(at, 0)), "project-reference"))
    return ParsedFile(tuple(imports))


def _project_path(path: str, include: str) -> str | None:
    """Turn an ``Include`` value into a repository path.

    Args:
        path: Project file containing the reference.
        include: ``Include`` attribute as written.

    Returns:
        Repository-relative path, or ``None`` for unresolvable properties or wildcards.
    """
    value = include
    for prop in _DIR_PROPERTIES:
        value = value.replace(prop, "")
    if "$(" in value or "*" in value or "?" in value:
        return None
    return join_inside(parent_dir(path), value.lstrip("\\/") if value != include else value)


def resolve_project_file(path: str, parsed: ParsedFile, index: RepoIndex) -> tuple[ImportEdge, ...]:
    """Resolve one project file's references.

    Args:
        path: Project file.
        parsed: Its parsed references.
        index: Repository index.

    Returns:
        Edges in document order.
    """
    edges = []
    for raw in parsed.imports:
        target = _project_path(path, raw.target)
        resolved = target if target is not None and target in index.files else None
        edges.append(ImportEdge(path, raw.target, raw.line, raw.kind, resolved))
    return tuple(dict.fromkeys(edges))


def guess_project(path: str, raw: RawImport, roots: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """Resolve a project reference without a listing (hook mode).

    Args:
        path: Project file.
        raw: Parsed reference.
        roots: Literal module roots (unused).

    Returns:
        ``(include, candidate files)``.
    """
    del roots
    target = _project_path(path, raw.target)
    return raw.target, (() if target is None else (target,))
