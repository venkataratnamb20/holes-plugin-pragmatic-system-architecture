"""ReDoS budget: every module-level compiled regex stays fast on adversarial input.

Analyzers run regexes over whole files (CI configs, manifests, sources). A pattern such as
``(?m)^\\s*X`` is quadratic on runs of blank lines because ``\\s*`` spans newlines, and a
regex cannot be interrupted by the review deadline, so a 1 MB blank-ish file stalls the
whole review. This suite walks every module's globals (including tuples, mappings and
frozen-dataclass rule tables), finds each compiled :class:`re.Pattern`, and asserts that
``pattern.search`` finishes within :data:`BUDGET_S` on each adversarial input.

Modules owned by other teams (``core``, ``analyzers.security``) are scanned read-only; a
pattern there that is known to blow the budget is marked ``xfail`` naming its module.
"""

from __future__ import annotations

import dataclasses
import importlib
import pkgutil
import re
import time
import types
from collections.abc import Iterator
from typing import NamedTuple

import pytest

BUDGET_S = 0.5
PROBE_DIVISOR = 10

OWNED_PACKAGES = (
    "pragmatic_arch.analyzers.release",
    "pragmatic_arch.analyzers.deployment",
    "pragmatic_arch.analyzers.modules",
    "pragmatic_arch.analyzers.database",
    "pragmatic_arch.analyzers.messaging",
    "pragmatic_arch.analyzers.tests_shape",
    "pragmatic_arch.analyzers.history",
    "pragmatic_arch.analyzers.domain_model",
    "pragmatic_arch.analyzers.holism",
    "pragmatic_arch.lang",
    "pragmatic_arch.domain",
)
# Scanned first so a pattern imported from core/security is attributed to its owner.
READ_ONLY_PACKAGES = ("pragmatic_arch.core", "pragmatic_arch.analyzers.security")

# Patterns in modules this suite's owner does not own that are known to blow the budget.
# Keyed by (module, global path). Remove an entry once its owner fixes the pattern.
KNOWN_SLOW_ELSEWHERE: frozenset[tuple[str, str]] = frozenset()

ADVERSARIAL: dict[str, str] = {
    "newlines": "\n" * 100_000,
    "space-newline": " \n" * 50_000,
    "tabs": "\t" * 100_000,
    "letters": "a" * 100_000,
    "dashes": "-" * 100_000,
}

_LEAVES = (str, bytes, int, float, bool, type(None), types.ModuleType, type)
_MAX_DEPTH = 6


class Case(NamedTuple):
    """One module-level pattern to time."""

    module: str
    path: str
    pattern: re.Pattern[str]


def _patterns_in(value: object, path: str, depth: int = 0) -> Iterator[tuple[str, re.Pattern[str]]]:
    """Yield ``(path, pattern)`` for every compiled str pattern reachable from ``value``."""
    if isinstance(value, re.Pattern):
        if isinstance(value.pattern, str):
            yield path, value
        return
    if depth >= _MAX_DEPTH or isinstance(value, _LEAVES) or callable(value):
        return
    if isinstance(value, (tuple, list, frozenset, set)):
        items = sorted(value, key=repr) if isinstance(value, (frozenset, set)) else value
        for index, item in enumerate(items):
            yield from _patterns_in(item, f"{path}[{index}]", depth + 1)
    elif isinstance(value, (dict, types.MappingProxyType)):
        for key, item in value.items():
            yield from _patterns_in(key, f"{path}{{key {key!r}}}", depth + 1)
            yield from _patterns_in(item, f"{path}[{key!r}]", depth + 1)
    elif dataclasses.is_dataclass(value):
        for field in dataclasses.fields(value):
            yield from _patterns_in(getattr(value, field.name), f"{path}.{field.name}", depth + 1)


def _modules(package: str) -> Iterator[types.ModuleType]:
    """Import ``package`` and, when it is a package, every submodule under it."""
    root = importlib.import_module(package)
    yield root
    for info in pkgutil.walk_packages(getattr(root, "__path__", []), f"{package}."):
        yield importlib.import_module(info.name)


def _collect() -> list[Case]:
    """Collect every distinct module-level pattern, attributed to the first module seen."""
    seen: set[int] = set()
    cases: list[Case] = []
    for package in (*READ_ONLY_PACKAGES, *OWNED_PACKAGES):
        for module in _modules(package):
            for name, value in sorted(vars(module).items()):
                for path, pattern in _patterns_in(value, name):
                    if id(pattern) not in seen:
                        seen.add(id(pattern))
                        cases.append(Case(module.__name__, path, pattern))
    return cases


def _owned(module: str) -> bool:
    return module.startswith(OWNED_PACKAGES)


def _elapsed(pattern: re.Pattern[str], text: str) -> float:
    start = time.perf_counter()
    pattern.search(text)
    return time.perf_counter() - start


def _over_budget(pattern: re.Pattern[str], text: str) -> float | None:
    """Return the time a search took if it blew the budget, else ``None``.

    A probe on a tenth of the input runs first: a linear search there takes a tenth of
    the budget at most, so a slower probe proves super-linear growth without paying for
    a full (possibly minutes-long, uninterruptible) quadratic search.
    """
    probe = _elapsed(pattern, text[: len(text) // PROBE_DIVISOR])
    if probe > BUDGET_S / PROBE_DIVISOR:
        return probe
    full = _elapsed(pattern, text)
    return full if full > BUDGET_S else None


CASES = _collect()


def _param(case: Case) -> object:
    case_id = f"{case.module.removeprefix('pragmatic_arch.')}:{case.path}"
    if (case.module, case.path) in KNOWN_SLOW_ELSEWHERE and not _owned(case.module):
        reason = f"{case.module}: owned elsewhere (FIX-A), quadratic on adversarial input"
        return pytest.param(case, id=case_id, marks=pytest.mark.xfail(reason=reason, strict=False))
    return pytest.param(case, id=case_id)


def test_known_slow_entries_name_modules_this_suite_does_not_own() -> None:
    assert all(not _owned(module) for module, _ in KNOWN_SLOW_ELSEWHERE)


def test_walker_finds_patterns_in_every_package_and_inside_rule_tables() -> None:
    labels = {(case.module, case.path) for case in CASES}
    for package in (*READ_ONLY_PACKAGES, *OWNED_PACKAGES):
        assert any(module.startswith(package) for module, _ in labels), package
    # A pattern nested in a tuple of frozen dataclasses is found.
    assert ("pragmatic_arch.analyzers.release", "_STRATEGY_PATTERNS[5].regex") in labels
    # A pattern nested in a mapping is found.
    assert any(path.startswith("_VERSIONED[") for _, path in labels)


def test_budget_harness_flags_a_quadratic_pattern() -> None:
    quadratic = re.compile(r"(?m)^\s*never-here")
    assert _over_budget(quadratic, ADVERSARIAL["newlines"]) is not None
    assert _over_budget(re.compile(r"(?m)^[ \t]*never-here"), ADVERSARIAL["newlines"]) is None


@pytest.mark.parametrize("case", [_param(case) for case in CASES])
def test_module_level_pattern_search_is_fast_on_adversarial_input(case: Case) -> None:
    slow = {
        name: seconds
        for name, text in ADVERSARIAL.items()
        if (seconds := _over_budget(case.pattern, text)) is not None
    }
    assert not slow, f"{case.module}.{case.path} {case.pattern.pattern!r} too slow: {slow}"
