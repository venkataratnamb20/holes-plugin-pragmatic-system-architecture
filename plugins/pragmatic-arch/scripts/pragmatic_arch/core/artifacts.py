"""Machine-readable blocks inside the architecture artifacts (SPEC v1.1 section D).

Every artifact the skills write (``drivers.md``, ``environment.md``, ...) carries one
fenced block whose info string is ``pragmatic-arch <kind>`` and whose body is JSON::

    ```pragmatic-arch release
    {"strategy": "rolling", "automation": "continuous-delivery", ...}
    ```

``journey``, ``decide --from-docs``, ``stage`` and ``testing`` read these blocks so the
output of one book step feeds the next. Parsing is line-based (linear time, no
backtracking) and never raises; problems are reported on the :class:`Block`.

Examples:
    >>> text = render_block("release", {"strategy": "rolling"})
    >>> parse_blocks(text)[0].data
    {'strategy': 'rolling'}
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from pragmatic_arch.core.fs import DiskSource, inside_root, snapshot

KINDS: frozenset[str] = frozenset(
    {"drivers", "domain", "environment", "deployment", "release", "testing", "stage"}
)
"""Known block kinds."""

REQUIRED_KEYS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "drivers": ("drivers",),
        "domain": ("processes", "subdomains", "contexts", "relations"),
        "environment": (
            "team_size", "competency", "infra_team", "sla", "rps_avg", "rps_peak",
            "budget_monthly", "deadline_weeks", "time_zones", "regulation",
        ),
        "deployment": ("verdict", "instances", "communication", "revisit_triggers"),
        "release": ("strategy", "automation", "cadence", "db_compat_policy"),
        "testing": ("critical_processes", "target_shape", "deferred_tests",
                    "pentest_cadence_months"),
        "stage": ("stage",),
    }
)  # fmt: skip
"""Top-level keys each kind must provide (SPEC v1.1 section D)."""

CONTEXT_MAP_FILENAME = "context-map.json"
"""Stand-alone JSON file using the ``domain`` block shape."""

_OPEN = re.compile(r"^\s{0,3}```pragmatic-arch[ \t]+([a-z][a-z0-9-]*)[ \t]*$")
_CLOSE = re.compile(r"^\s{0,3}```[ \t]*$")


@dataclass(frozen=True)
class Block:
    """One machine-readable block found in a file.

    Attributes:
        kind: Block kind from the fence info string.
        data: Decoded JSON object, or ``None`` when it could not be decoded.
        line: 1-based line of the opening fence (1 for JSON files).
        path: Path of the file, relative to the scanned root ("" for raw text).
        error: Why ``data`` is ``None``.
    """

    kind: str
    data: Mapping[str, object] | None
    line: int
    path: str = ""
    error: str | None = None


def _decode(kind: str, body: str, line: int, path: str) -> Block:
    """Decode one block body.

    Args:
        kind: Block kind.
        body: JSON text.
        line: Line of the opening fence.
        path: Source path.

    Returns:
        The block, with ``error`` set when the body is not a JSON object.
    """
    try:
        data = json.loads(body)
    except ValueError as exc:
        return Block(kind, None, line, path, f"invalid JSON: {exc}")
    if not isinstance(data, dict):
        return Block(kind, None, line, path, "block must contain a JSON object")
    return Block(kind, data, line, path)


def parse_blocks(text: str, *, path: str = "") -> tuple[Block, ...]:
    """Find every ``pragmatic-arch`` block in Markdown text.

    Args:
        text: Markdown content.
        path: Path recorded on the blocks.

    Returns:
        Blocks in document order; an unterminated block is reported with an error.
    """
    blocks: list[Block] = []
    current: tuple[str, int] | None = None
    body: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        if current is None:
            opening = _OPEN.match(line)
            if opening:
                current, body = (opening.group(1), number), []
        elif _CLOSE.match(line):
            blocks.append(_decode(current[0], "\n".join(body), current[1], path))
            current = None
        else:
            body.append(line)
    if current is not None:
        blocks.append(Block(current[0], None, current[1], path, "unterminated block"))
    return tuple(blocks)


def read_block(path: Path, kind: str) -> Mapping[str, object] | None:
    """Return the first valid block of a kind in one file.

    Args:
        path: Markdown file (a ``context-map.json`` file is read as a ``domain`` block).
        kind: Block kind.

    Returns:
        The decoded object, or ``None`` when the file, block or JSON is missing/invalid.
    """
    file = Path(path)
    text = DiskSource(file.parent).read(file.name)
    if file.name == CONTEXT_MAP_FILENAME:
        found: tuple[Block, ...] = (_decode("domain", text, 1, file.name),) if text else ()
    else:
        found = parse_blocks(text, path=file.name)
    return next((b.data for b in found if b.kind == kind and b.data is not None), None)


def find_blocks(root: Path, docs_dir: str) -> Mapping[str, tuple[Block, ...]]:
    """Collect blocks from every Markdown file (and ``context-map.json``) under docs.

    Args:
        root: Repository root.
        docs_dir: Artifacts directory relative to the root (``Config.docs_dir``).

    Returns:
        Kind to blocks (valid and invalid) in path order; paths are root-relative.
        Empty when the directory is missing or resolves outside the repository.
    """
    docs = Path(root) / docs_dir
    found: dict[str, list[Block]] = {}
    if not docs.is_dir() or not inside_root(root, docs):
        return {}
    snap = snapshot(docs, git=None)
    for entry in snap.files:
        rel = f"{docs_dir.rstrip('/')}/{entry.path}"
        if entry.path.rsplit("/", 1)[-1] == CONTEXT_MAP_FILENAME:
            blocks: tuple[Block, ...] = (_decode("domain", snap.read(entry.path), 1, rel),)
        elif entry.language == "markdown":
            blocks = parse_blocks(snap.read(entry.path), path=rel)
        else:
            continue
        for block in blocks:
            found.setdefault(block.kind, []).append(block)
    return {kind: tuple(items) for kind, items in sorted(found.items())}


def render_block(kind: str, data: Mapping[str, object]) -> str:
    """Render a block for inclusion in an artifact.

    Args:
        kind: Block kind (lowercase, digits and dashes).
        data: JSON-compatible object.

    Returns:
        The fenced block, ending with a newline.

    Raises:
        ValueError: When ``kind`` is not a valid info-string word.
    """
    if not re.fullmatch(r"[a-z][a-z0-9-]*", kind):
        raise ValueError(f"invalid block kind {kind!r}")
    body = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)
    return f"```pragmatic-arch {kind}\n{body}\n```\n"


def validate_block(kind: str, data: Mapping[str, object]) -> tuple[str, ...]:
    """List contract problems of a block (unknown kind, missing required keys).

    Args:
        kind: Block kind.
        data: Decoded object.

    Returns:
        Human-readable problems (empty when valid).
    """
    if kind not in KINDS:
        return (f"unknown block kind {kind!r}",)
    return tuple(f"{kind}: missing key {key!r}" for key in REQUIRED_KEYS[kind] if key not in data)
