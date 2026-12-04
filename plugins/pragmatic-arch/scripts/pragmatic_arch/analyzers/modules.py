"""``modules`` analyzer: module boundaries, dependency cycles and structure (Book Steps 2, 4, 7).

Inputs come from the shared facts (``ctx.facts.module_map()`` and ``ctx.facts.imports()``,
see :mod:`pragmatic_arch.lang`), so module names match every other analyzer.

Rules:

* ``MOD-INTERNAL-IMPORT`` (boundary-violation): a module imports another module's
  non-public path, or uses another module's private (``_underscore``) Python name.
* ``MOD-CYCLE`` (cyclic-dependency): modules that depend on each other. One finding per
  mutually dependent pair, or one per tangle without such a pair; anchored on the edge with
  the fewest import statements (the cheapest one to invert); the message names the size
  of the strongly connected component ("in a cycle among N modules"). Without any module,
  Python top-level units (``app.py``, ``billing.py``, packages) are checked instead.
* ``MOD-UNDECLARED-DEP`` (undeclared-dependency): an edge outside ``allowed_deps``.
* ``MOD-SELF-HTTP`` (sync-call-chain): module code calling the application's own HTTP
  endpoints (``localhost`` URLs or ``SELF_URL``/``APP_URL`` style settings). ``localhost``
  alone is ignored when two or more modules ship their own Dockerfile (separate processes).
* ``MOD-GOD-MODULE`` (god-module, plugin default): one module holds more than
  ``god_module_share`` of the production lines of three or more modules. Not reported
  when the deadline cut the line count short (uncounted modules would read as empty).
* ``MOD-TECHNICAL-LAYER-ROOT`` (tech-debt): folders organised by technical layer
  (controllers/services/repositories) instead of business modules.
* ``MOD-DOMAIN-IN-BUILDING-BLOCKS`` (boundary-violation): types named after a module's
  domain inside ``shared``/``common``/``BuildingBlocks``. The rule covers in-process
  building blocks. A separately versioned package (its own manifest with a version) that
  two or more deployables import is the book's stage-3 building-blocks package. The
  ``deployment`` analyzer reports domain types there as distributed-monolith coupling, so
  this rule leaves those files alone. The deployables come from ``ctx.results["deployment"]``.

Test files never produce boundary, dependency or cycle findings (tests legitimately reach
into internals). :func:`check_file` is the single-file variant used by the post-write hook.

Examples:
    >>> ANALYZER.name, ANALYZER.steps
    ('modules', (2, 4, 7))
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.facts import ImportEdge, ModuleMap
from pragmatic_arch.core.fs import RepoSnapshot, detect_language
from pragmatic_arch.core.globs import compile_glob, literal_prefix, match_any, normalise
from pragmatic_arch.core.graph import Graph, cycles, strongly_connected_components
from pragmatic_arch.core.metrics import ModulesMetrics, ModuleStats
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.core.textutil import tokens
from pragmatic_arch.lang.discovery import (
    building_block_dirs,
    directory_view,
    is_test_path,
    layered_dirs,
    module_roots,
)
from pragmatic_arch.lang.imports import guess_file
from pragmatic_arch.lang.imports.resolve import (
    CODE_LANGUAGES,
    is_comment_prefix,
    line_finder,
    under,
)

NAME = "modules"
GOD_SHARE = "god_module_share"
GOD_MIN_MODULES = "god_module_min_modules"
THRESHOLDS: Mapping[str, float] = MappingProxyType({GOD_SHARE: 0.4, GOD_MIN_MODULES: 3})

_FACADE_REMEDY = (
    "Call the other module only through its public facade (api.py, index.ts, the base "
    "package or a Contracts/IntegrationEvents project) or react to its published events, "
    "and guard the rule with an architecture test (import-linter, dependency-cruiser, "
    "ArchUnit/Spring Modulith, NetArchTest)."
)

INTERNAL_IMPORT = Rule(
    "MOD-INTERNAL-IMPORT",
    "boundary-violation",
    Severity.MEDIUM,
    4,
    "A module reaches into another module's internals.",
    "Book Step 4: modules hide their internals. " + _FACADE_REMEDY,
    needles=("import", "using", "require", "Reference"),
)
CYCLE = Rule(
    "MOD-CYCLE",
    "cyclic-dependency",
    Severity.MEDIUM,
    7,
    "Modules depend on each other in a cycle.",
    "Invert the weakest edge: publish an event the other module subscribes to, move the "
    "shared concept behind one module's facade, or merge the two modules if they always "
    "change together (Book Steps 4 and 7).",
    added=True,  # 04a pitfall 5: cycle detection is a plugin operationalisation
)
UNDECLARED_DEP = Rule(
    "MOD-UNDECLARED-DEP",
    "undeclared-dependency",
    Severity.MEDIUM,
    4,
    "A module depends on a module outside its declared allowed_deps.",
    "Either route the call through an allowed module or an event, or record the new "
    "dependency (and why) in allowed_deps and an ADR, so the module map stays the agreed "
    "boundary model (Book Steps 2 and 4).",
)
SELF_HTTP = Rule(
    "MOD-SELF-HTTP",
    "sync-call-chain",
    Severity.HIGH,
    4,
    "Module code calls the application's own HTTP endpoints.",
    "Book Step 4: modules in one process never talk over HTTP; it adds network failures "
    "and latency for nothing. Call the target module's in-process facade or publish an "
    "event instead.",
    confidence="medium",
    needles=("localhost", "127.0.0.1", "0.0.0.0", "::1", "_url", "baseurl", "base-url", "selfurl"),  # noqa: S104
)
GOD_MODULE = Rule(
    "MOD-GOD-MODULE",
    "god-module",
    Severity.LOW,
    7,
    "One module holds most of the code base.",
    "Check whether the module hides several bounded contexts or processes; split it along "
    "the business boundaries found in Step 2, one module at a time (Book Step 7).",
    confidence="medium",
    added=True,
)
TECHNICAL_LAYER_ROOT = Rule(
    "MOD-TECHNICAL-LAYER-ROOT",
    "tech-debt",
    Severity.LOW,
    7,
    "Code is organised by technical layer instead of business modules.",
    "Book Step 7: group code by business module (one per bounded context) with process "
    "slices inside, so a feature changes one folder instead of every layer.",
    confidence="medium",
)
DOMAIN_IN_BUILDING_BLOCKS = Rule(
    "MOD-DOMAIN-IN-BUILDING-BLOCKS",
    "boundary-violation",
    Severity.LOW,
    7,
    "Shared building blocks contain a module's domain concepts.",
    "Book Step 7: building blocks hold technical mechanisms only; move domain types and "
    "rules to the module that owns them and share them through its facade or events.",
    confidence="medium",
)

RULES: tuple[Rule, ...] = (
    INTERNAL_IMPORT,
    CYCLE,
    UNDECLARED_DEP,
    SELF_HTTP,
    GOD_MODULE,
    TECHNICAL_LAYER_ROOT,
    DOMAIN_IN_BUILDING_BLOCKS,
)

_HTTP_CLIENT = re.compile(
    r"requests\.(?:get|post|put|patch|delete|head|request)\s*\(|\bhttpx\.|\baiohttp\b"
    r"|\burlopen\s*\(|\bfetch\s*\(|\baxios\b|\bHttpClient\b|\bRestTemplate\b|\bWebClient\b"
    r"|\bRestClient\b|@FeignClient|\b(?:Get|Post|Put|Patch|Delete|Send)\w{0,12}Async\s*\("
    r"|\bBaseAddress\b|\bhttp\.(?:get|post|request)\s*\("
)
_SELF_LITERAL = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])\b", re.I)
_SELF_NAME = re.compile(
    r"\b(?:SELF|OWN|THIS_APP|APP|APPLICATION)_(?:BASE_)?URL\b|\bself_?(?:base_?)?url\b"
    r"|\bapp\.base-url\b|\bappBaseUrl\b",
    re.IGNORECASE,
)
_HTTP_LANGUAGES = frozenset({"python", "typescript", "javascript", "java", "kotlin", "csharp"})
_DECLARATION = re.compile(
    r"\b(?:class|interface|record|struct|enum|type)[ \t]+([A-Z][A-Za-z0-9_]{0,80})"
)
_DOCKERFILE = re.compile(r"(?:^|/)(?:Dockerfile|Containerfile)[^/]*$")
_CSPROJ = ".csproj"
_VERSIONED: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {
        "package.json": re.compile(r'"version"\s*:\s*"[^"]+"'),
        # ``[ \t]*``, not ``\s*``: ``^\s*`` spans newlines and is quadratic on blank lines.
        "pyproject.toml": re.compile(r"(?m)^[ \t]*version[ \t]*=[ \t]*[\"']"),
        "setup.cfg": re.compile(r"(?m)^[ \t]*version[ \t]*=[ \t]*\S"),
        "setup.py": re.compile(r"\bversion\s*=\s*[\"']"),
        "cargo.toml": re.compile(r"(?m)^[ \t]*version[ \t]*=[ \t]*\""),
        "pom.xml": re.compile(r"<version>\s*[^<\s]+\s*</version>"),
        # Go modules are versioned by tags; a go.mod makes the folder its own module.
        "go.mod": re.compile(r"(?m)^[ \t]*module[ \t]+\S"),
        _CSPROJ: re.compile(r"<(PackageVersion|Version)>\s*[^<\s]+\s*</\1>"),
    }
)
"""Manifest file name (lowercase; ``.csproj`` by suffix) → pattern of a declared version."""
_GENERIC_UNIT_WORDS = frozenset({"api", "app", "server", "service", "svc"})

TextOf = Callable[[str], str]
"""Reads a repository file's text (snapshot reader or the hook's in-memory text)."""

LineOf = Callable[[str, int], str]
"""Returns one raw line of a file (``""`` when out of range); evidence is built from it."""


def line_reader(text_of: TextOf) -> LineOf:
    """Wrap a text reader so each file is split into lines at most once.

    Args:
        text_of: File reader.

    Returns:
        ``(path, 1-based line) -> line text``; ``Rule.at`` redacts and truncates it.
    """
    cache: dict[str, list[str]] = {}

    def line_of(path: str, line: int) -> str:
        """Return one line of a file.

        Args:
            path: File path.
            line: 1-based line.

        Returns:
            The line, or ``""`` when out of range.
        """
        lines = cache.get(path)
        if lines is None:
            lines = cache[path] = text_of(path).splitlines()
        return lines[line - 1] if 1 <= line <= len(lines) else ""

    return line_of


@dataclass(frozen=True)
class Site:
    """One import statement crossing a module (or unit) boundary.

    Attributes:
        source: Importing file.
        line: Line of the statement.
        owner: Module of the importing file.
        target: Module of the imported file.
        resolved: Imported file (or a hook-time candidate).
        kind: Edge kind.
        name: Imported target as written.
        public: Whether the imported path is part of the target's public API.
        event: Whether the imported path is the target's published-event contract.
    """

    source: str
    line: int
    owner: str
    target: str
    resolved: str
    kind: str
    name: str
    public: bool = True
    event: bool = False


EVENT_CONTRACTS: tuple[str, ...] = (
    "events.py",
    "events.ts",
    "events/**",
    "integration_events/**",
    "**/IntegrationEvents/**",
    "**/*.IntegrationEvents/**",
)
"""Published-event contract paths (anchored at the module root).

