"""Cross-analyzer facts: module attribution, import edges and the shared git history.

Five analyzers (database, tests_shape, history, domain_model, stage) attribute files to
modules, and boundary checks need import edges. Computing these once, behind one
contract, keeps module names consistent across the whole review (Book Steps 2 and 7:
the module map *is* the architecture's boundary model).

* :class:`ModuleMap` answers "which module owns this path?" and "is it public API?".
* :class:`Facts` is the lazy, memoised provider analyzers read through ``ctx.facts``.
* :class:`StaticFacts` is the in-memory implementation for tests (and hooks).

Module roots are either literal directory prefixes (``src/modules/billing``) or globs
(``src/modules/billing/**``, ``services/*/billing``). Literal prefixes are looked up in a
dict by walking the path's ancestors (O(depth)); the longest prefix wins.

Examples:
    >>> mm = ModuleMap({"billing": ("src/billing/**",)}, {"billing": ("api.py",)})
    >>> mm.module_of("src/billing/core/invoice.py"), mm.is_public("src/billing/api.py")
    ('billing', True)
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from types import MappingProxyType
from typing import TYPE_CHECKING, Protocol

from pragmatic_arch.core.gitio import Commit
from pragmatic_arch.core.globs import compile_glob, is_literal, literal_prefix, normalise

if TYPE_CHECKING:
    from pragmatic_arch.core.config import Config


@dataclass(frozen=True)
class ImportEdge:
    """One import statement.

    Attributes:
        source: Importing file (repository-relative POSIX path).
        target: Imported name as written (``billing.api``, ``../shared/x``).
        line: 1-based line of the statement.
        kind: Statement kind (``import``, ``from``, ``require``, ``using`` ...).
        resolved: Repository-relative file the import resolves to, when known.
    """

    source: str
    target: str
    line: int
    kind: str
    resolved: str | None


def _empty() -> Mapping[str, tuple[str, ...]]:
    """Return an empty read-only mapping (dataclass default factory).

    Returns:
        Empty mapping.
    """
    return MappingProxyType({})


def _empty_str() -> Mapping[str, str]:
    """Return an empty read-only string mapping (dataclass default factory).

    Returns:
        Empty mapping.
    """
    return MappingProxyType({})


@dataclass(frozen=True)
class ModuleMap:
    """Which module owns which paths, what each module exposes, and how complex it is.

    Attributes:
        modules: Module name to root patterns (literal directories or globs).
        public: Module name to public-API globs, relative to the module root. A module
            without public globs is treated as fully public (nothing to enforce).
        complexity: Module name to ``crud``, ``complicated`` or ``complex``.
    """

    modules: Mapping[str, tuple[str, ...]] = field(default_factory=_empty)
    public: Mapping[str, tuple[str, ...]] = field(default_factory=_empty)
    complexity: Mapping[str, str] = field(default_factory=_empty_str)

    @classmethod
    def from_config(cls, cfg: Config) -> ModuleMap:
        """Build the map declared in ``.pragmatic-arch.json``.

        Args:
            cfg: Configuration.

        Returns:
            The declared module map (empty when no modules are declared).
        """
        return cls(
            MappingProxyType({m.name: m.paths for m in cfg.modules}),
            MappingProxyType({m.name: m.public for m in cfg.modules if m.public}),
            MappingProxyType({m.name: m.complexity for m in cfg.modules if m.complexity}),
        )

    @cached_property
    def _prefixes(self) -> dict[str, tuple[str, str]]:
        """Literal directory prefix to ``(module, root)``; first declaration wins."""
        table: dict[str, tuple[str, str]] = {}
        for name, patterns in self.modules.items():
            for pattern in patterns:
                text = normalise(pattern).rstrip("/")
                root = text[:-3] if text.endswith("/**") else text
                if is_literal(root):
                    table.setdefault(root, (name, root))
        return table

    @cached_property
    def _globs(self) -> tuple[tuple[str, str, str], ...]:
        """``(module, glob, root)`` for patterns that are not literal prefixes."""
        out = []
        for name, patterns in self.modules.items():
            for pattern in patterns:
                text = normalise(pattern).rstrip("/")
                root = text[:-3] if text.endswith("/**") else text
                if not is_literal(root):
                    out.append((name, text, literal_prefix(text)))
        return tuple(out)

    def locate(self, path: str) -> tuple[str, str] | None:
        """Find the owning module and its root directory.

        Args:
            path: Repository-relative path.

        Returns:
            ``(module, module root)`` or ``None`` when no module owns the path.
        """
        rel = normalise(path)
        parts = rel.split("/")
        for depth in range(len(parts), 0, -1):
            hit = self._prefixes.get("/".join(parts[:depth]))
            if hit is not None:
                return hit
        for name, glob, root in self._globs:
            if compile_glob(glob).match(rel) or compile_glob(glob + "/**").match(rel):
                return name, root
        return None

    def module_of(self, path: str) -> str | None:
        """Return the module owning a path.

        Args:
            path: Repository-relative path.

        Returns:
            Module name, or ``None``.
        """
        found = self.locate(path)
        return found[0] if found else None

    def is_public(self, path: str) -> bool:
        """Tell whether a path is part of its module's public API.

        Args:
            path: Repository-relative path.

        Returns:
            ``True`` when the path matches a public glob of its module, when the module
            declares no public globs, or when no module owns the path.
        """
        found = self.locate(path)
        if found is None:
            return True
        name, root = found
        globs = self.public.get(name, ())
        if not globs:
            return True
        rel = normalise(path)
        inner = rel[len(root) + 1 :] if root and rel.startswith(root + "/") else rel
        return any(compile_glob(g, anchored=True).match(inner) for g in globs)


class Facts(Protocol):
    """Lazily computed, memoised facts shared by all analyzers of one review."""

    def module_map(self) -> ModuleMap:
        """Return the module map (configured or discovered)."""
        ...

    def imports(self) -> Mapping[str, tuple[ImportEdge, ...]]:
        """Return import edges per source file (parsed once)."""
        ...

    def commits(self) -> tuple[Commit, ...]:
        """Return the shared git history (one ``git log`` per review)."""
        ...


@dataclass(frozen=True)
class StaticFacts:
    """Fixed facts for tests and hooks.

    Attributes:
        modules: Module map.
        edges: Import edges per source file.
        history: Commits, newest first.
    """

    modules: ModuleMap = field(default_factory=ModuleMap)
    edges: Mapping[str, tuple[ImportEdge, ...]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    history: tuple[Commit, ...] = ()

    def module_map(self) -> ModuleMap:
        """Return the fixed module map.

        Returns:
            :attr:`modules`.
        """
        return self.modules

    def imports(self) -> Mapping[str, tuple[ImportEdge, ...]]:
        """Return the fixed import edges.

        Returns:
            :attr:`edges`.
        """
        return self.edges

    def commits(self) -> tuple[Commit, ...]:
        """Return the fixed history.

        Returns:
            :attr:`history`.
        """
        return self.history


EMPTY_FACTS = StaticFacts()
"""Facts with nothing in them (the default of ``Context.facts``)."""


def module_edges(
    module_map: ModuleMap, imports: Mapping[str, Iterable[ImportEdge]]
) -> dict[str, frozenset[str]]:
    """Lift resolved file-level imports to a module dependency graph.

    Args:
        module_map: Module attribution.
        imports: Import edges per source file.

    Returns:
        Graph ``module -> modules it imports`` (self-edges dropped; every module that
        appears in the map is a node).
    """
    graph: dict[str, set[str]] = {name: set() for name in module_map.modules}
    for source, edges in imports.items():
        owner = module_map.module_of(source)
        if owner is None:
            continue
        for edge in edges:
            target = module_map.module_of(edge.resolved) if edge.resolved else None
            if target is not None and target != owner:
                graph.setdefault(owner, set()).add(target)
    return {name: frozenset(targets) for name, targets in sorted(graph.items())}
