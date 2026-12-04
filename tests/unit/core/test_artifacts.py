"""Unit tests for pragmatic_arch.core.artifacts (cross-step machine-readable blocks)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.core.artifacts import (
    KINDS,
    REQUIRED_KEYS,
    Block,
    find_blocks,
    parse_blocks,
    read_block,
    render_block,
    validate_block,
)

MakeRepo = Callable[..., Path]

RELEASE = {
    "strategy": "rolling",
    "automation": "continuous-delivery",
    "cadence": "weekly",
    "db_compat_policy": "expand-contract",
}
DOC = f"""# Release strategy

Some prose.

{render_block("release", RELEASE)}
```python
print("not a block")
```

   ```pragmatic-arch testing
{{"critical_processes": ["checkout"]}}
```
"""


def test_render_and_parse_round_trip() -> None:
    blocks = parse_blocks(DOC, path="docs/release.md")
    assert [(b.kind, b.line, b.path, b.error) for b in blocks] == [
        ("release", 5, "docs/release.md", None),
        ("testing", 18, "docs/release.md", None),
    ]
    assert blocks[0].data == RELEASE


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("```pragmatic-arch drivers\n{oops\n```\n", "invalid JSON"),
        ("```pragmatic-arch drivers\n[1, 2]\n```\n", "block must contain a JSON object"),
        ("```pragmatic-arch drivers\n{}\n", "unterminated block"),
    ],
)
def test_broken_blocks_are_reported_not_raised(text: str, error: str) -> None:
    (block,) = parse_blocks(text)
    assert block.data is None
    assert block.error is not None
    assert error in block.error


def test_parsing_is_linear_on_pathological_input() -> None:
    text = "```pragmatic-arch drivers\n" * 50_000
    started = time.perf_counter()
    assert len(parse_blocks(text)) == 1
    assert time.perf_counter() - started < 1.0


def test_render_block_rejects_bad_kinds() -> None:
    with pytest.raises(ValueError, match="invalid block kind"):
        render_block("Bad Kind", {})


def test_validate_block() -> None:
    assert validate_block("release", RELEASE) == ()
    assert validate_block("stage", {}) == ("stage: missing key 'stage'",)
    assert validate_block("weird", {}) == ("unknown block kind 'weird'",)
    assert set(REQUIRED_KEYS) == KINDS


def test_read_block_from_markdown_and_context_map(make_repo: MakeRepo) -> None:
    domain = {"processes": [], "subdomains": [], "contexts": [], "relations": []}
    root = make_repo(
        {
            "docs/architecture/release.md": DOC,
            "docs/architecture/domain/context-map.json": json.dumps(domain),
            "docs/architecture/broken.md": "```pragmatic-arch release\nnope\n```\n",
        }
    )
    arch = root / "docs/architecture"
    assert read_block(arch / "release.md", "release") == RELEASE
    assert read_block(arch / "release.md", "drivers") is None
    assert read_block(arch / "broken.md", "release") is None
    assert read_block(arch / "missing.md", "release") is None
    assert read_block(arch / "domain/context-map.json", "domain") == domain
    assert read_block(arch / "domain/nope/context-map.json", "domain") is None


def test_find_blocks_scans_docs_dir(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "docs/architecture/release.md": DOC,
            "docs/architecture/domain/context-map.json": "{}",
            "docs/architecture/notes.txt": "```pragmatic-arch release\n{}\n```\n",
            "docs/architecture/broken.md": "```pragmatic-arch stage\n[]\n```\n",
        }
    )
    found = find_blocks(root, "docs/architecture")
    assert sorted(found) == ["domain", "release", "stage", "testing"]
    (release,) = found["release"]
    assert isinstance(release, Block)
    assert release.path == "docs/architecture/release.md"
    assert found["domain"][0].path == "docs/architecture/domain/context-map.json"
    assert found["stage"][0].error is not None
    assert find_blocks(root, "docs/missing") == {}


def test_find_blocks_ignores_docs_dirs_symlinked_out_of_the_repository(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "drivers.md").write_text(
        '```pragmatic-arch drivers\n{"drivers": []}\n```\n', encoding="utf-8"
    )
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "architecture").symlink_to(outside)
    assert find_blocks(root, "docs/architecture") == {}
