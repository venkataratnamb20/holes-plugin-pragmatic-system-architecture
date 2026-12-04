"""Integration tests: discovery and import extraction on real files (via ``LazyFacts``)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pragmatic_arch.analyzers.modules import check_file
from pragmatic_arch.core.config import Config, ModuleSpec, load_config
from pragmatic_arch.core.facts import ModuleMap
from pragmatic_arch.core.fs import snapshot
from pragmatic_arch.facts_impl import LazyFacts
from pragmatic_arch.lang.discovery import declared_modules

MakeRepo = Callable[..., Path]
NOW = datetime(2026, 1, 15, tzinfo=timezone.utc)


def test_lazy_facts_use_the_lang_package(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "modules/billing/api.py": "from modules.orders.internal import x\n",
            "modules/orders/internal.py": "x = 1\n",
            "modules/orders/api.py": "",
        }
    )
    facts = LazyFacts(snapshot(root, git=None), load_config(root), None, now=NOW)
    assert dict(facts.module_map().modules) == {
        "billing": ("modules/billing",),
        "orders": ("modules/orders",),
    }
    edges = facts.imports()["modules/billing/api.py"]
    assert [(e.target, e.resolved) for e in edges] == [
        ("modules.orders.internal", "modules/orders/internal.py")
    ]
    assert facts.errors == ()


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_symlinks_out_of_the_repository_are_never_resolved(
    make_repo: MakeRepo, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("TOKEN = 1\n", encoding="utf-8")
    root = make_repo({"app/main.py": "from app.link import secret\nfrom ..outside import s\n"})
    (root / "app" / "link").symlink_to(outside, target_is_directory=True)
    facts = LazyFacts(snapshot(root, git=None), Config(), None, now=NOW)
    edges = facts.imports()["app/main.py"]
    assert all(e.resolved is None for e in edges)


def _realistic_python_file(lines: int) -> str:
    head = [f"from toolshed.catalog.internal.m{i} import X{i}\n" for i in range(30)]
    body = [f"def f{i}(x):\n    return requests.get(x).json()\n" for i in range((lines - 30) // 2)]
    return "".join(head + body)


def _timed(path: str, text: str, mm: ModuleMap, cfg: Config) -> tuple[int, float]:
    check_file(path, text, mm, cfg)  # warm the glob cache
    started = time.perf_counter()
    found = check_file(path, text, mm, cfg)
    return len(found), time.perf_counter() - started


def test_check_file_is_fast_on_large_files() -> None:
    cfg = Config(modules=tuple(ModuleSpec(n, (f"toolshed/{n}",)) for n in ("billing", "catalog")))
    mm = declared_modules(cfg)
    count, elapsed = _timed("toolshed/billing/big.py", _realistic_python_file(2_000), mm, cfg)
    assert count == 30
    # Target: 50 ms for a 2,000-line file; 4x slack for slow shared CI runners.
    assert elapsed < 0.2, elapsed
    worst = "".join(f'import {{ x{i} }} from "../catalog/internal/x{i}";\n' for i in range(2_000))
    count, elapsed = _timed("toolshed/billing/worst.ts", worst, mm, cfg)
    assert count == 2_000
    assert elapsed < 1.0, elapsed  # every line a violation: still bounded
