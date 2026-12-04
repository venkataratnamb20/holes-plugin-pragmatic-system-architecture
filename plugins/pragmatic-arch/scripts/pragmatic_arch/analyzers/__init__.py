"""Analyzer registry: discovers ``ANALYZER`` objects in ``pragmatic_arch.analyzers.<name>``.

Each analyzer lives in its own module (built and owned independently) and exposes a
module-level ``ANALYZER`` satisfying :class:`~pragmatic_arch.core.registry.Analyzer`.
Loading never raises: a module that is missing, fails to import, or exposes an invalid
``ANALYZER`` is skipped and described in the returned error list, which keeps partial
builds and broken plugins from taking the whole review down (Registry pattern).

Examples:
    >>> found, errors = load_analyzers_with_errors(["no_such_analyzer"])
    >>> found, errors[0].split(":")[0]
    ((), 'no_such_analyzer')
"""

from __future__ import annotations

import importlib
import types
from collections.abc import Callable, Iterable

from pragmatic_arch.core.registry import Analyzer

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
"""Analyzer module names, in the order the review runs them."""

ImportModule = Callable[[str], types.ModuleType]
_import: ImportModule = importlib.import_module


def normalise_name(name: str) -> str:
    """Normalise a user-supplied analyzer name (``Tests-Shape`` → ``tests_shape``).

    Args:
        name: Name as typed on the command line.

    Returns:
        The module-style name.
    """
    return name.strip().lower().replace("-", "_")


def _is_analyzer(obj: object) -> bool:
    """Duck-type check for the :class:`Analyzer` protocol.

    Args:
        obj: Candidate ``ANALYZER`` object.

    Returns:
        ``True`` when it has a string ``name``, an int ``step`` and is callable.
    """
    return (
        isinstance(getattr(obj, "name", None), str)
        and isinstance(getattr(obj, "step", None), int)
        and callable(obj)
    )


def _load_one(name: str, import_module: ImportModule) -> Analyzer | str:
    """Import one analyzer module and fetch its ``ANALYZER``.

    Args:
        name: Analyzer module name.
        import_module: Module importer.

    Returns:
        The analyzer, or an error message.
    """
    try:
        module = import_module(f"{__name__}.{name}")
    except ImportError as exc:
        return f"{name}: not available ({exc})"
    except Exception as exc:  # a broken analyzer module must not stop the others
        return f"{name}: failed to import ({type(exc).__name__}: {exc})"
    analyzer = getattr(module, "ANALYZER", None)
    if analyzer is None:
        return f"{name}: module has no ANALYZER"
    if not _is_analyzer(analyzer):
        return f"{name}: ANALYZER must have name, step and be callable"
    return analyzer  # type: ignore[no-any-return]


def load_analyzers_with_errors(
    names: Iterable[str] | None = None, *, import_module: ImportModule | None = None
) -> tuple[tuple[Analyzer, ...], tuple[str, ...]]:
    """Load analyzers by module name, collecting problems instead of raising.

    Args:
        names: Analyzer names (aliases with dashes accepted, duplicates ignored); all
            of :data:`ANALYZER_MODULES` when ``None``.
        import_module: Module importer (injected in tests).

    Returns:
        ``(analyzers in request order, error messages)``.
    """
    importer = import_module or _import
    requested = ANALYZER_MODULES if names is None else tuple(normalise_name(n) for n in names)
    found: list[Analyzer] = []
    errors: list[str] = []
    for name in dict.fromkeys(requested):
        if name not in ANALYZER_MODULES:
            errors.append(f"{name}: unknown analyzer (choose from {', '.join(ANALYZER_MODULES)})")
            continue
        loaded = _load_one(name, importer)
        if isinstance(loaded, str):
            errors.append(loaded)
        else:
            found.append(loaded)
    return tuple(found), tuple(errors)


def load_analyzers(names: Iterable[str] | None = None) -> tuple[Analyzer, ...]:
    """Load analyzers, silently skipping unavailable ones (see the ``_with_errors`` form).

    Args:
        names: Analyzer names; all of :data:`ANALYZER_MODULES` when ``None``.

    Returns:
        The loaded analyzers in request order.
    """
    return load_analyzers_with_errors(names)[0]
