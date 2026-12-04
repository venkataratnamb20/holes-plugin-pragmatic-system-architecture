"""Module discovery: which directories are the system's modules, and what each one exposes.

:func:`discover_modules` is a Chain of Responsibility. Modules declared in
``.pragmatic-arch.json`` win outright (the team's own boundary model, Book Step 2: modules
mirror bounded contexts). Without a declaration every inference strategy below proposes
candidate roots; candidates are merged outermost-first (a candidate inside an accepted
module is dropped) and named after their directory, extended with parent folders only
when two modules would share a name.

==========================  =================================================================
strategy                    proposes
==========================  =================================================================
containers                  children of ``modules/``, ``Modules/``, ``packages/``, ``libs/``,
                            ``services/``, ``apps/`` directories (up to three levels deep)
dotnet ``.Modules.X.``      folders of projects named ``*.Modules.<X>.*``
dotnet folders              ``<Dir>/<Prefix>.<Dir>.<Layer>/*.csproj`` siblings (>= 2)
marker files                ``<dir>/<Dir>Module.cs``, ``orders/orders.module.ts`` ... (>= 2)
python facades              sibling packages with ``api.py``/``facade.py`` (>= 2)
django apps                 sibling packages with ``apps.py`` and ``models.py`` (>= 2)
java root packages          sub-packages of the root package under ``src/main/java|kotlin``
==========================  =================================================================

Building-block folders (``shared``, ``common``, ``BuildingBlocks``, shared kernels), test
folders and technical-layer folders are never modules.

Public surface (:data:`DEFAULT_PUBLIC`, globs anchored at the module root) applies to every
inferred module and to declared modules without ``public``; declare ``"public": ["**"]`` to
switch enforcement off for one module. Heuristics, by convention:

* Python: ``__init__.py``, ``api.py``/``api/``, ``facade.py``, ``contracts``, ``events.py``
  (published events), ``public/``, ``integration_events/``;
* TypeScript/JavaScript: root and ``src/`` ``index.*`` barrels, ``public-api.ts``;
* Java/Kotlin and C#: types at the module root (base package/namespace, as in Spring
  Modulith), ``api/``, ``spi/``, any ``Contracts``/``*.Contracts`` and
  ``IntegrationEvents``/``*.IntegrationEvents`` folder.

Module complexity comes from the declaration, else from the ``domain`` block or
``context-map.json`` under ``docs_dir`` (contexts matched by name).

Examples:
    >>> from pragmatic_arch.core.config import Config
    >>> from pragmatic_arch.core.fs import snapshot_from_texts
    >>> files = {"src/modules/billing/api.py": "", "src/modules/orders/x.py": ""}
    >>> snap = snapshot_from_texts(files)
    >>> sorted(discover_modules(snap, Config()).modules.items())
    [('billing', ('src/modules/billing',)), ('orders', ('src/modules/orders',))]
"""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from pragmatic_arch.core.artifacts import CONTEXT_MAP_FILENAME, parse_blocks
from pragmatic_arch.core.config import COMPLEXITIES, Config
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.globs import literal_prefix
from pragmatic_arch.lang.imports.resolve import CODE_LANGUAGES, parent_dir, under

DEFAULT_PUBLIC: tuple[str, ...] = (
    # Python facades and published contracts
    "__init__.py",
    "api.py",
    "api/**",
    "facade.py",
    "contracts.py",
    "contracts/**",
    "events.py",
    "public/**",
    "integration_events/**",
    # TypeScript / JavaScript barrels
    "index.ts",
    "index.tsx",
    "index.js",
    "index.jsx",
    "index.mjs",
    "index.cjs",
    "src/index.ts",
    "src/index.tsx",
    "src/index.js",
    "public-api.ts",
    # Java / Kotlin / C#: the module's base package or namespace is its API
    "*.java",
    "*.kt",
    "*.cs",
    "spi/**",
    "**/Contracts/**",
    "**/*.Contracts/**",
    "**/IntegrationEvents/**",
    "**/*.IntegrationEvents/**",
)
"""Public-API globs (anchored at the module root) used when none are declared."""

CONTAINER_NAMES: frozenset[str] = frozenset(
    {"modules", "Modules", "packages", "libs", "services", "apps"}
)
"""Directories whose children are modules (SPEC section 4.3)."""

