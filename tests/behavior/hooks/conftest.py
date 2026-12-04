"""Fixtures for hook behaviour tests: run real handlers in-process or through ``sh pa``.

* ``run_event(event, payload, modules=..., environ=...)`` runs the real handler through
  :func:`run_hook` with deterministic fake analyzers (the real ones are built by other
  agents and evolve independently) and returns ``(exit code, stdout, seconds)``.
* ``launch(event, payload, environ=...)`` runs ``sh scripts/pa hook <event>`` in a
  subprocess with the real interpreter, launcher and analyzers.
* ``analyzers`` builds the fake analyzer modules used in-process.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import time
import types
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from pragmatic_arch.core.model import Finding, Severity
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.hooks import findings as fx
from pragmatic_arch.hooks import runtime

SCRIPTS = Path(__file__).resolve().parents[3] / "plugins" / "pragmatic-arch" / "scripts"
LAUNCHER = SCRIPTS / "pa"
NOW = "2026-01-15T12:00:00Z"
AWS_KEY = "AKIA" + "Q7ZRN2LTWB5XKJ3M"
GH_TOKEN = "ghp_" + "Zq7Lm2Xv9Rt4Wp8Ks3Nd6Yb1Hc5Jf0Ga" + "1234"
CANARIES = (AWS_KEY, GH_TOKEN)

SECRET = Rule(
    "SEC-SECRET-AWS",
    "exposed-secret",
    Severity.HIGH,
    8,
    "AWS access key in source.",
    "Load it from the environment or a secret manager and rotate the key.",
)
LOG = Rule(
    "SEC-LOG-PII",
    "sensitive-data-in-logs",
    Severity.MEDIUM,
    8,
    "Sensitive field logged.",
    "Log identifiers, not personal data.",
)
BOUNDARY = Rule(
    "MOD-INTERNAL-IMPORT",
    "boundary-violation",
    Severity.HIGH,
    4,
    "billing imports catalog internals.",
    "Call catalog's public API or react to its events.",
)

Runner = Callable[..., tuple[int, str, float]]


def _scan(path: str, text: str, *, min_precision: str = "H") -> tuple[Finding, ...]:
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        if AWS_KEY in line or GH_TOKEN in line:
            found.append(SECRET.at(path, number, evidence=line, message=f"Key {line} found."))
        if "logger.info(user.email" in line and min_precision != "H":
            found.append(LOG.at(path, number, evidence=line))
    return tuple(found)


def _check_file(rel: str, text: str, modules: object, cfg: object) -> tuple[Finding, ...]:
    return tuple(
        BOUNDARY.at(rel, n, evidence=line)
        for n, line in enumerate(text.splitlines(), 1)
        if "catalog.internal" in line
    )


def _check_command(cmd: str) -> tuple[str, str] | None:
    if cmd.startswith("git add") and ".env" in cmd:
        return ("deny", f"staging secret files is blocked: {cmd}")
    if "| sh" in cmd:
        return ("ask", f"pipes a download into a shell: {cmd}")
    return None


def _infra(path: str, old: str, new: str) -> tuple[str, ...]:
    return tuple(c for c in ("redis", "kafka") if c in new and c not in old)


@pytest.fixture
def analyzers() -> dict[str, types.ModuleType]:
    """Fake analyzer modules keyed by module name."""

    def module(name: str, **attrs: object) -> types.ModuleType:
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        return mod

    return {
        fx.SECURITY: module(fx.SECURITY, scan_text=_scan),
        fx.BASH_GUARD: module(fx.BASH_GUARD, check_command=_check_command),
        fx.MODULES: module(fx.MODULES, check_file=_check_file),
        fx.DEPLOYMENT: module(fx.DEPLOYMENT, infra_additions=_infra),
        fx.JOURNEY: module(fx.JOURNEY, status=lambda _root, _cfg: {"next_step": 2}),
    }


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    """Plugin data directory for one test."""
    return tmp_path / "plugin-data"


@pytest.fixture
def run_event(data_dir: Path, analyzers: dict[str, types.ModuleType]) -> Runner:
    """Run a real handler in-process; returns ``(code, stdout, seconds)``."""

    def _run(
        event: str,
        payload: object,
        *,
        modules: Mapping[str, types.ModuleType] | None = None,
        environ: Mapping[str, str] | None = None,
        raw: bytes | None = None,
    ) -> tuple[int, str, float]:
        table = dict(analyzers if modules is None else modules)

        def importer(name: str) -> types.ModuleType:
            if name in table:
                return table[name]
            if name.startswith(("pragmatic_arch.analyzers", "pragmatic_arch.journey")):
                raise ModuleNotFoundError(name)
            return importlib.import_module(name)

        import io

        stdin = io.BytesIO(raw if raw is not None else json.dumps(payload).encode())
        out = io.StringIO()
        env = {"PRAGMATIC_ARCH_HOME": str(data_dir), "PRAGMATIC_ARCH_NOW": NOW, **(environ or {})}
        started = time.monotonic()
        code = runtime.run_hook(
            runtime.load_handler(event),
            stdin=stdin,
            stdout=out,
            env=env,
            clock=time.monotonic,
            event=event,
            import_module=importer,
            watchdog=lambda _budget, _on_timeout: lambda: None,
        )
        return code, out.getvalue(), time.monotonic() - started

    return _run


@pytest.fixture
def launch(data_dir: Path, tmp_path: Path) -> Callable[..., subprocess.CompletedProcess[str]]:
    """Run ``sh scripts/pa hook <event>`` with the real launcher and analyzers."""

    def _launch(
        event: str,
        payload: object,
        *,
        environ: Mapping[str, str] | None = None,
        raw: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(tmp_path / "home"),
            "PRAGMATIC_ARCH_HOME": str(data_dir),
            "PRAGMATIC_ARCH_NOW": NOW,
            "PRAGMATIC_ARCH_PYTHON": sys.executable,
            **(environ or {}),
        }
        return subprocess.run(
            ["sh", str(LAUNCHER), "hook", event],
            input=raw if raw is not None else json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            check=False,
        )

    return _launch


def _real_helper(module: str, name: str) -> bool:
    """Tell whether a real analyzer helper is importable right now."""
    try:
        return callable(getattr(importlib.import_module(module), name, None))
    except Exception:
        return False


@pytest.fixture
def kit() -> types.SimpleNamespace:
    """Canary secrets, the fixed clock and a probe for real analyzer helpers."""
    return types.SimpleNamespace(
        AWS_KEY=AWS_KEY,
        GH_TOKEN=GH_TOKEN,
        CANARIES=CANARIES,
        NOW=NOW,
        ready=_real_helper,
        SCRIPTS=SCRIPTS,
    )
