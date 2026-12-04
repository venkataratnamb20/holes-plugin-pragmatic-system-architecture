"""TypeScript/JavaScript import strategy: precompiled regexes plus tsconfig/workspace resolution.

Recognised statements (edge ``kind`` in brackets): ``import … from "x"`` and
``import "x"`` [``import``], ``export … from "x"`` [``export``], ``require("x")``
[``require``] and ``import("x")`` [``dynamic-import``]. Matches on ``//``/``*`` comment
lines are ignored. Quantifiers are bounded so adversarial input stays linear.

Specifiers resolve, in order, as: relative paths (``./``, ``../``; extension, ``index`` and
``.js``-to-``.ts`` probing), ``compilerOptions.paths`` aliases and ``baseUrl`` of the
nearest ``tsconfig.json``/``jsconfig.json`` (relative ``extends`` chains followed), and
workspace packages by ``package.json`` ``name`` (entry fields, with ``dist/``→``src/``
mapping because build output is never in the snapshot). Anything else is third-party.

Examples:
    >>> [(i.target, i.kind) for i in parse("a.ts", 'import { x } from "./b";').imports]
    [('./b', 'import')]
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping
from types import MappingProxyType

from pragmatic_arch.core.facts import ImportEdge
from pragmatic_arch.lang.imports.resolve import (
    EMPTY_PARSE,
    PackageEntry,
    ParsedFile,
    RawImport,
    RepoIndex,
    TsPaths,
    ancestor_dirs,
    is_comment_prefix,
    join_inside,
    line_finder,
    parent_dir,
)

LANGUAGES: frozenset[str] = frozenset({"typescript", "javascript"})
EXTENSIONS: tuple[str, ...] = (
    ".ts",
    ".tsx",
    ".d.ts",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".mts",
    ".cts",
)
"""Suffixes probed for extension-less specifiers (TypeScript first)."""

_NEEDLES = ("import", "require", "export")
_STATIC = re.compile(
    r"\b(import|export)\b(?:[ \t]+type\b)?\s*(?:[\w*${}\s,]{0,400}?\bfrom\s*)?"
    r"([\"'])([^\"'\n]{1,300})\2"
)
_REQUIRE = re.compile(r"\brequire\s*\(\s*([\"'])([^\"'\n]{1,300})\1\s*\)")
_DYNAMIC = re.compile(r"\bimport\s*\(\s*([\"'])([^\"'\n]{1,300})\1")
_GUESS_EXTENSIONS = (".ts", ".tsx", ".js")
"""Hook-time suffixes: enough to tell the module and whether an ``index`` barrel is meant."""
_JS_TO_TS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
)
_BUILD_DIRS = ("dist/", "lib/", "build/", "out/")
_ENTRY_FIELDS = ("source", "types", "typings", "module", "main")
_CONFIG_NAMES = ("tsconfig.json", "jsconfig.json")
_MAX_EXTENDS = 8


def parse(path: str, text: str) -> ParsedFile:
    """Parse one TypeScript/JavaScript file's module specifiers.

    Args:
        path: Repository-relative path (unused; part of the strategy protocol).
        text: File content.

    Returns:
        Imports in offset order.
    """
    del path
    if not any(needle in text for needle in _NEEDLES):
        return EMPTY_PARSE
    line_of = line_finder(text)
    found: list[tuple[int, RawImport]] = []
    for match in _STATIC.finditer(text):
        if not is_comment_prefix(text, match.start()):
            raw = RawImport(match.group(3), line_of(match.start()), match.group(1))
            found.append((match.start(), raw))
    for pattern, kind in ((_REQUIRE, "require"), (_DYNAMIC, "dynamic-import")):
        for match in pattern.finditer(text):
            if not is_comment_prefix(text, match.start()):
                found.append(
                    (match.start(), RawImport(match.group(2), line_of(match.start()), kind))
                )
    return ParsedFile(tuple(raw for _, raw in sorted(found, key=lambda item: item[0])))


def _strip_comments(text: str) -> str:
    """Remove ``//`` and ``/* */`` comments outside JSON strings.

    Args:
        text: JSON-with-comments text.

    Returns:
        Text without comments.
    """
    out: list[str] = []
    i, size, in_string = 0, len(text), False
    while i < size:
        char = text[i]
        if in_string:
            out.append(char)
            if char == "\\" and i + 1 < size:
                out.append(text[i + 1])
                i += 1
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
            out.append(char)
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = size if end < 0 else end
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = size if end < 0 else end + 2
            continue
        else:
            out.append(char)
        i += 1
    return "".join(out)


_TRAILING_COMMA = re.compile(r'("(?:[^"\\]|\\.)*")|,(\s*[}\]])')


def parse_jsonc(text: str) -> object:
    r"""Parse JSON that may contain comments and trailing commas (tsconfig style).

    Args:
        text: File content.

    Returns:
        The decoded value, or ``None`` when it is not valid even after cleaning.

    Examples:
        >>> parse_jsonc('{"a": [1,], // note\n}')
        {'a': [1]}
    """
    cleaned = _TRAILING_COMMA.sub(lambda m: m.group(1) or m.group(2), _strip_comments(text))
    try:
        return json.loads(cleaned)
    except ValueError:
        return None


def _options(path: str, read: Callable[[str], str], depth: int) -> dict[str, object]:
    """Read the resolution options of one config, merged over its ``extends`` chain.

    Args:
        path: Config file path.
        read: Snapshot reader.
        depth: Remaining ``extends`` hops.

    Returns:
        Keys ``base_url`` (str | None), ``paths`` (tuple) and ``paths_base`` (str) when set.
    """
    data = parse_jsonc(read(path))
    if not isinstance(data, dict):
        return {}
    directory = parent_dir(path)
    merged: dict[str, object] = {}
    parents = data.get("extends")
    for parent in parents if isinstance(parents, list) else [parents]:
        if isinstance(parent, str) and parent.startswith(".") and depth > 0:
            target = join_inside(directory, parent)
            if target is not None:
                name = target if target.endswith(".json") else f"{target}.json"
                merged.update(_options(name, read, depth - 1))
    compiler = data.get("compilerOptions")
    if isinstance(compiler, dict):
        base = compiler.get("baseUrl")
        if isinstance(base, str):
            merged["base_url"] = join_inside(directory, base)
        paths = compiler.get("paths")
        if isinstance(paths, dict):
            merged["paths"] = tuple(
                (str(key), tuple(t for t in value if isinstance(t, str)))
                for key, value in paths.items()
                if isinstance(value, list)
            )
            merged["paths_base"] = directory
    return merged


def _config_choice(names: Iterable[str]) -> str:
    """Pick the config that governs a directory (``tsconfig.json`` preferred).

    Args:
        names: Config file names present in one directory.

    Returns:
        The chosen name.
    """
    present = sorted(names)
    return next((n for n in _CONFIG_NAMES if n in present), present[0])


def _is_config(name: str) -> bool:
    """Tell whether a file name is a TypeScript/JavaScript project config.

    Args:
        name: Base name.

    Returns:
        ``True`` for ``tsconfig*.json`` and ``jsconfig.json``.
    """
    return name == "jsconfig.json" or (name.startswith("tsconfig") and name.endswith(".json"))


def load_ts_configs(files: Iterable[str], read: Callable[[str], str]) -> Mapping[str, TsPaths]:
    """Load the module-resolution settings of every TypeScript/JavaScript project.

    Args:
        files: Listed paths.
        read: Snapshot reader.

    Returns:
        Directory to its settings (only directories that hold a config).
    """
    by_dir: dict[str, list[str]] = {}
    for path in files:
        name = path.rsplit("/", 1)[-1]
        if _is_config(name):
            by_dir.setdefault(parent_dir(path), []).append(name)
    configs: dict[str, TsPaths] = {}
    for directory, names in sorted(by_dir.items()):
        name = _config_choice(names)
        options = _options(f"{directory}/{name}" if directory else name, read, _MAX_EXTENDS)
        base_url = options.get("base_url")
        paths = options.get("paths", ())
        base = base_url if isinstance(base_url, str) else options.get("paths_base", directory)
        configs[directory] = TsPaths(
            directory,
            base_url if isinstance(base_url, str) else None,
            paths if isinstance(paths, tuple) else (),
            base if isinstance(base, str) else directory,
        )
    return MappingProxyType(configs)


def _export_targets(value: object) -> list[str]:
    """Collect entry paths from a ``package.json`` ``exports`` value.

    Args:
        value: The ``exports`` field.

    Returns:
        Paths for the package root (``"."``) export, in declaration order.
    """
    if isinstance(value, str):
        return [value]
    if not isinstance(value, dict):
        return []
    root = value.get(".", value if not any(str(k).startswith(".") for k in value) else None)
    if isinstance(root, str):
        return [root]
    if isinstance(root, dict):
        return [v for v in root.values() if isinstance(v, str)]
    return []


def load_packages(files: Iterable[str], read: Callable[[str], str]) -> tuple[PackageEntry, ...]:
    """Index workspace packages by name.

    Args:
        files: Listed paths.
        read: Snapshot reader.

    Returns:
        Packages sorted longest name first (so ``@a/b-c`` wins over ``@a/b``).
    """
    found: list[PackageEntry] = []
    for path in files:
        if path.rsplit("/", 1)[-1] != "package.json":
            continue
        data = parse_jsonc(read(path))
        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            continue
        entries = [data[f] for f in _ENTRY_FIELDS if isinstance(data.get(f), str)]
        entries.extend(_export_targets(data.get("exports")))
        found.append(PackageEntry(data["name"], parent_dir(path), tuple(dict.fromkeys(entries))))
    return tuple(sorted(found, key=lambda p: (-len(p.name), p.name, p.directory)))


def _variants(base: str) -> tuple[str, ...]:
    """Candidate files for a specifier path without probing.

    Args:
        base: Repository-relative path as written (``""`` is the root).

    Returns:
        The path itself, suffixed variants, ``index`` files and ``.js``→``.ts`` swaps.
    """
    index = f"{base}/index" if base else "index"
    out = [base] if base else []
    out.extend(base + ext for ext in EXTENSIONS if base)
    out.extend(index + ext for ext in EXTENSIONS)
    for js, swaps in _JS_TO_TS.items():
        if base.endswith(js):
            out.extend(base[: -len(js)] + ts for ts in swaps)
    return tuple(out)


def _probe(index: RepoIndex, base: str | None) -> str | None:
    """Return the first listed file a specifier path can mean.

    Args:
        index: Repository index.
        base: Repository-relative path, or ``None``.

    Returns:
        A listed file, or ``None``.
    """
    return None if base is None else index.first(_variants(base))


def _is_relative(spec: str) -> bool:
    """Tell whether a specifier is a relative path.

    Args:
        spec: Module specifier.

    Returns:
        ``True`` for ``.``, ``..``, ``./x`` and ``../x``.
    """
    return spec in (".", "..") or spec.startswith(("./", "../"))


def _nearest_config(index: RepoIndex, path: str) -> TsPaths | None:
    """Find the TypeScript settings governing a file.

    Args:
        index: Repository index.
        path: Source file.

    Returns:
        The nearest enclosing config, or ``None``.
    """
    return next((index.ts_configs[d] for d in ancestor_dirs(path) if d in index.ts_configs), None)


def _alias(config: TsPaths, spec: str) -> tuple[str, ...]:
    """Expand a specifier through ``compilerOptions.paths`` (most specific pattern wins).

    Args:
        config: TypeScript settings.
        spec: Module specifier.

    Returns:
        Candidate paths (repository-relative), best pattern first.
    """
    best: tuple[int, tuple[str, ...], str] | None = None
    for pattern, targets in config.paths:
        if "*" not in pattern:
            score, captured = (10_000, "") if spec == pattern else (-1, "")
        else:
            prefix, _, suffix = pattern.partition("*")
            fits = spec.startswith(prefix) and spec.endswith(suffix)
            fits = fits and len(spec) >= len(prefix) + len(suffix)
            score = len(prefix) if fits else -1
            captured = spec[len(prefix) : len(spec) - len(suffix)] if fits else ""
        if score >= 0 and (best is None or score > best[0]):
            best = (score, targets, captured)
    if best is None:
        return ()
    joined = (join_inside(config.paths_base, t.replace("*", best[2])) for t in best[1])
    return tuple(j for j in joined if j is not None)


def _entry_candidates(entry: str) -> tuple[str, ...]:
    """Map a ``package.json`` entry to source candidates (build output is never listed).

    Args:
        entry: Entry path relative to the package directory.

    Returns:
        The entry plus ``src/`` variants without build suffixes.
    """
    clean = entry.removeprefix("./")
    out = [clean]
    for build in _BUILD_DIRS:
        if clean.startswith(build):
            stem = clean[len(build) :]
            for suffix in (".d.ts", ".js", ".mjs", ".cjs"):
                stem = stem.removesuffix(suffix)
            out.append(f"src/{stem}")
    return tuple(out)


def _package(index: RepoIndex, spec: str) -> str | None:
    """Resolve a workspace package specifier (``@scope/pkg`` or ``@scope/pkg/sub``).

    Args:
        index: Repository index.
        spec: Module specifier.

    Returns:
        A listed file, or ``None``.
    """
    for package in index.packages:
        if spec != package.name and not spec.startswith(package.name + "/"):
            continue
        sub = spec[len(package.name) + 1 :]
        directory = package.directory
        if sub:
            return _probe(index, join_inside(directory, sub)) or _probe(
                index, join_inside(directory, f"src/{sub}")
            )
        entries = [c for e in package.entries for c in _entry_candidates(e)]
        for candidate in (*entries, "src/index", "index", "lib/index"):
            found = _probe(index, join_inside(directory, candidate) if directory else candidate)
            if found is not None:
                return found
        return None
    return None


def resolve(index: RepoIndex, path: str, spec: str) -> str | None:
    """Resolve one specifier from one file.

    Args:
        index: Repository index.
        path: Importing file.
        spec: Module specifier as written.

    Returns:
        A listed file, or ``None`` (third-party or missing).
    """
    if _is_relative(spec):
        return _probe(index, join_inside(parent_dir(path), spec))
    config = _nearest_config(index, path)
    if config is not None:
        for candidate in _alias(config, spec):
            found = _probe(index, candidate)
            if found is not None:
                return found
        if config.base_url is not None:
            found = _probe(index, join_inside(config.base_url, spec))
            if found is not None:
                return found
    return _package(index, spec)


def resolve_file(path: str, parsed: ParsedFile, index: RepoIndex) -> tuple[ImportEdge, ...]:
    """Resolve one file's specifiers.

    Args:
        path: Importing file.
        parsed: Its parsed imports.
        index: Repository index.

    Returns:
        Edges in source order.
    """
    return tuple(
        dict.fromkeys(
            ImportEdge(path, raw.target, raw.line, raw.kind, resolve(index, path, raw.target))
            for raw in parsed.imports
        )
    )


def guess(path: str, raw: RawImport, roots: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """Guess the files a relative specifier may mean (hook mode, no listing).

    Only a few suffixes are tried: every variant of one specifier lies in the same
    folder, so they agree on the module; ``index`` files decide whether a barrel is meant.

    Args:
        path: Importing file.
        raw: Parsed import.
        roots: Literal module roots (unused: aliases need the repository listing).

    Returns:
        ``(specifier, candidate files)``; bare specifiers yield no candidates.
    """
    del roots
    if not _is_relative(raw.target):
        return raw.target, ()
    base = join_inside(parent_dir(path), raw.target)
    if base is None:
        return raw.target, ()
    index = f"{base}/index" if base else "index"
    variants = [base] if base else []
    variants += [base + ext for ext in _GUESS_EXTENSIONS if base]
    variants += [index + ext for ext in _GUESS_EXTENSIONS]
    return raw.target, tuple(variants)