BUILDING_BLOCK_NAMES: frozenset[str] = frozenset(
    {"shared", "common", "commons", "buildingblocks", "sharedkernel"}
)
"""Normalised names of shared technical folders (never modules)."""

LAYER_GROUPS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "presentation": frozenset(
            {"controllers", "controller", "routes", "routers", "views", "endpoints",
             "handlers", "resources", "api"}
        ),
        "application": frozenset(
            {"services", "service", "usecases", "usecase", "managers", "application",
             "interactors", "logic"}
        ),
        "data": frozenset(
            {"repositories", "repository", "repos", "dao", "daos", "models", "model",
             "entities", "entity", "persistence", "data", "dal", "crud", "db", "database",
             "schemas", "dtos", "dto"}
        ),
    }
)  # fmt: skip
"""Technical-layer folder names by layer (normalised: lowercase, no separators)."""

TECHNICAL_NAMES: frozenset[str] = frozenset(
    {"utils", "util", "helpers", "helper", "middlewares", "middleware", "config", "configs",
     "configuration", "validators", "mappers", "core", "lib", "infrastructure", "domain",
     "migrations", "templates", "static", "assets", "scripts", "tools", "docs", "web",
     "host", "ui", "build", "types", "interfaces", "exceptions", "errors", "properties"}
).union(*LAYER_GROUPS.values())  # fmt: skip
"""Folder names that describe technology rather than business capability."""

_TEST_SEGMENTS = frozenset(
    {"test", "tests", "__tests__", "spec", "specs", "e2e", "fixtures", "__mocks__", "testdata"}
)
_TEST_FILE = re.compile(
    r"(?:^test_.*\.py$|_test\.(?:py|go)$|^conftest\.py$|\.(?:test|spec)\.[cm]?[jt]sx?$"
    r"|(?:Test|Tests|IT)\.(?:java|kt|cs)$)"
)
_NON_ALNUM = re.compile(r"[^a-z0-9]")
_JAVA_ROOTS = ("src/main/java", "src/main/kotlin")
_DOTNET_PROJECTS = (".csproj", ".fsproj", ".vbproj")
_MAX_CONTAINER_DEPTH = 3
_MIN_SIBLINGS = 2


def normalise_name(name: str) -> str:
    """Normalise a folder or module name for vocabulary checks.

    Args:
        name: Folder name such as ``Fitnet.Common`` or ``building-blocks``.

    Returns:
        Lowercase alphanumerics of its last dotted segment (``common``).
    """
    return _NON_ALNUM.sub("", name.rsplit(".", 1)[-1].lower())


def is_building_block(name: str) -> bool:
    """Tell whether a folder name denotes shared building blocks.

    Args:
        name: Folder name.

    Returns:
        ``True`` for ``shared``, ``Common``, ``BuildingBlocks``, ``shared-kernel`` ...
    """
    return normalise_name(name) in BUILDING_BLOCK_NAMES


def is_test_dir(directory: str) -> bool:
    """Tell whether a directory is (inside) a test folder.

    Args:
        directory: Repository-relative directory.

    Returns:
        ``True`` when any segment is a test folder name.
    """
    return any(
        low in _TEST_SEGMENTS or low.endswith(("tests", ".test"))
        for low in (segment.lower() for segment in directory.split("/"))
    )


def is_test_path(path: str) -> bool:
    """Tell whether a path is test code (test folders or test file naming).

    Args:
        path: Repository-relative path.

    Returns:
        ``True`` for files under ``tests/``, ``__tests__/``, ``*Tests/`` ... and for
        ``test_*.py``, ``*.spec.ts``, ``*Test.java``, ``*Tests.cs`` style names.
    """
    folder, _, name = path.rpartition("/")
    return (bool(folder) and is_test_dir(folder)) or bool(_TEST_FILE.search(name))


@dataclass(frozen=True)
class DirectoryView:
    """Directory view of a snapshot (build it once with :func:`directory_view`).

    Attributes:
        children: Directory to its child directories (sorted full paths).
        code_dirs: Directories holding production code somewhere below them.
        names: Directory to the file names directly inside it.
        projects: .NET project files.
    """

    children: Mapping[str, tuple[str, ...]]
    code_dirs: frozenset[str]
    names: Mapping[str, frozenset[str]]
    projects: tuple[str, ...]

    @property
    def dirs(self) -> tuple[str, ...]:
        """Return every directory of the snapshot, sorted.

        Returns:
            Directories (``""`` is the root).
        """
        found = set(self.names).union(*self.children.values())
        return tuple(sorted(found))


