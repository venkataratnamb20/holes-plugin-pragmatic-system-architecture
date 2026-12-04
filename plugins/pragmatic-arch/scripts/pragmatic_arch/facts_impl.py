"""``LazyFacts``: the production :class:`~pragmatic_arch.core.facts.Facts` (lazy proxy).

Wired by the review pipeline (the composition root) so every analyzer of one review
shares a single module map, a single import parse and a single ``git log``:

* ``module_map()`` → ``pragmatic_arch.lang.discovery.discover_modules(snap, cfg)``;
* ``imports()`` → ``pragmatic_arch.lang.imports.extract_all(snap)``;
* ``commits()`` → :func:`pragmatic_arch.core.gitio.log` over the last 365 days.

The ``lang`` package is built separately; while it is absent the facts fall back to the
modules declared in configuration and to no import edges. Any other failure is recorded
in :attr:`LazyFacts.errors` (surfaced by the review) and the same fallback is used, so a
broken parser never sinks a review.
"""

from __future__ import annotations

import importlib
import types
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import TypeVar

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.facts import ImportEdge, ModuleMap
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.gitio import Commit, GitError, GitRunner, log

DISCOVERY_MODULE = "pragmatic_arch.lang.discovery"
IMPORTS_MODULE = "pragmatic_arch.lang.imports"
HISTORY_DAYS = 365
MAX_COMMITS = 5000

ImportModule = Callable[[str], types.ModuleType]
T = TypeVar("T")


class LazyFacts:
    """Memoised facts for one snapshot (computed on first use, at most once each)."""

    def __init__(
        self,
        snap: RepoSnapshot,
        cfg: Config,
        git: GitRunner | None,
        *,
        now: datetime,
        import_module: ImportModule = importlib.import_module,
    ) -> None:
        """Prepare the facts without computing anything.

        Args:
            snap: Repository snapshot.
            cfg: Configuration.
            git: Git runner, or ``None`` outside a work tree.
            now: Injected clock (history window end).
            import_module: Importer for the optional ``lang`` modules.
        """
        self._snap = snap
        self._cfg = cfg
        self._git = git
        self._now = now
        self._import = import_module
        self._memo: dict[str, object] = {}
        self._errors: list[str] = []

    @property
    def errors(self) -> tuple[str, ...]:
        """Problems met while computing facts (for the review's pipeline errors).

        Returns:
            Error messages in occurrence order.
        """
        return tuple(self._errors)

    def _memoised(self, key: str, compute: Callable[[], T]) -> T:
        """Compute a fact once.

        Args:
            key: Fact name.
            compute: Producer.

        Returns:
            The cached or freshly computed value.
        """
        if key not in self._memo:
            self._memo[key] = compute()
        return self._memo[key]  # type: ignore[return-value]

    def _call_lang(
        self, module_name: str, call: Callable[[types.ModuleType], object], fallback: object
    ) -> object:
        """Call an optional ``lang`` entry point, recording failures.

        Args:
            module_name: Dotted module name.
            call: Invokes the entry point on the imported module.
            fallback: Value returned when the module is absent or fails.

        Returns:
            The entry point's result, or ``fallback``.
        """
        try:
            return call(self._import(module_name))
        except ModuleNotFoundError as exc:
            if exc.name in (module_name, module_name.rsplit(".", 1)[0]):
                return fallback  # the lang package is not built yet
            self._errors.append(f"{module_name}: {type(exc).__name__}: {exc}")
        except Exception as exc:  # a broken parser must not sink the review
            self._errors.append(f"{module_name} failed: {type(exc).__name__}: {exc}")
        return fallback

    def _discover(self) -> ModuleMap:
        """Run module discovery with the configured map as fallback.

        Returns:
            The module map.
        """
        fallback = ModuleMap.from_config(self._cfg)
        found = self._call_lang(
            DISCOVERY_MODULE, lambda m: m.discover_modules(self._snap, self._cfg), fallback
        )
        if isinstance(found, ModuleMap):
            return found
        kind = type(found).__name__
        self._errors.append(f"{DISCOVERY_MODULE}.discover_modules returned {kind}, not ModuleMap")
        return fallback

    def _extract(self) -> Mapping[str, tuple[ImportEdge, ...]]:
        """Extract import edges once for the whole snapshot.

        Returns:
            Edges per source file (empty when unavailable).
        """
        empty: Mapping[str, tuple[ImportEdge, ...]] = {}
        found = self._call_lang(IMPORTS_MODULE, lambda m: m.extract_all(self._snap), empty)
        if isinstance(found, Mapping):
            return found
        kind = type(found).__name__
        self._errors.append(f"{IMPORTS_MODULE}.extract_all returned {kind}, not a mapping")
        return empty

    def _history(self) -> tuple[Commit, ...]:
        """Read the shared history window.

        Returns:
            Commits of the last :data:`HISTORY_DAYS` days (empty without git).
        """
        if self._git is None:
            return ()
        since = int((self._now - timedelta(days=HISTORY_DAYS)).timestamp())
        try:
            return log(self._git, max_commits=MAX_COMMITS, since_epoch=since)
        except GitError as exc:
            self._errors.append(f"git log failed: {exc}")
            return ()

    def module_map(self) -> ModuleMap:
        """Return the module map (discovered, else configured).

        Returns:
            The memoised module map.
        """
        return self._memoised("module_map", self._discover)

    def imports(self) -> Mapping[str, tuple[ImportEdge, ...]]:
        """Return import edges per source file.

        Returns:
            The memoised edges.
        """
        return self._memoised("imports", self._extract)

    def commits(self) -> tuple[Commit, ...]:
        """Return the shared git history.

        Returns:
            The memoised commits, newest first.
        """
        return self._memoised("commits", self._history)
