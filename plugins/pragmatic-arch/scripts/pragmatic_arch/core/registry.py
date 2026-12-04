"""Analyzer protocol and execution context (Strategy + Registry).

Each analyzer module under ``pragmatic_arch.analyzers`` exposes a module-level
``ANALYZER`` object satisfying :class:`Analyzer`; ``analyzers.load_analyzers`` is the
registry that discovers them. Side effects an analyzer may need (git, the clock) arrive
through :class:`Context` so analyzers stay deterministic under test.

Examples:
    >>> from datetime import datetime, timezone
    >>> def run(snap, cfg, ctx):
    ...     return AnalyzerResult("demo", (), {})
    >>> demo = SimpleAnalyzer("demo", 7, run)
    >>> demo.name, demo.step
    ('demo', 7)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from pragmatic_arch.core.gitio import GitRunner
from pragmatic_arch.core.model import AnalyzerResult

if TYPE_CHECKING:
    from pragmatic_arch.core.config import Config
    from pragmatic_arch.core.fs import RepoSnapshot


@dataclass(frozen=True)
class Context:
    """Injected side-effect providers for analyzers.

    Attributes:
        git: Git runner, or ``None`` when the project is not a git repository.
        now: Current time (timezone-aware UTC); never read the real clock in analyzers.
    """

    git: GitRunner | None
    now: datetime


class Analyzer(Protocol):
    """Strategy interface every analyzer implements.

    ``name`` and ``step`` are declared as read-only properties so plain attributes,
    frozen dataclass fields and class attributes all satisfy the protocol.
    """

    @property
    def name(self) -> str:
        """Analyzer name (equal to its module name, e.g. ``tests_shape``)."""
        ...

    @property
    def step(self) -> int:
        """Primary book step (1..8, 0 for extras)."""
        ...

    def __call__(self, snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
        """Analyze a snapshot.

        Args:
            snap: Repository snapshot.
            cfg: Project configuration.
            ctx: Injected git runner and clock.

        Returns:
            The analyzer's findings, metrics and non-fatal errors.
        """
        ...


AnalyzerFn = Callable[["RepoSnapshot", "Config", Context], AnalyzerResult]


@dataclass(frozen=True)
class SimpleAnalyzer:
    """Adapter turning a plain function into an :class:`Analyzer`.

    Attributes:
        name: Analyzer name.
        step: Primary book step.
        fn: Function implementing the analysis.
    """

    name: str
    step: int
    fn: AnalyzerFn

    def __call__(self, snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
        """Delegate to the wrapped function.

        Args:
            snap: Repository snapshot.
            cfg: Project configuration.
            ctx: Injected context.

        Returns:
            Whatever the wrapped function returns.
        """
        return self.fn(snap, cfg, ctx)