def directory_view(snap: RepoSnapshot) -> DirectoryView:
    """Index directories of a snapshot.

    Args:
        snap: Repository snapshot.

    Returns:
        The directory view.
    """
    children: dict[str, set[str]] = {}
    names: dict[str, set[str]] = {}
    code: set[str] = set()
    projects: list[str] = []
    for entry in snap.files:
        parts = entry.path.split("/")
        dirs = ["/".join(parts[:depth]) for depth in range(len(parts))]
        for parent, child in itertools.pairwise(dirs):
            children.setdefault(parent, set()).add(child)
        names.setdefault(dirs[-1], set()).add(parts[-1])
        if entry.language in CODE_LANGUAGES and not is_test_path(entry.path):
            code.update(dirs)
        if entry.path.lower().endswith(_DOTNET_PROJECTS):
            projects.append(entry.path)
    return DirectoryView(
        MappingProxyType({k: tuple(sorted(v)) for k, v in children.items()}),
        frozenset(code),
        MappingProxyType({k: frozenset(v) for k, v in names.items()}),
        tuple(projects),
    )


def _base(path: str) -> str:
    """Return the last segment of a path.

    Args:
        path: Directory path.

    Returns:
        Its base name.
    """
    return path.rsplit("/", 1)[-1]


def _eligible(path: str, tree: DirectoryView) -> bool:
    """Tell whether a directory may be a module at all.

    Args:
        path: Directory path.
        tree: Directory view.

    Returns:
        ``True`` when it holds production code and no segment is hidden, private, a
        test folder or a building block.
    """
    if path not in tree.code_dirs:
        return False
    for segment in path.split("/"):
        if segment.startswith((".", "_")) or is_building_block(segment):
            return False
    return not is_test_dir(path)


_LAYER_ANCESTORS = frozenset(
    {"infrastructure", "domain", "application", "persistence", "dataaccess", "data", "core"}
)


def _business(path: str, tree: DirectoryView) -> bool:
    """Tell whether a directory may be a business module (eligible and not technical).

    Folders inside a technical layer (``Fitnet.Contracts.Infrastructure/EventBus``) are
    registration or plumbing units, not business modules.

    Args:
        path: Directory path.
        tree: Directory view.

    Returns:
        ``True`` for eligible folders with a non-technical name outside layer folders.
    """
    if not _eligible(path, tree) or normalise_name(_base(path)) in TECHNICAL_NAMES:
        return False
    return not any(normalise_name(s) in _LAYER_ANCESTORS for s in path.split("/")[:-1])


Candidate = tuple[str, str]
"""``(root directory, strategy name)``."""


def _containers(tree: DirectoryView) -> list[Candidate]:
    """Children of conventional module container directories.

    Args:
        tree: Directory view.

    Returns:
        Candidates.
    """
    out: list[Candidate] = []
    for directory in tree.children:
        depth = directory.count("/") + 1
        if not directory or _base(directory) not in CONTAINER_NAMES:
            continue
        if depth > _MAX_CONTAINER_DEPTH or not _eligible(directory, tree):
            continue
        out.extend(
            (child, "container") for child in tree.children[directory] if _eligible(child, tree)
        )
    return out


def _sibling_groups(found: Iterable[str], strategy: str) -> list[Candidate]:
    """Keep only candidates with at least one sibling candidate.

    Args:
        found: Candidate directories.
        strategy: Strategy name.

    Returns:
        Candidates whose parent holds two or more of them.
    """
    groups: dict[str, set[str]] = {}
    for directory in found:
        groups.setdefault(parent_dir(directory), set()).add(directory)
    return [
        (directory, strategy)
        for members in groups.values()
        if len(members) >= _MIN_SIBLINGS
        for directory in sorted(members)
    ]


def _project_segments(project: str) -> list[str]:
    """Split a project file name into its dotted segments.

    Args:
        project: Project file path.

    Returns:
        Segments of the name without suffix (``Acme.Billing.Api``).
    """
    stem = _base(project).rsplit(".", 1)[0]
    return stem.split(".")


