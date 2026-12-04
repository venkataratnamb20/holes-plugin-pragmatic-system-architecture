"""Repository hygiene of the shipped plugin (R4 §4): no traversal, links, CRLF or extras."""

from __future__ import annotations

import json
import re
from pathlib import Path

from pa_plugin_helpers import EXAMPLES, PLUGIN, REPO

TEXT_SUFFIXES = {".md", ".json", ".py", ".sh", ".yaml", ".yml", ".txt", ".toml", ".ts", ".sql", ""}


def shipped_files() -> list[Path]:
    return sorted(
        p for p in PLUGIN.rglob("*") if "__pycache__" not in p.parts and not p.name.endswith(".pyc")
    )


def test_no_symlinks_in_the_plugin_or_examples() -> None:
    links = [p for root in (PLUGIN, EXAMPLES) for p in root.rglob("*") if p.is_symlink()]
    assert not links, links


REFERENCE = re.compile(
    r"\]\(\.\./"  # markdown link leaving its directory
    r"|\$\{CLAUDE_PLUGIN_ROOT\}[^\s\"'`]*/\.\./"  # plugin-root path escaping the plugin
    r"|\"\.\./"  # JSON string path
)


def test_no_parent_directory_references_in_components() -> None:
    # Code examples may show `../` imports; references (links, plugin paths, manifest and
    # hooks paths) must never leave their directory.
    bad = []
    for path in shipped_files():
        if path.is_file() and path.suffix in {".md", ".json"}:
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if REFERENCE.search(line):
                    bad.append(f"{path.relative_to(PLUGIN)}:{lineno}")
    assert not bad, bad


def test_lf_line_endings() -> None:
    roots = (PLUGIN, EXAMPLES, REPO / "evals", REPO / "tests" / "plugin")
    crlf = [
        p.relative_to(REPO).as_posix()
        for root in roots
        for p in root.rglob("*")
        if p.is_file() and p.suffix in TEXT_SUFFIXES and b"\r\n" in p.read_bytes()
    ]
    assert not crlf, crlf


def test_no_unexpected_plugin_extras() -> None:
    assert not (PLUGIN / "bin").exists(), "bin/ would be added to PATH"
    assert not (PLUGIN / ".mcp.json").exists(), "the plugin ships no MCP server"
    assert not (PLUGIN / "scripts" / "run-python.sh").exists(), "replaced by scripts/pa"


def test_manifest_component_paths_stay_inside_the_plugin() -> None:
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    for key in ("commands", "agents", "skills", "hooks", "outputStyles"):
        value = manifest.get(key)
        values = value if isinstance(value, list) else [value] if isinstance(value, str) else []
        for item in values:
            assert item.startswith("./"), f"{key}: {item}"
            assert ".." not in item, f"{key}: {item}"


def test_answer_keys_are_not_in_scanned_trees() -> None:
    leaked = [p for p in EXAMPLES.rglob("*") if p.name in {"GROUND_TRUTH.yaml", "EXPECTED.md"}]
    assert not leaked, leaked
    assert not list(PLUGIN.rglob("GROUND_TRUTH*")), "answer keys must never ship"
