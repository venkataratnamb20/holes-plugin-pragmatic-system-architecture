"""Analyzer specification and execution context (Strategy + Registry).

Each module ``pragmatic_arch.analyzers.<name>`` exports ``ANALYZER: AnalyzerSpec``. The
registry (``pragmatic_arch.analyzers.load_analyzers``) validates the specs and orders
them by ``requires``; the review pipeline runs them in that order and hands each one a
:class:`Context` whose ``results`` already contains its prerequisites' results.
Analyzers never import each other: cross-analyzer information flows only through
``ctx.results`` and the shared, lazily computed ``ctx.facts``.

Side effects analyzers may need (git, the clock, a deadline) arrive through the context
so analyzers stay deterministic under test.

Examples:
    >>> spec = AnalyzerSpec("demo", (2, 7), (), lambda s, c, x: AnalyzerResult("demo", (), {}))
    >>> spec.step, spec.requires
    (2, ())
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING

from pragmatic_arch.core.facts import EMPTY_FACTS, Facts
from pragmatic_arch.core.gitio import GitRunner
from pragmatic_arch.core.model import AnalyzerResult
from pragmatic_arch.core.rules import Rule

if TYPE_CHECKING:
    from pragmatic_arch.core.config import Config
    from pragmatic_arch.core.fs import RepoSnapshot


def _no_results() -> Mapping[str, AnalyzerResult]:
    """Return an empty read-only results mapping (dataclass default factory).

    Returns:
        Empty mapping.
    """
    return MappingProxyType({})


@dataclass(frozen=True)
class Context:
    """Injected side-effect providers and cross-analyzer inputs.

    Attributes:
        now: Current time (timezone-aware UTC); never read the real clock in analyzers.
        git: Git runner, or ``None`` when the project is not a git repository.
        facts: Shared lazy facts (module map, imports, commits).
        results: Results of analyzers that already ran (prerequisites first).
        deadline: Monotonic time after which the analyzer should stop and return a
            partial result (``metrics["partial"] = True`` plus an ``errors`` entry).
        clock: Monotonic clock the deadline refers to.
    """

    now: datetime
    git: GitRunner | None = None
    facts: Facts = EMPTY_FACTS
    results: Mapping[str, AnalyzerResult] = field(default_factory=_no_results)
    deadline: float | None = None
    clock: Callable[[], float] = field(default=time.monotonic, compare=False, repr=False)

    def expired(self) -> bool:
        """Tell whether the analyzer's deadline has passed.

        Returns:
            ``True`` once ``clock() >= deadline``; always ``False`` without a deadline.
        """
        return self.deadline is not None and self.clock() >= self.deadline


AnalyzerFn = Callable[["RepoSnapshot", "Config", Context], AnalyzerResult]


def _no_thresholds() -> Mapping[str, float]:
    """Return an empty read-only thresholds mapping (dataclass default factory).

    Returns:
        Empty mapping.
    """
    return MappingProxyType({})


@dataclass(frozen=True)
class AnalyzerSpec:
    """Everything the registry and the review need to know about one analyzer.

    Attributes:
        name: Analyzer name; must equal its module name (``tests_shape``).
        steps: Book steps it covers (first one is the primary step).
        rules: Every rule it can report (ids unique across all analyzers).
        run: The analysis function.
        requires: Analyzers whose results it reads from ``ctx.results``.
        needs_git: Skip (with an error entry) when the project has no git history.
        budget_s: Time budget; ``ctx.deadline`` is set from it.
        thresholds: Its default thresholds (overridable in ``.pragmatic-arch.json``).
    """

    name: str
    steps: tuple[int, ...]
    rules: tuple[Rule, ...]
    run: AnalyzerFn
    requires: tuple[str, ...] = ()
    needs_git: bool = False
    budget_s: float = 10.0
    thresholds: Mapping[str, float] = field(default_factory=_no_thresholds)

    @property
    def step(self) -> int:
        """Return the primary book step.

        Returns:
            ``steps[0]`` (0 when no step is declared).
        """
        return self.steps[0] if self.steps else 0

    def __call__(self, snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
        """Run the analysis.

        Args:
            snap: Repository snapshot.
            cfg: Configuration.
            ctx: Context.

        Returns:
            Whatever :attr:`run` returns.
        """
        return self.run(snap, cfg, ctx)

    def rule(self, rule_id: str) -> Rule:
        """Look up one of this analyzer's rules.

        Args:
            rule_id: Rule id.

        Returns:
            The rule.

        Raises:
            KeyError: When the analyzer has no such rule.
        """
        for candidate in self.rules:
            if candidate.id == rule_id:
                return candidate
        raise KeyError(rule_id)

    def threshold(self, cfg: Config, key: str) -> float:
        """Resolve a threshold: project config (incl. core defaults) over the spec default.

        Args:
            cfg: Configuration.
            key: Threshold name declared in :attr:`thresholds`.

        Returns:
            The value.

        Raises:
            KeyError: When neither the config nor the spec defines ``key``.
        """
        return cfg.thresholds.get(key, self.thresholds[key])


Analyzer = AnalyzerSpec
"""Backward-compatible name for :class:`AnalyzerSpec`."""


def SimpleAnalyzer(name: str, step: int, fn: AnalyzerFn) -> AnalyzerSpec:  # noqa: N802
    """Wrap a plain function as a rule-less analyzer (backward-compatible helper).

    Args:
        name: Analyzer name.
        step: Primary book step.
        fn: Analysis function.

    Returns:
        An :class:`AnalyzerSpec` with no rules.
    """
    return AnalyzerSpec(name, (step,), (), fn)