def _dotnet_modules_segment(tree: DirectoryView) -> list[Candidate]:
    """Folders of projects named ``*.Modules.<X>.*`` (SPEC section 4.3).

    Args:
        tree: Directory view.

    Returns:
        Candidates (the nearest ancestor named ``X``, else the project folder).
    """
    out: list[Candidate] = []
    for project in tree.projects:
        segments = _project_segments(project)
        if "Modules" not in segments[:-1]:
            continue
        name = segments[segments.index("Modules") + 1]
        folder = parent_dir(project)
        anchor = next((d for d in _ancestors(folder) if _base(d) == name), folder)
        if _eligible(anchor, tree):
            out.append((anchor, "dotnet-modules"))
    return out


def _ancestors(directory: str) -> list[str]:
    """List a directory and its ancestors, nearest first (root excluded).

    Args:
        directory: Directory path.

    Returns:
        Directories.
    """
    parts = directory.split("/") if directory else []
    return ["/".join(parts[:depth]) for depth in range(len(parts), 0, -1)]


_DOTNET_TECHNICAL = frozenset(
    {"api", "database", "db", "host", "web", "ui", "build", "tools", "infrastructure",
     "migrations", "apphost", "gateway"}
)  # fmt: skip


def _dotnet_folders(tree: DirectoryView) -> list[Candidate]:
    """Module folders named after a segment of their projects' names.

    ``Src/Passes/Fitnet.Passes.Api/Fitnet.Passes.Api.csproj`` makes ``Src/Passes`` a
    candidate; the solution prefix (``Fitnet``), layer folders and technical folders are
    not.

    Args:
        tree: Directory view.

    Returns:
        Candidates that have at least one sibling candidate.
    """
    found: set[str] = set()
    for project in tree.projects:
        segments = _project_segments(project)
        folder = parent_dir(project)
        options = [(parent_dir(folder), segments[1:]), (folder, segments[1:-1])]
        for directory, allowed in options:
            name = _base(directory)
            technical = normalise_name(name) in _DOTNET_TECHNICAL
            if directory and name in allowed and not technical and _eligible(directory, tree):
                found.add(directory)
    return _sibling_groups(found, "dotnet-folders")


def _stem_key(name: str) -> str:
    """Normalise a file name without its last suffix (``orders.module.ts`` → ``ordersmodule``).

    Args:
        name: File name.

    Returns:
        Lowercase alphanumerics of the stem.
    """
    return _NON_ALNUM.sub("", name.rsplit(".", 1)[0].lower())


def _markers(tree: DirectoryView) -> list[Candidate]:
    """Folders holding a ``<Folder>Module`` registration file.

    Args:
        tree: Directory view.

    Returns:
        Candidates that have at least one sibling candidate.
    """
    found = []
    for directory, files in tree.names.items():
        if not directory:
            continue
        wanted = _NON_ALNUM.sub("", _base(directory).lower()) + "module"
        if any(_stem_key(f) == wanted for f in files) and _business(directory, tree):
            found.append(directory)
    return _sibling_groups(found, "marker")


def _python_facades(tree: DirectoryView) -> list[Candidate]:
    """Sibling Python packages exposing a facade module.

    Args:
        tree: Directory view.

    Returns:
        Candidates that have at least one sibling candidate.
    """
    found = []
    for directory in tree.dirs:
        files = tree.names.get(directory, frozenset())
        has_api = bool({"api.py", "facade.py"} & files)
        has_api = has_api or "__init__.py" in tree.names.get(f"{directory}/api", frozenset())
        if directory and has_api and _business(directory, tree):
            found.append(directory)
    return _sibling_groups(found, "python-facade")


def _django_apps(tree: DirectoryView) -> list[Candidate]:
    """Sibling Django apps (``apps.py`` next to ``models.py``).

    Args:
        tree: Directory view.

    Returns:
        Candidates that have at least one sibling candidate.
    """
    found = [
        d
        for d, files in tree.names.items()
        if d and {"apps.py", "models.py"} <= files and _business(d, tree)
    ]
    return _sibling_groups(found, "django-app")


def _java_packages(tree: DirectoryView) -> list[Candidate]:
    """Sub-packages of each Java/Kotlin root package.

    The root package is found by descending from ``src/main/java`` while a directory
    has exactly one sub-directory and no code of its own.

    Args:
        tree: Directory view.

    Returns:
        Business-named sub-packages (two or more per root package).
    """
    found: list[str] = []
    for directory in tree.children:
        if not directory.endswith(_JAVA_ROOTS) or not _eligible(directory, tree):
            continue
        current = directory
        while len(tree.children.get(current, ())) == 1 and not _has_code_file(tree, current):
            current = tree.children[current][0]
        found.extend(c for c in tree.children.get(current, ()) if _business(c, tree))
    return _sibling_groups(found, "java-package")


