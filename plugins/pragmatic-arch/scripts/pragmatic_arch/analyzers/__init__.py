"""Analyzer registry: loads ``ANALYZER: AnalyzerSpec`` from ``pragmatic_arch.analyzers.<name>``.

Loading is strict about contracts and tolerant about absence:

* a module that does not exist (``ModuleNotFoundError`` whose ``name`` is exactly the
  target module) is skipped with a "not available" entry, which keeps partial builds
  usable;
* any other import failure, a missing or wrongly typed ``ANALYZER``, a name that differs
  from the module name, or a rule id already used by another analyzer is reported as an
  error and the analyzer is dropped;
* with ``PRAGMATIC_ARCH_STRICT_REGISTRY=1`` (CI) every such problem raises
  :class:`RegistryError` instead.

Analyzers are returned in dependency order: prerequisites named in ``requires`` come
first (Kahn's algorithm, ties broken by :data:`ANALYZER_MODULES` order); requesting an
analyzer also loads its prerequisites (Registry + Strategy patterns).

Examples:
    >>> found, errors = load_analyzers_with_errors(["no_such_analyzer"], strict=False)
    >>> found, errors[0].split(":")[0]
    ((), 'no_such_analyzer')
"""

from __future__ import annotations

import heapq
import importlib
import os
import types
from collections.abc import Callable, Iterable, Mapping, Sequence

from pragmatic_arch.core.registry import AnalyzerSpec

ANALYZER_MODULES: tuple[str, ...] = (
    "modules",
    "database",
    "messaging",
    "deployment",
    "release",
    "tests_shape",
    "history",
    "security",
    "domain_model",
    "holism",
)
"""Analyzer module names, in the order the review prefers to run them."""

STRICT_ENV = "PRAGMATIC_ARCH_STRICT_REGISTRY"

ImportModule = Callable[[str], types.ModuleType]
_import: ImportModule = importlib.import_module


class RegistryError(RuntimeError):
    """Raised in strict mode when an analyzer cannot be loaded or violates the contract."""


def normalise_name(name: str) -> str:
    """Normalise a user-supplied analyzer name (``Tests-Shape`` → ``tests_shape``).

    Args:
        name: Name as typed on the command line.

    Returns:
        The module-style name.
    """
    return name.strip().lower().replace("-", "_")


def strict_from_env(env: Mapping[str, str]) -> bool:
    """Tell whether strict registry mode is requested.

    Args:
        env: Environment mapping.

    Returns:
        ``True`` when ``PRAGMATIC_ARCH_STRICT_REGISTRY`` is ``1``, ``true`` or ``yes``.
    """
    return env.get(STRICT_ENV, "").strip().lower() in {"1", "true", "yes"}


def _load_one(name: str, import_module: ImportModule) -> AnalyzerSpec | str:
    """Import one analyzer module and fetch its ``ANALYZER``.

    Args:
        name: Analyzer module name.
        import_module: Module importer.

    Returns:
        The spec, or an error message.
    """
    target = f"{__name__}.{name}"
    try:
        module = import_module(target)
    except ModuleNotFoundError as exc:
        if exc.name == target:
            return f"{name}: not available ({exc})"
        return f"{name}: failed to import ({type(exc).__name__}: {exc})"
    except Exception as exc:  # a broken analyzer module must not stop the others
        return f"{name}: failed to import ({type(exc).__name__}: {exc})"
    spec = getattr(module, "ANALYZER", None)
    if not isinstance(spec, AnalyzerSpec):
        return f"{name}: ANALYZER must be an AnalyzerSpec (got {type(spec).__name__})"
    if spec.name != name:
        return f"{name}: ANALYZER.name is {spec.name!r}, expected {name!r}"
    return spec


def _with_prerequisites(
    requested: Sequence[str], import_module: ImportModule, errors: list[str]
) -> dict[str, AnalyzerSpec]:
    """Load requested analyzers plus (transitively) the analyzers they require.

    Args:
        requested: Analyzer names in request order.
        import_module: Module importer.
        errors: Error sink (appended to).

    Returns:
        Loaded specs by name, in load order.
    """
    loaded: dict[str, AnalyzerSpec] = {}
    seen: set[str] = set()
    queue = list(requested)
    while queue:
        name = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)
        if name not in ANALYZER_MODULES:
            choices = ", ".join(ANALYZER_MODULES)
            errors.append(f"{name}: unknown analyzer (choose from {choices})")
            continue
        result = _load_one(name, import_module)
        if isinstance(result, str):
            errors.append(result)
            continue
        loaded[name] = result
        queue.extend(result.requires)
    return loaded


