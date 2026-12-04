r"""Import extraction: one parser Strategy per language behind a data-driven Registry.

:func:`extract_all` is the facts entry point (``LazyFacts.imports()``): it parses every
supported file once, builds a :class:`~pragmatic_arch.lang.imports.resolve.RepoIndex`
(Python roots, tsconfig aliases, workspace packages, Java packages, C# namespaces) and
resolves every import to a repository file where possible. :func:`guess_file` is the
hook-time variant: no repository listing, only module roots, and every import comes back
with *candidate* files.

=============  ==========================  ==================================================
strategy       files                       edge kinds
=============  ==========================  ==================================================
``python``     ``*.py``                    import, from, relative, type-only, dynamic, private
``typescript`` ``*.ts|tsx|js|jsx|mjs|cjs``  import, export, require, dynamic-import
``java``       ``*.java``, ``*.kt``        import, static-import
``csharp``     ``*.cs``                    using, using-static, using-alias
``msbuild``    ``*.csproj|fsproj|vbproj``  project-reference
=============  ==========================  ==================================================

Adding a language means adding one :class:`Strategy` to :data:`STRATEGIES` (open/closed).
A strategy that fails on one file never affects the others (that file just has no edges).

Examples:
    >>> from pragmatic_arch.core.fs import snapshot_from_texts
    >>> snap = snapshot_from_texts({"app/a.py": "from app import b\n", "app/b.py": ""})
    >>> [(e.target, e.resolved) for e in extract_all(snap)["app/a.py"]]
    [('app.b', 'app/b.py')]
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from pragmatic_arch.core.facts import ImportEdge
from pragmatic_arch.core.fs import RepoSnapshot, SourceFile, detect_language
from pragmatic_arch.lang.imports import csharp, java, python, typescript
from pragmatic_arch.lang.imports.resolve import ParsedFile, RawImport, RepoIndex

Parser = Callable[[str, str], ParsedFile]
FileResolver = Callable[[str, ParsedFile, RepoIndex], tuple[ImportEdge, ...]]
Guesser = Callable[[str, RawImport, tuple[str, ...]], tuple[str, tuple[str, ...]]]


@dataclass(frozen=True)
class Strategy:
    """One language's import parser and resolvers.

    Attributes:
        name: Strategy name.
        languages: ``detect_language`` values handled.
        suffixes: File suffixes handled regardless of language (project files).
        parse: ``(path, text) -> ParsedFile``; must never raise on any text.
        resolve_file: Full-repository resolution.
        guess: Hook-time resolution from module roots.
    """

    name: str
    languages: frozenset[str]
    suffixes: tuple[str, ...]
    parse: Parser
    resolve_file: FileResolver
    guess: Guesser

    def accepts(self, path: str, language: str) -> bool:
        """Tell whether this strategy handles a file.

        Args:
            path: Repository-relative path.
            language: Its detected language.

        Returns:
            ``True`` when the language or suffix matches.
        """
        return language in self.languages or path.lower().endswith(self.suffixes)


STRATEGIES: tuple[Strategy, ...] = (
    Strategy("python", python.LANGUAGES, (), python.parse, python.resolve_file, python.guess),
    Strategy(
        "typescript",
        typescript.LANGUAGES,
        (),
        typescript.parse,
        typescript.resolve_file,
        typescript.guess,
    ),
    Strategy("java", java.LANGUAGES, (), java.parse, java.resolve_file, java.guess),
    Strategy("csharp", csharp.LANGUAGES, (), csharp.parse, csharp.resolve_file, csharp.guess),
    Strategy(
        "msbuild",
        frozenset(),
        csharp.PROJECT_SUFFIXES,
        csharp.parse_project,
        csharp.resolve_project_file,
        csharp.guess_project,
    ),
)
"""The registry, in the order strategies are tried."""


def strategy_for(
    path: str, language: str | None = None, strategies: Iterable[Strategy] = STRATEGIES
) -> Strategy | None:
    """Pick the strategy for a file.

    Args:
        path: Repository-relative path.
        language: Detected language (computed from the path when omitted).
        strategies: Registry to search.

    Returns:
        The first accepting strategy, or ``None``.
    """
    lang = detect_language(path) if language is None else language
    return next((s for s in strategies if s.accepts(path, lang)), None)


def _safe_parse(strategy: Strategy, path: str, text: str) -> ParsedFile | None:
    """Run a parser, isolating its failures.

    Args:
        strategy: Strategy.
        path: File.
        text: Content.

    Returns:
        The parse, or ``None`` when the parser raised.
    """
    try:
        return strategy.parse(path, text)
    except Exception:  # one unparseable file must not cost the whole repository's edges
        return None


def build_index(snap: RepoSnapshot, parsed: Mapping[str, tuple[Strategy, ParsedFile]]) -> RepoIndex:
    """Build the resolution index from the listing and the parsed declarations.

    Args:
        snap: Repository snapshot.
        parsed: Parsed files with their strategies.

    Returns:
        The index.
    """
    files = snap.paths
    names = {strategy.name for strategy, _ in parsed.values()}
    java_decl = [(p, d) for p, (s, f) in parsed.items() if s.name == "java" for d in f.declares]
    cs_decl = [(p, d) for p, (s, f) in parsed.items() if s.name == "csharp" for d in f.declares]
    java_types, java_packages = java.build_indexes(java_decl)
    has_ts = "typescript" in names
    return RepoIndex(
        files=files,
        python_roots=python.source_roots(files),
        ts_configs=typescript.load_ts_configs(files, snap.read) if has_ts else MappingProxyType({}),
        packages=typescript.load_packages(files, snap.read) if has_ts else (),
        java_types=java_types,
        java_packages=java_packages,
        cs_namespaces=csharp.build_index(cs_decl),
        cs_scopes=csharp.solution_dirs(files) if cs_decl else frozenset(),
    )


def parse_files(
    snap: RepoSnapshot, files: Iterable[SourceFile], strategies: Iterable[Strategy] = STRATEGIES
) -> dict[str, tuple[Strategy, ParsedFile]]:
    """Parse every supported file once.

    Args:
        snap: Snapshot to read from.
        files: Files to consider.
        strategies: Registry.

    Returns:
        Path to ``(strategy, parse)`` for files a strategy accepted and parsed.
    """
    registry = tuple(strategies)
    out: dict[str, tuple[Strategy, ParsedFile]] = {}
    for entry in files:
        strategy = strategy_for(entry.path, entry.language, registry)
        if strategy is None:
            continue
        result = _safe_parse(strategy, entry.path, snap.read(entry.path))
        if result is not None:
            out[entry.path] = (strategy, result)
    return out


def extract_all(
    snap: RepoSnapshot, strategies: Iterable[Strategy] = STRATEGIES
) -> Mapping[str, tuple[ImportEdge, ...]]:
    """Extract and resolve the import edges of every supported file.

    Args:
        snap: Repository snapshot.
        strategies: Registry (injectable for tests).

    Returns:
        Read-only mapping from source path (sorted) to its edges in source order; files
        without imports are omitted. ``resolved`` is always a listed snapshot path.
    """
    parsed = parse_files(snap, snap.files, strategies)
    index = build_index(snap, parsed)
    edges: dict[str, tuple[ImportEdge, ...]] = {}
    for path in sorted(parsed):
        strategy, result = parsed[path]
        if result.imports:
            edges[path] = strategy.resolve_file(path, result, index)
    return MappingProxyType(edges)


@dataclass(frozen=True)
class GuessedImport:
    """A hook-time import with the files it may refer to.

    Attributes:
        target: Import as written.
        line: 1-based line.
        kind: Edge kind.
        candidates: Repository paths it may resolve to (empty when unknown).
    """

    target: str
    line: int
    kind: str
    candidates: tuple[str, ...]


def guess_file(path: str, text: str, roots: tuple[str, ...]) -> tuple[GuessedImport, ...]:
    """Parse one file and guess its imports' files from module roots (no listing).

    Args:
        path: Repository-relative path of the file.
        text: Its content.
        roots: Literal module root directories.

    Returns:
        One entry per import, in source order (empty for unsupported languages).
    """
    strategy = strategy_for(path)
    if strategy is None:
        return ()
    result = _safe_parse(strategy, path, text)
    if result is None:
        return ()
    out = []
    for raw in result.imports:
        target, candidates = strategy.guess(path, raw, roots)
        out.append(GuessedImport(target, raw.line, raw.kind, candidates))
    return tuple(out)