def _has_code_file(tree: DirectoryView, directory: str) -> bool:
    """Tell whether a directory directly holds a Java/Kotlin source file.

    Args:
        tree: Directory view.
        directory: Directory path.

    Returns:
        ``True`` when a ``.java``/``.kt`` file sits directly inside.
    """
    return any(f.endswith((".java", ".kt")) for f in tree.names.get(directory, ()))


INFERENCE_STRATEGIES: tuple[Callable[[DirectoryView], list[Candidate]], ...] = (
    _containers,
    _dotnet_modules_segment,
    _dotnet_folders,
    _markers,
    _python_facades,
    _django_apps,
    _java_packages,
)
"""Inference handlers of the chain, all consulted when nothing is declared."""


def _merge(candidates: Iterable[Candidate]) -> tuple[str, ...]:
    """Merge candidate roots outermost-first, dropping nested and duplicate ones.

    Args:
        candidates: Candidates from every strategy.

    Returns:
        Accepted roots, sorted.
    """
    accepted: list[str] = []
    for root in sorted({root for root, _ in candidates}, key=lambda r: (r.count("/"), r)):
        if not any(under(root, kept) for kept in accepted):
            accepted.append(root)
    return tuple(sorted(accepted))


def unique_names(roots: Iterable[str]) -> dict[str, str]:
    """Name roots after their folder; clashing names get their shortest unique path prefix.

    Args:
        roots: Distinct root directories.

    Returns:
        Root to unique module name.

    Examples:
        >>> names = unique_names(["a/x/Passes", "b/Passes", "c/Offers"])
        >>> names["a/x/Passes"], names["b/Passes"], names["c/Offers"]
        ('a/Passes', 'b/Passes', 'Offers')
    """
    pending = sorted(set(roots))
    groups: dict[str, list[str]] = {}
    for root in pending:
        groups.setdefault(_base(root), []).append(root)
    names: dict[str, str] = {}
    for base, members in groups.items():
        for root in members:
            parts = root.split("/")
            if len(members) == 1:
                names[root] = base
                continue
            depth = next(
                d
                for d in range(1, len(parts) + 1)
                if sum(m.split("/")[:d] == parts[:d] for m in members) == 1
            )
            prefix = parts[:depth] if depth < len(parts) else parts[:-1]
            names[root] = "/".join([*prefix, base])
    return names


def _context_complexity(snap: RepoSnapshot, docs_dir: str) -> dict[str, str]:
    """Read bounded-context complexity from the ``domain`` artifacts under ``docs_dir``.

    Args:
        snap: Repository snapshot.
        docs_dir: Artifacts directory.

    Returns:
        Normalised context name to complexity.
    """
    found: dict[str, str] = {}
    base = docs_dir.strip("/")
    for entry in snap.files:
        if not under(entry.path, base):
            continue
        name = _base(entry.path)
        if name == CONTEXT_MAP_FILENAME:
            datas = [_json_object(snap.read(entry.path))]
        elif entry.language == "markdown":
            blocks = parse_blocks(snap.read(entry.path))
            datas = [b.data for b in blocks if b.kind == "domain"]
        else:
            continue
        for data in datas:
            contexts = data.get("contexts") if data else None
            for context in contexts if isinstance(contexts, list) else []:
                if isinstance(context, dict) and context.get("complexity") in COMPLEXITIES:
                    key = _NON_ALNUM.sub("", str(context.get("name", "")).lower())
                    found.setdefault(key, str(context["complexity"]))
    return found