Subscribing to another module's published events is the loose coupling the book
recommends (Step 4), so event-contract edges count as dependencies but never close a
cycle on their own.
"""


def is_event_contract(modules: ModuleMap, path: str) -> bool:
    """Tell whether a path is a module's published-event contract.

    Args:
        modules: Module map.
        path: Repository-relative path.

    Returns:
        ``True`` when the path matches :data:`EVENT_CONTRACTS` below its module root.
    """
    found = modules.locate(path)
    if found is None:
        return False
    root = found[1]
    inner = path[len(root) + 1 :] if root and path.startswith(root + "/") else path
    return match_any(inner, EVENT_CONTRACTS, anchored=True)


def public_checker(modules: ModuleMap) -> Callable[[str], bool]:
    """Precompile each module's public globs into one regex (same answers as ``is_public``).

    ``ModuleMap.is_public`` tries every glob in turn; hooks check dozens of candidate
    files per import, so the globs are joined into a single alternation per module.

    Args:
        modules: Module map.

    Returns:
        ``path -> bool`` equivalent to :meth:`ModuleMap.is_public`.
    """
    combined = {
        name: re.compile("|".join(f"(?:{compile_glob(g, anchored=True).pattern})" for g in globs))
        for name, globs in modules.public.items()
        if globs
    }

    def is_public(path: str) -> bool:
        """Tell whether a path is part of its module's public API.

        Args:
            path: Repository-relative path.

        Returns:
            ``True`` for public paths, unowned paths and modules without public globs.
        """
        found = modules.locate(path)
        regex = combined.get(found[0]) if found else None
        if found is None or regex is None:
            return True
        rel, root = normalise(path), found[1]
        inner = rel[len(root) + 1 :] if root and rel.startswith(root + "/") else rel
        return regex.match(inner) is not None

    return is_public


def _sites(
    owner_of: Mapping[str, str | None] | None,
    modules: ModuleMap,
    imports: Mapping[str, Iterable[ImportEdge]],
) -> list[Site]:
    """Collect boundary-crossing import sites from resolved edges (test files skipped).

    Args:
        owner_of: Unit attribution used instead of ``modules`` (fallback mode), or ``None``.
        modules: Module map.
        imports: Edges per source file.

    Returns:
        Sites sorted by source, line and target.
    """
    attribute = owner_of.get if owner_of is not None else modules.module_of
    is_public = public_checker(modules)
    found = []
    for source in sorted(imports):
        owner = attribute(source)
        if owner is None or is_test_path(source):
            continue
        for edge in imports[source]:
            target = attribute(edge.resolved) if edge.resolved else None
            if target is None or target == owner or edge.resolved is None:
                continue
            public = owner_of is not None or is_public(edge.resolved)
            event = owner_of is None and is_event_contract(modules, edge.resolved)
            site = Site(source, edge.line, owner, target, edge.resolved, edge.kind, edge.target)
            found.append(replace(site, public=public, event=event))
    return sorted(found, key=lambda s: (s.source, s.line, s.target, s.kind))


def _is_violation(site: Site) -> bool:
    """Tell whether a site breaks encapsulation.

    Args:
        site: Boundary-crossing import.

    Returns:
        ``True`` for private-name use or imports of non-public paths.
    """
    return site.kind == "private" or not site.public


def _internal_findings(sites: Iterable[Site], line_of: LineOf, noun: str) -> list[Finding]:
    """Report imports of internals (one finding per statement and target module).

    Args:
        sites: Boundary-crossing imports.
        line_of: Line reader for evidence.
        noun: ``module`` or ``unit`` (used in messages).

    Returns:
        Findings.
    """
    out: list[Finding] = []
    seen: set[tuple[str, int, str]] = set()
    for site in sites:
        if not _is_violation(site) or (site.source, site.line, site.target) in seen:
            continue
        seen.add((site.source, site.line, site.target))
        if site.kind == "private":
            private = site.name.rsplit(".", 1)[-1]
            message = (
                f"{noun.capitalize()} {site.owner} uses {site.target}'s private name "
                f"{private} ({site.resolved})."
            )
        else:
            message = (
                f"Module {site.owner} imports {site.resolved}, an internal file of module "
                f"{site.target}, instead of its public API."
            )
        out.append(
            INTERNAL_IMPORT.at(
                site.source,
                site.line,
                evidence=line_of(site.source, site.line),
                key=f"{site.owner}->{site.target}:{site.resolved}:{site.name}",
                message=message,
            )
        )
    return out


def _undeclared_findings(sites: Sequence[Site], cfg: Config, line_of: LineOf) -> list[Finding]:
    """Report edges to modules outside a declared ``allowed_deps`` (one per module pair).

    Args:
        sites: Boundary-crossing imports.
        cfg: Configuration (declared modules).
        line_of: Line reader for evidence.

    Returns:
        Findings.
    """
    out: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for site in sites:
        spec = cfg.module(site.owner)
        if spec is None or spec.allowed_deps is None or site.target in spec.allowed_deps:
            continue
        if (site.owner, site.target) in seen:
            continue
        seen.add((site.owner, site.target))
        allowed = ", ".join(sorted(spec.allowed_deps)) or "none"
        out.append(
            UNDECLARED_DEP.at(
                site.source,
                site.line,
                evidence=line_of(site.source, site.line),
                key=f"{site.owner}->{site.target}",
                message=(
                    f"Module {site.owner} depends on {site.target}, which is not in its "
                    f"allowed_deps ({allowed})."
                ),
            )
        )
    return out


def module_graph(nodes: Iterable[str], sites: Iterable[Site]) -> dict[str, frozenset[str]]:
    """Build the module dependency graph from boundary-crossing imports.

    Args:
        nodes: Every module (isolated modules stay in the graph).
        sites: Boundary-crossing imports.

    Returns:
        Adjacency mapping, sorted by module.
    """
    graph: dict[str, set[str]] = {node: set() for node in nodes}
    for site in sites:
        graph.setdefault(site.owner, set()).add(site.target)
        graph.setdefault(site.target, set())
    return {node: frozenset(targets) for node, targets in sorted(graph.items())}


def _couples(site: Site) -> bool:
    """Tell whether an import can close a dependency cycle.

    Args:
        site: Boundary-crossing import.

    Returns:
        ``False`` for published-event contracts and private-name accesses (the latter
        always come with an import statement of their own).
    """
    return not site.event and site.kind != "private"


def _edge_sites(sites: Iterable[Site]) -> dict[tuple[str, str], list[Site]]:
    """Group import statements by module edge (private accesses excluded).

    Args:
        sites: Boundary-crossing imports.

    Returns:
        ``(owner, target)`` to its statements in path/line order.
    """
    grouped: dict[tuple[str, str], list[Site]] = {}
    for site in sites:
        if site.kind != "private":
            grouped.setdefault((site.owner, site.target), []).append(site)
    return grouped


def _weakest(path: Sequence[str], edges: Mapping[tuple[str, str], list[Site]]) -> tuple[str, str]:
    """Pick the edge of a cycle with the fewest import statements (first on ties).

    Args:
        path: Cycle nodes in edge order (closing edge implied).
        edges: Statements per edge.

    Returns:
        The edge to anchor the finding on.
    """
    pairs = [(path[i], path[(i + 1) % len(path)]) for i in range(len(path))]
    counts = [len(edges[pair]) for pair in pairs]
    return pairs[counts.index(min(counts))]


def _cycle_paths(graph: Graph) -> list[tuple[tuple[str, ...], frozenset[str]]]:
    """List the cycles to report: every mutual pair, else one cycle per tangle.

    Args:
        graph: Module graph.

    Returns:
        ``(cycle nodes, strongly connected component)`` pairs, deterministic order.
    """
    # Representatives are indexed by node: components are disjoint, so each node maps to
    # at most one cycle (O(V) instead of scanning every cycle for every component).
    representative = {node: c for c in cycles(graph) if len(c) > 1 for node in c}
    out: list[tuple[tuple[str, ...], frozenset[str]]] = []
    for component in strongly_connected_components(graph):
        if len(component) < 2:
            continue
        # Mutual pairs come from the edges (O(E)), not from every member pair (O(n^2)).
        pairs = sorted(
            (a, b)
            for a in component
            for b in graph.get(a, frozenset())
            if a < b and b in component and a in graph.get(b, frozenset())
        )
        if pairs:
            out.extend((pair, component) for pair in pairs)
        else:
            out.append((representative[min(component)], component))
    return sorted(out, key=lambda item: item[0])


def _cycle_findings(
    graph: Graph, sites: Sequence[Site], line_of: LineOf, noun: str
) -> list[Finding]:
    """Report module (or unit) dependency cycles.

    Args:
        graph: Dependency graph.
        sites: Boundary-crossing imports.
        line_of: Line reader for evidence.
        noun: ``module`` or ``unit``.

    Returns:
        Findings anchored on the weakest edge of each cycle.
    """
    edges = _edge_sites(sites)
    out = []
    for path, component in _cycle_paths(graph):
        source, target = _weakest(path, edges)
        statements = edges[(source, target)]
        anchor = next((s for s in statements if not s.event), statements[0])
        chain = " -> ".join((*path, path[0]))
        message = (
            f"{noun.capitalize()}s {', '.join(path)} depend on each other ({chain}) in a "
            f"cycle among {len(component)} {noun}s; {source} -> {target} has the fewest "
            f"imports ({len(edges[(source, target)])}) and is the cheapest edge to invert."
        )
        big = len(path) > 2
        out.append(
            CYCLE.at(
                anchor.source,
                anchor.line,
                evidence=line_of(anchor.source, anchor.line),
                key="<->".join(path),
                message=message,
                severity=Severity.HIGH if big else None,
            )
        )
    return out


def self_http_lines(text: str, *, allow_localhost: bool) -> tuple[int, ...]:
    """Find lines where code calls the application's own HTTP endpoints.

    Args:
        text: Source file content.
        allow_localhost: Treat ``localhost`` URLs as self-calls (one deployable).

    Returns:
        1-based line numbers.

    Examples:
        >>> self_http_lines('r = requests.get(f"{settings.SELF_URL}/x")', allow_localhost=False)
        (1,)
    """
    low = text.lower()
    if not SELF_HTTP.might_match(low):
        return ()
    line_of = line_finder(text)
    found = []
    for match in _HTTP_CLIENT.finditer(text):
        start = text.rfind("\n", 0, match.start()) + 1
        end = text.find("\n", match.end())
        line = text[start : end if end >= 0 else len(text)]
        if is_comment_prefix(text, match.start()):
            continue
        local = allow_localhost and _SELF_LITERAL.search(line)
        if local or _SELF_NAME.search(line):
            found.append(line_of(match.start()))
    return tuple(sorted(set(found)))


def _self_http_findings(
    path: str, owner: str, text: str, *, allow_localhost: bool
) -> list[Finding]:
    """Report self HTTP calls in one module file.

    Args:
        path: File path.
        owner: Its module.
        text: Its content.
        allow_localhost: See :func:`self_http_lines`.

    Returns:
        Findings.
    """
    lines = text.splitlines()
    return [
        SELF_HTTP.at(
            path,
            line,
            evidence=lines[line - 1],
            key=owner,
            message=f"Module {owner} calls the application's own HTTP API in-process.",
        )
        for line in self_http_lines(text, allow_localhost=allow_localhost)
    ]


def check_file(rel_path: str, text: str, modules: ModuleMap, cfg: Config) -> tuple[Finding, ...]:
    """Check one edited file against the module map (post-write hook; no repository walk).

    Imports are resolved from module roots alone; an import is a violation only when
    every module file it may refer to lies in one other module and none of them is public
    (candidates outside every module, such as ``pkg/billing.py`` for ``pkg.billing``, are
    ignored).

    Args:
        rel_path: Repository-relative path of the file.
        text: Its new content.
        modules: Module map (declared, or from the last review).
        cfg: Configuration (``allowed_deps``).

    Returns:
        Boundary, undeclared-dependency and self-HTTP findings, sorted.
    """
    owner = modules.module_of(rel_path)
    if owner is None or is_test_path(rel_path):
        return ()
    sites = []
    is_public = public_checker(modules)
    for guessed in guess_file(rel_path, text, module_roots(modules)):
        owned = [(c, modules.module_of(c)) for c in guessed.candidates]
        inside = [(c, m) for c, m in owned if m is not None]
        targets = {m for _, m in inside}
        if len(targets) != 1 or owner in targets:
            continue
        target = inside[0][1]
        public = any(is_public(c) for c, _ in inside)
        resolved = inside[0][0]
        site = Site(rel_path, guessed.line, owner, target, resolved, guessed.kind, guessed.target)
        sites.append(replace(site, public=public))

    lines = text.splitlines()

    def line_of(_: str, line: int) -> str:
        """Return a line of the edited file (the only file a hook may look at).

        Returns:
            The line, or ``""`` when out of range.
        """
        return lines[line - 1] if 1 <= line <= len(lines) else ""

    findings = [
        *_internal_findings(sites, line_of, "module"),
        *_undeclared_findings(sites, cfg, line_of),
    ]
    if detect_language(rel_path) in _HTTP_LANGUAGES:
        findings.extend(_self_http_findings(rel_path, owner, text, allow_localhost=True))
    return sort_findings(findings)


def python_units(snap: RepoSnapshot) -> dict[str, str]:
    """Attribute Python files to top-level units (fallback when no module exists).

    A unit is the first path segment below the repository root (or below ``src/``): a
    package directory or a single module file named without its suffix.

    Args:
        snap: Repository snapshot.

    Returns:
        Python file path to unit name (test files excluded).
    """
    units = {}
    for entry in snap.by_language("python"):
        if is_test_path(entry.path):
            continue
        parts = entry.path.split("/")
        if parts[0] == "src" and len(parts) > 1:
            parts = parts[1:]
        units[entry.path] = parts[0].removesuffix(".py") if len(parts) == 1 else parts[0]
    return units


def _module_files(snap: RepoSnapshot, modules: ModuleMap) -> dict[str, list[str]]:
    """Attribute production code files to modules.

    Args:
        snap: Repository snapshot.
        modules: Module map.

    Returns:
        Module name to its code files (tests excluded), for every module.
    """
    files: dict[str, list[str]] = {name: [] for name in modules.modules}
    for entry in snap.files:
        if entry.language not in CODE_LANGUAGES or is_test_path(entry.path):
            continue
        owner = modules.module_of(entry.path)
        if owner is not None:
            files.setdefault(owner, []).append(entry.path)
    return files


def _loc(text: str) -> int:
    """Count non-blank lines.

    Args:
        text: File content.

    Returns:
        Number of lines holding something other than whitespace.
    """
    return sum(1 for line in text.splitlines() if line.strip())


def _root_of(modules: ModuleMap, name: str) -> str:
    """Return a module's first root directory (for module-level findings).

    Args:
        modules: Module map.
        name: Module name (it owns files, so it has at least one pattern).

    Returns:
        The literal prefix of its first pattern.
    """
    return literal_prefix(modules.modules[name][0])


def _god_findings(
    modules: ModuleMap, loc: Mapping[str, int], share: float, minimum: float
) -> list[Finding]:
    """Report modules holding more than ``share`` (and twice the even split) of the lines.

    Args:
        modules: Module map.
        loc: Lines per module.
        share: Threshold share (``god_module_share``).
        minimum: Minimum number of modules for the rule to apply.

    Returns:
        Findings at module roots.
    """
    total = sum(loc.values())
    if len(loc) < minimum or total == 0:
        return []
    # Also demand twice the even split, so three similar modules are never flagged.
    limit = max(share, 2 / len(loc))
    out = []
    for name, lines in sorted(loc.items()):
        if lines / total > limit:
            out.append(
                GOD_MODULE.at(
                    _root_of(modules, name),
                    evidence=f"{lines} of {total} lines ({lines / total:.0%})",
                    key=name,
                    message=(
                        f"Module {name} holds {lines / total:.0%} of the production code of "
                        f"{len(loc)} modules (threshold {limit:.0%})."
                    ),
                )
            )
    return out


def _layer_findings(layered: Iterable[tuple[str, tuple[str, ...]]]) -> list[Finding]:
    """Report folders organised by technical layer.

    Args:
        layered: ``(folder, layer children)`` pairs from discovery.

    Returns:
        Findings (``.`` stands for the repository root).
    """
    return [
        TECHNICAL_LAYER_ROOT.at(
            folder or ".",
            evidence=", ".join(f"{kid}/" for kid in kids),
            key=folder or ".",
            message=(
                f"{folder or 'The repository root'} is split by technical layer "
                f"({', '.join(kids)}) rather than by business module."
            ),
        )
        for folder, kids in layered
    ]


def _singular(word: str) -> str:
    """Reduce an English plural to its singular form (good enough for names).

    Args:
        word: Lowercase word.

    Returns:
        The singular form.
    """
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "shes", "ches", "xes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def noun_phrases(module_names: Iterable[str]) -> dict[tuple[str, ...], str]:
    """Turn module names into singular token phrases (``UserAccess`` → ``user access``).

    Args:
        module_names: Module names (path-like names use their last segment).

    Returns:
        Phrase to module name; phrases shorter than three characters are dropped.
    """
    phrases = {}
    for name in sorted(module_names):
        words = tuple(_singular(w) for w in tokens(name.rsplit("/", 1)[-1]))
        if len("".join(words)) >= 3:
            phrases[words] = name
    return phrases


def _matches(name: str, phrases: Mapping[tuple[str, ...], str]) -> str | None:
    """Find the module whose phrase occurs inside a declared type name.

    Args:
        name: Type name.
        phrases: Module phrases.

    Returns:
        The module name, or ``None``.
    """
    words = tuple(_singular(w) for w in tokens(name))
    for phrase, module in phrases.items():
        size = len(phrase)
        if any(words[i : i + size] == phrase for i in range(len(words) - size + 1)):
            return module
    return None


def domain_declaration(
    text: str, phrases: Mapping[tuple[str, ...], str]
) -> tuple[int, str, str] | None:
    """Find the first type declaration named after a module's domain.

    Args:
        text: Source file content.
        phrases: Module phrases from :func:`noun_phrases`.

    Returns:
        ``(line, type name, module)`` or ``None``.
    """
    if not phrases:
        return None
    for match in _DECLARATION.finditer(text):
        module = _matches(match.group(1), phrases)
        if module is not None and not is_comment_prefix(text, match.start()):
            return line_finder(text)(match.start()), match.group(1), module
    return None


def _manifest_pattern(path: str) -> re.Pattern[str] | None:
    """Return the version pattern for a package manifest path.

    Args:
        path: Repository-relative path.

    Returns:
        The pattern, or ``None`` when the file is not a known manifest.
    """
    base = path.rsplit("/", 1)[-1].lower()
    return _VERSIONED.get(_CSPROJ if base.endswith(_CSPROJ) else base)


def versioned_manifest(path: str, text: str) -> bool:
    """Tell whether a file is a package manifest that declares its own version.

    Args:
        path: Repository-relative path (the file name picks the manifest kind).
        text: File content.

    Returns:
        ``True`` for e.g. a ``package.json`` with ``"version"`` or a ``go.mod``.

    Examples:
        >>> versioned_manifest("common/package.json", '{"version": "1.0.0"}')
        True
        >>> versioned_manifest("common/README.md", "version = 1")
        False
    """
    pattern = _manifest_pattern(path)
    return pattern is not None and pattern.search(text) is not None


def unit_key(name: str) -> str:
    """Normalise a deployable or module name so the two can be matched.

    Args:
        name: Name such as ``Payments.API``, ``orders-service`` or ``services/orders``.

    Returns:
        Singular words without generic suffixes (``api``, ``service`` ...), joined.

    Examples:
        >>> unit_key("Payments.API"), unit_key("orders-service")
        ('payment', 'order')
    """
    last = name.rsplit("/", 1)[-1]
    return "".join(_singular(w) for w in tokens(last) if w not in _GENERIC_UNIT_WORDS)


def _deployable_keys(ctx: Context) -> frozenset[str]:
    """Read the deployables reported by the ``deployment`` analyzer.

    Args:
        ctx: Context (``results["deployment"]``).

    Returns:
        Their :func:`unit_key` names (empty when the analyzer did not run).
    """
    result = ctx.results.get("deployment")
    listed = result.metrics.get("deployables") if result is not None else None
    items = listed if isinstance(listed, list) else []
    names = (d.get("name") for d in items if isinstance(d, Mapping))
    return frozenset(unit_key(n) for n in names if isinstance(n, str)) - {""}


def _package_roots(snap: RepoSnapshot, blocks: Sequence[str]) -> tuple[str, ...]:
    """Find separately versioned packages inside the building-block folders.

    Args:
        snap: Repository snapshot.
        blocks: Building-block folders.

    Returns:
        Package folders, deepest first.
    """
    roots = {
        entry.path.rsplit("/", 1)[0]
        for entry in snap.files
        if any(under(entry.path, block) for block in blocks)
        and versioned_manifest(entry.path, snap.read(entry.path))
    }
    return tuple(sorted(roots, key=lambda r: (-r.count("/"), r)))


def shared_packages(
    snap: RepoSnapshot,
    blocks: Sequence[str],
    modules: ModuleMap,
    imports: Mapping[str, Sequence[ImportEdge]],
    deployables: frozenset[str],
) -> tuple[str, ...]:
    """Find building-block packages that two or more deployables import (book stage 3).

    Args:
        snap: Repository snapshot.
        blocks: Building-block folders.
        modules: Module map (importing files are mapped to modules, then to deployables).
        imports: Import edges per source file.
        deployables: :func:`unit_key` names of the deployables.

    Returns:
        Package folders shared across deployment units.
    """
    if len(deployables) < 2:
        return ()
    roots = _package_roots(snap, blocks)
    users: dict[str, set[str]] = {}
    for edges in imports.values():
        for edge in edges:
            root = next((r for r in roots if edge.resolved and under(edge.resolved, r)), None)
            owner = unit_key(modules.module_of(edge.source) or "")
            if root is not None and owner in deployables:
                users.setdefault(root, set()).add(owner)
    return tuple(sorted(root for root, who in users.items() if len(who) >= 2))


def _building_block_findings(
    snap: RepoSnapshot,
    blocks: Sequence[str],
    modules: ModuleMap,
    ctx: Context,
    skip: Sequence[str] = (),
) -> tuple[list[Finding], bool]:
    """Report domain types inside shared building blocks (one finding per file).

    Args:
        snap: Repository snapshot.
        blocks: Building-block folders.
        modules: Module map.
        ctx: Context (deadline).
        skip: Packages shared across deployables (reported by the ``deployment`` analyzer).

    Returns:
        ``(findings, stopped at the deadline)``.
    """
    phrases = noun_phrases(modules.modules)
    out: list[Finding] = []
    if not blocks or not phrases:
        return out, False
    for entry in snap.files:
        if entry.language not in CODE_LANGUAGES or is_test_path(entry.path):
            continue
        if not any(under(entry.path, block) for block in blocks):
            continue
        if any(under(entry.path, package) for package in skip):
            continue
        if ctx.expired():
            return out, True
        found = domain_declaration(snap.read(entry.path), phrases)
        if found is not None:
            line, type_name, module = found
            out.append(
                DOMAIN_IN_BUILDING_BLOCKS.at(
                    entry.path,
                    line,
                    evidence=snap.read(entry.path).splitlines()[line - 1],
                    key=type_name,
                    message=(
                        f"Shared code declares {type_name}, a concept of module {module}; "
                        "building blocks should stay free of domain types."
                    ),
                )
            )
    return out, False


def _deployable_modules(snap: RepoSnapshot, modules: ModuleMap) -> int:
    """Count modules that ship their own container image.

    Args:
        snap: Repository snapshot.
        modules: Module map.

    Returns:
        Number of modules with a Dockerfile/Containerfile below their root.
    """
    owners = {modules.module_of(f.path) for f in snap.files if _DOCKERFILE.search(f.path)}
    return len(owners - {None})


def _run(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    """Analyse module boundaries, cycles and structure.

    Args:
        snap: Repository snapshot.
        cfg: Configuration.
        ctx: Context (facts, deadline).

    Returns:
        Findings and :class:`~pragmatic_arch.core.metrics.ModulesMetrics`.
    """
    modules = ctx.facts.module_map()
    imports = ctx.facts.imports()
    read: TextOf = snap.read
    line_of = line_reader(read)
    findings: list[Finding] = []
    errors: list[str] = []
    partial = False
    if modules.modules:
        sites = _sites(None, modules, imports)
        graph = module_graph(modules.modules, sites)
        coupling = module_graph(modules.modules, [s for s in sites if _couples(s)])
        findings += _internal_findings(sites, line_of, "module")
        findings += _undeclared_findings(sites, cfg, line_of)
        findings += _cycle_findings(coupling, sites, line_of, "module")
    else:
        units = python_units(snap)
        sites = _sites(units, modules, imports)
        graph = module_graph((), sites)
        coupling = module_graph((), [s for s in sites if _couples(s)])
        findings += _internal_findings(sites, line_of, "unit")
        findings += _cycle_findings(coupling, sites, line_of, "unit")
    files = _module_files(snap, modules)
    allow_localhost = _deployable_modules(snap, modules) < 2
    stats: dict[str, ModuleStats] = {}
    for name, paths in sorted(files.items()):
        loc = 0
        for path in paths:
            if ctx.expired():
                partial = True
                break
            text = read(path)
            loc += _loc(text)
            if detect_language(path) in _HTTP_LANGUAGES:
                findings += _self_http_findings(path, name, text, allow_localhost=allow_localhost)
        stats[name] = {"files": len(paths), "loc": loc}
    module_loc = {name: stat.get("loc", 0) for name, stat in stats.items()}
    if not partial:
        # Modules left uncounted at the deadline would read as 0 lines and make the
        # counted ones look like god modules, so a partial count reports none.
        findings += _god_findings(
            modules,
            module_loc,
            ANALYZER.threshold(cfg, GOD_SHARE),
            ANALYZER.threshold(cfg, GOD_MIN_MODULES),
        )
    view = directory_view(snap)
    findings += _layer_findings(layered_dirs(view, modules))
    block_dirs = building_block_dirs(view, modules)
    shared = shared_packages(snap, block_dirs, modules, imports, _deployable_keys(ctx))
    blocks, stopped = _building_block_findings(snap, block_dirs, modules, ctx, shared)
    findings += blocks
    partial = partial or stopped
    if partial:
        errors.append("budget: deadline reached; module metrics and findings are partial")
    metrics: ModulesMetrics = {
        "module_count": len(modules.modules),
        "modules": stats,
        "module_loc": module_loc,
        "module_graph": {node: sorted(targets) for node, targets in graph.items()},
        "cycles": [list(c) for c in cycles(coupling)],
    }
    if partial:
        metrics["partial"] = True
    return AnalyzerResult(NAME, sort_findings(findings), dict(metrics), tuple(errors))


ANALYZER = AnalyzerSpec(
    name=NAME,
    steps=(2, 4, 7),
    rules=RULES,
    run=_run,
    requires=("deployment",),
    thresholds=THRESHOLDS,
)
"""The ``modules`` analyzer registered under :mod:`pragmatic_arch.analyzers`."""
