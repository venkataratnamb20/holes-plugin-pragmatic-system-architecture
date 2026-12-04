"""Fixtures for hook handler unit tests: a HookEnv factory with fake analyzer modules.

``make_env(modules={...})`` returns a :class:`HookEnv` whose importer serves the given
fake modules and refuses every other ``pragmatic_arch.analyzers.*`` /
``pragmatic_arch.journey`` import, so handler tests never depend on analyzers that
other agents are still building.
"""

from __future__ import annotations

import importlib
import types
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from pragmatic_arch.core.model import Severity
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.hooks.io import HookEnv

NOW = 1_768_478_400.0  # 2026-01-15T12:00:00Z

SECRET_RULE = Rule(
    "SEC-SECRET-AWS",
    "exposed-secret",
    Severity.HIGH,
    8,
    "AWS access key in source.",
    "Load it from the environment or a secret manager and rotate the key.",
)
SQLI_RULE = Rule(
    "SEC-SQLI-PY",
    "sql-injection",
    Severity.HIGH,
    8,
    "SQL built by string interpolation.",
    "Use parameterised queries.",
)
LOG_RULE = Rule(
    "SEC-LOG-PII",
    "sensitive-data-in-logs",
    Severity.MEDIUM,
    8,
    "Sensitive field logged.",
    "Log identifiers, not personal data.",
)
BOUNDARY_RULE = Rule(
    "MOD-INTERNAL-IMPORT",
    "boundary-violation",
    Severity.HIGH,
    4,
    "billing imports catalog internals.",
    "Call catalog's public API or react to its events.",
)
MIGRATION_RULE = Rule(
    "REL-BREAKING-MIGRATION",
    "breaking-migration",
    Severity.HIGH,
    5,
    "Column dropped in one step.",
    "Use expand/contract over two releases.",
)
PITFALL_RULE = Rule(
    "TST-FLAKY-MARKER",
    "flaky-test-marker",
    Severity.MEDIUM,
    6,
    "Retry marker hides flakiness.",
    "Fix the cause instead of retrying.",
)
LOW_RULE = Rule("SEC-LOW-X", "xss", Severity.LOW, 8, "Low finding.", "Low fix.")

AWS_KEY = "AKIA" + "Q7ZRN2LTWB5XKJ3M"
"""A syntactically valid, fake AWS key used as a canary."""

ISOLATED = ("pragmatic_arch.analyzers", "pragmatic_arch.journey")

EnvFactory = Callable[..., HookEnv]


def fake_module(name: str, **attrs: object) -> types.ModuleType:
    """Build a fake module with the given attributes."""
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    """Plugin data directory used by the env factory."""
    return tmp_path / "plugin-data"


@pytest.fixture
def make_env(data_dir: Path) -> EnvFactory:
    """Return a HookEnv factory.

    Keyword args: ``modules`` (name → fake module), ``environ`` (extra variables),
    ``now`` (epoch seconds), ``expired`` (soft budget already used up).
    """

    def _make(
        *,
        modules: Mapping[str, types.ModuleType] | None = None,
        environ: Mapping[str, str] | None = None,
        now: float = NOW,
        expired: bool = False,
    ) -> HookEnv:
        table = dict(modules or {})

        def importer(name: str) -> types.ModuleType:
            if name in table:
                return table[name]
            if name.startswith(ISOLATED):
                raise ModuleNotFoundError(name)
            return importlib.import_module(name)

        merged = {"PRAGMATIC_ARCH_HOME": str(data_dir), **(environ or {})}
        return HookEnv(
            environ=merged,
            now=now,
            clock=lambda: 10.0 if expired else 0.0,
            deadline=5.0,
            import_module=importer,
        )

    return _make


@pytest.fixture
def kit() -> types.SimpleNamespace:
    """Rules, canary values and the fake-module builder for handler tests."""
    return types.SimpleNamespace(
        SECRET=SECRET_RULE,
        SQLI=SQLI_RULE,
        LOG=LOG_RULE,
        BOUNDARY=BOUNDARY_RULE,
        MIGRATION=MIGRATION_RULE,
        PITFALL=PITFALL_RULE,
        LOW=LOW_RULE,
        AWS_KEY=AWS_KEY,
        NOW=NOW,
        module=fake_module,
    )