def _json_object(text: str) -> Mapping[str, object] | None:
    """Decode a JSON object.

    Args:
        text: JSON text.

    Returns:
        The object, or ``None``.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def declared_modules(cfg: Config) -> ModuleMap:
    """Build the module map declared in configuration (no repository access).

    Declared modules without ``public`` get :data:`DEFAULT_PUBLIC`. Hooks use this so
    a post-write check agrees with the review.

    Args:
        cfg: Configuration.

    Returns:
        The declared module map (empty when nothing is declared).
    """
    return ModuleMap(
        MappingProxyType({m.name: m.paths for m in cfg.modules}),
        MappingProxyType({m.name: m.public or DEFAULT_PUBLIC for m in cfg.modules}),
        MappingProxyType({m.name: m.complexity for m in cfg.modules if m.complexity}),
    )


def infer_roots(snap: RepoSnapshot) -> tuple[str, ...]:
    """Run every inference strategy and merge their candidates.

    Args:
        snap: Repository snapshot.

    Returns:
        Module root directories, sorted.
    """
    view = directory_view(snap)
    return _merge(c for strategy in INFERENCE_STRATEGIES for c in strategy(view))


def discover_modules(snap: RepoSnapshot, cfg: Config) -> ModuleMap:
    """Discover the module map: declared modules, else inferred ones.

    Args:
        snap: Repository snapshot.
        cfg: Configuration.

    Returns:
        The module map, with complexity from configuration or the domain artifacts.
    """
    contexts = _context_complexity(snap, cfg.docs_dir)
    if cfg.modules:
        declared = declared_modules(cfg)
        complexity = {
            m.name: m.complexity or contexts.get(_NON_ALNUM.sub("", m.name.lower()), "")
            for m in cfg.modules
        }
        return ModuleMap(
            declared.modules,
            declared.public,
            MappingProxyType({k: v for k, v in complexity.items() if v}),
        )
    names = unique_names(infer_roots(snap))
    by_name = sorted((name, root) for root, name in names.items())
    complexity = {
        name: contexts[key]
        for name, _ in by_name
        if (key := _NON_ALNUM.sub("", _base(name).lower())) in contexts
    }
    return ModuleMap(
        MappingProxyType({name: (root,) for name, root in by_name}),
        MappingProxyType({name: DEFAULT_PUBLIC for name, _ in by_name}),
        MappingProxyType(complexity),
    )


def module_roots(modules: ModuleMap) -> tuple[str, ...]:
    """Return the literal root directory of every module pattern.

    Args:
        modules: Module map.

    Returns:
        Sorted distinct roots (glob patterns contribute their literal prefix).
    """
    return tuple(
        sorted({literal_prefix(p) for patterns in modules.modules.values() for p in patterns})
    )


def building_block_dirs(view: DirectoryView, modules: ModuleMap) -> tuple[str, ...]:
    """Find shared building-block folders outside every module.

    Args:
        view: Directory view of the snapshot.
        modules: Module map.

    Returns:
        Outermost ``shared``/``common``/``BuildingBlocks`` folders holding code, sorted.
    """
    tree = view
    roots = module_roots(modules)
    found: list[str] = []
    for directory in sorted(tree.code_dirs, key=lambda d: (d.count("/"), d)):
        if not directory or not is_building_block(_base(directory)):
            continue
        if is_test_dir(directory) or any(under(directory, r) for r in roots if r):
            continue
        if not any(under(directory, kept) for kept in found):
            found.append(directory)
    return tuple(sorted(found))


def layered_dirs(
    view: DirectoryView, modules: ModuleMap
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Find folders organised by technical layer instead of business modules.

    A folder qualifies when at least three of its code-holding children are layer
    folders (``controllers``, ``services``, ``repositories`` ...) spanning two or more
    layers, they outnumber its business-named children, and no module lives below it.
    Only the outermost qualifying folder of a subtree is reported.

    Args:
        view: Directory view of the snapshot.
        modules: Module map.

    Returns:
        ``(folder, layer children)`` pairs sorted by folder.
    """
    tree = view
    roots = [r for r in module_roots(modules) if r]
    found: list[tuple[str, tuple[str, ...]]] = []
    for directory in sorted(tree.code_dirs, key=lambda d: (d.count("/"), d)):
        if is_test_dir(directory) or any(under(directory, f) for f, _ in found):
            continue
        if any(under(directory, r) or under(r, directory) for r in roots):
            continue
        kids = [c for c in tree.children.get(directory, ()) if c in tree.code_dirs]
        layered = [c for c in kids if _layer_of(_base(c))]
        groups = {_layer_of(_base(c)) for c in layered}
        business = [c for c in kids if _business(c, tree)]
        if len(layered) >= 3 and len(groups) >= 2 and len(layered) > len(business):
            found.append((directory, tuple(_base(c) for c in layered)))
    return tuple(sorted(found))


def _layer_of(name: str) -> str | None:
    """Return the technical layer a folder name belongs to.

    Args:
        name: Folder name.

    Returns:
        ``presentation``, ``application`` or ``data``; ``None`` for other names.
    """
    key = normalise_name(name)
    return next((layer for layer, names in LAYER_GROUPS.items() if key in names), None)
