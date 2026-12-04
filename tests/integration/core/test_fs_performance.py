"""Integration test: snapshots stay fast on large repositories."""

from __future__ import annotations

import time
from pathlib import Path

from pragmatic_arch.core.fs import snapshot

_EXTENSIONS = (".py", ".ts", ".java", ".md", ".txt", ".json", "")


def _populate(root: Path, *, dirs: int, files_per_dir: int, prefix: str) -> None:
    for d in range(dirs):
        folder = root / f"{prefix}{d % 20}" / f"m{d}"
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(files_per_dir):
            ext = _EXTENSIONS[i % len(_EXTENSIONS)]
            (folder / f"f{i}{ext}").write_text("x = 1\n", encoding="utf-8")


def test_snapshot_of_20k_files_with_pruned_dependencies_is_fast(tmp_path: Path) -> None:
    root = tmp_path / "big"
    _populate(root, dirs=200, files_per_dir=100, prefix="pkg")
    _populate(root / "node_modules", dirs=100, files_per_dir=100, prefix="dep")
    started = time.perf_counter()
    snap = snapshot(root, ignore_globs=["pkg1/**"])
    elapsed = time.perf_counter() - started
    assert len(snap.files) == 19_000
    assert not any(f.path.startswith(("node_modules/", "pkg1/")) for f in snap.files)
    started = time.perf_counter()
    total = sum(len(snap.read(f.path)) for f in snap.by_language("python"))
    read_elapsed = time.perf_counter() - started
    assert total == 6 * len(snap.by_language("python"))
    assert elapsed < 2.0
    assert read_elapsed < 2.0
