"""End-to-end ReDoS budget: analyzers stay fast on large blank-ish config and source files.

A 1 MB file of blank lines (a generated manifest, a mangled CI config) used to stall the
review for minutes because line-anchored regexes such as ``(?m)^\\s*X`` are quadratic on
runs of newlines, and a running regex cannot be interrupted by the analyzer deadline.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

import pytest

from pragmatic_arch.analyzers import ANALYZER_MODULES, load_analyzers
from pragmatic_arch.core.config import Config
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.registry import Context
from pragmatic_arch.facts_impl import LazyFacts

NOW = datetime(2026, 1, 15, tzinfo=timezone.utc)
OWNED = ("modules", "database", "messaging", "deployment", "release", "tests_shape")
OWNED_EXTRA = ("domain_model", "holism")
BUDGET_S = 5.0

BLANK = "\n" * 60_000
SPACED = " \n" * 30_000
PATHS = (
    ".github/workflows/ci.yml",
    ".gitlab-ci.yml",
    "azure-pipelines.yml",
    ".circleci/config.yml",
    "bitbucket-pipelines.yml",
    "Jenkinsfile",
    "docker-compose.yml",
    "Dockerfile",
    "k8s/deployment.yaml",
    "argocd/app.yaml",
    "chart/values.yaml",
    "chart/Chart.yaml",
    "template.yaml",
    "pyproject.toml",
    "setup.cfg",
    "go.mod",
    "Cargo.toml",
    "package.json",
    "src/app/service.py",
    "src/app/service.ts",
    "tests/test_service.py",
    "migrations/V1__init.sql",
    "docs/board.md",
)


def _snapshot(filler: str) -> object:
    files = dict.fromkeys(PATHS, f"# head\n{filler}tail: x\n")
    return snapshot_from_texts(files)


@pytest.mark.parametrize("name", [*OWNED, *OWNED_EXTRA])
@pytest.mark.parametrize("filler", [BLANK, SPACED], ids=["newlines", "space-newlines"])
def test_analyzer_finishes_quickly_on_blank_ish_files(name: str, filler: str) -> None:
    assert name in ANALYZER_MODULES
    snap = _snapshot(filler)
    cfg = Config()
    ctx = Context(now=NOW, facts=LazyFacts(snap, cfg, None, now=NOW))  # type: ignore[arg-type]
    analyzers = {spec.name: spec for spec in load_analyzers([name])}
    start = time.perf_counter()
    for spec in analyzers.values():
        spec(snap, cfg, ctx)  # type: ignore[arg-type]
    elapsed = time.perf_counter() - start
    assert elapsed < BUDGET_S, f"{name} took {elapsed:.1f}s on a blank-ish repository"