def _drop_duplicate_rules(specs: dict[str, AnalyzerSpec], errors: list[str]) -> None:
    """Drop analyzers that reuse a rule id already claimed by an earlier analyzer.

    Args:
        specs: Loaded specs (mutated).
        errors: Error sink (appended to).
    """
    owners: dict[str, str] = {}
    for name in list(specs):
        ids = [rule.id for rule in specs[name].rules]
        clash = next((rid for rid in ids if rid in owners or ids.count(rid) > 1), None)
        if clash is not None:
            owner = owners.get(clash, name)
            errors.append(f"{name}: rule id {clash} is already defined by {owner}")
            del specs[name]
            continue
        owners.update(dict.fromkeys(ids, name))


def _topo_order(specs: Mapping[str, AnalyzerSpec], errors: list[str]) -> list[AnalyzerSpec]:
    """Order specs so prerequisites run first (stable Kahn's algorithm).

    Args:
        specs: Loaded specs.
        errors: Error sink for missing prerequisites and cycles.

    Returns:
        Specs in execution order; cycle members are appended in preferred order.
    """
    rank = {name: ANALYZER_MODULES.index(name) for name in specs}
    deps: dict[str, set[str]] = {}
    for name, spec in specs.items():
        for req in spec.requires:
            if req not in specs:
                errors.append(f"{name}: requires {req}, which is unavailable")
        deps[name] = {r for r in spec.requires if r in specs and r != name}
    dependents: dict[str, set[str]] = {name: set() for name in specs}
    for name, reqs in deps.items():
        for req in reqs:
            dependents[req].add(name)
    ready = [(rank[n], n) for n, reqs in deps.items() if not reqs]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        _, name = heapq.heappop(ready)
        order.append(name)
        for child in dependents[name]:
            deps[child].discard(name)
            if not deps[child]:
                heapq.heappush(ready, (rank[child], child))
    stuck = sorted((n for n in specs if n not in order), key=rank.__getitem__)
    if stuck:
        errors.append(f"requires cycle between: {', '.join(stuck)}")
    return [specs[n] for n in (*order, *stuck)]


def load_analyzers_with_errors(
    names: Iterable[str] | None = None,
    *,
    import_module: ImportModule | None = None,
    strict: bool | None = None,
) -> tuple[tuple[AnalyzerSpec, ...], tuple[str, ...]]:
    """Load, validate and order analyzers, collecting problems.

    Args:
        names: Analyzer names (dash aliases accepted); all of :data:`ANALYZER_MODULES`
            when ``None``. Prerequisites are added automatically.
        import_module: Module importer (injected in tests).
        strict: Raise instead of collecting errors; defaults to
            ``PRAGMATIC_ARCH_STRICT_REGISTRY``.

    Returns:
        ``(analyzers in execution order, error messages)``.

    Raises:
        RegistryError: In strict mode, when any problem was found.
    """
    importer = import_module or _import
    is_strict = strict_from_env(os.environ) if strict is None else strict
    requested = ANALYZER_MODULES if names is None else tuple(normalise_name(n) for n in names)
    errors: list[str] = []
    specs = _with_prerequisites(list(dict.fromkeys(requested)), importer, errors)
    _drop_duplicate_rules(specs, errors)
    ordered = _topo_order(specs, errors)
    if errors and is_strict:
        raise RegistryError("; ".join(errors))
    return tuple(ordered), tuple(errors)


def load_analyzers(names: Iterable[str] | None = None) -> tuple[AnalyzerSpec, ...]:
    """Load analyzers, dropping unavailable ones (see the ``_with_errors`` form).

    Args:
        names: Analyzer names; all of :data:`ANALYZER_MODULES` when ``None``.

    Returns:
        The loaded analyzers in execution order.

    Raises:
        RegistryError: In strict mode, when any problem was found.
    """
    return load_analyzers_with_errors(names)[0]
