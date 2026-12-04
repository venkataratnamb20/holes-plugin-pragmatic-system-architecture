"""Check that every version source agrees with a release tag and print its changelog notes.

Version sources (CHANGELOG.md header): ``plugin.json`` ``version``, ``pyproject.toml``
``[project] version``, ``pragmatic_arch.core.version.__version__`` and the newest released
``## [X.Y.Z] - YYYY-MM-DD`` heading of ``CHANGELOG.md``. The marketplace entry must carry no
version. Tags follow ``claude plugin tag``: ``pragmatic-arch--vX.Y.Z``. Standard library only.

Examples:
    python .github/scripts/release_notes.py pragmatic-arch--v0.1.0 > notes.md
    python .github/scripts/release_notes.py --check
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TAG_PREFIX = "pragmatic-arch--v"
_HEADING = re.compile(r"^## \[(\d+\.\d+\.\d+[^\]]*)\] - (\d{4}-\d{2}-\d{2})\s*$", re.MULTILINE)
_PYPROJECT = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)
_DUNDER = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)


def _read(rel: str) -> str:
    """Read a repository file as UTF-8.

    Args:
        rel: Path relative to the repository root.

    Returns:
        The file text.
    """
    return (REPO / rel).read_text(encoding="utf-8")


def versions() -> dict[str, str]:
    """Collect the version declared by each source.

    Returns:
        Source name to version (``"missing"`` when a source declares none).
    """
    plugin = json.loads(_read("plugins/pragmatic-arch/.claude-plugin/plugin.json"))
    pyproject = _PYPROJECT.search(_read("pyproject.toml"))
    dunder = _DUNDER.search(_read("plugins/pragmatic-arch/scripts/pragmatic_arch/core/version.py"))
    heading = _HEADING.search(_read("CHANGELOG.md"))
    return {
        "plugin.json": str(plugin.get("version", "missing")),
        "pyproject.toml": pyproject.group(1) if pyproject else "missing",
        "__version__": dunder.group(1) if dunder else "missing",
        "CHANGELOG.md": heading.group(1) if heading else "missing",
    }


def marketplace_problems() -> list[str]:
    """Check that no marketplace entry declares a version (plugin.json owns it).

    Returns:
        Problems found.
    """
    market = json.loads(_read(".claude-plugin/marketplace.json"))
    return [
        f"marketplace entry {entry.get('name')!r} declares a version; remove it"
        for entry in market.get("plugins", [])
        if "version" in entry
    ]


def notes_for(version: str) -> str:
    """Extract the CHANGELOG section of one version.

    Args:
        version: Released version.

    Returns:
        The section body (without its heading), stripped.
    """
    text = _read("CHANGELOG.md")
    headings = list(_HEADING.finditer(text))
    for i, match in enumerate(headings):
        if match.group(1) == version:
            end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
            return text[match.end() : end].strip()
    return ""


def main(argv: Sequence[str] | None = None) -> int:
    """Verify versions (and the tag, if given) and print the release notes.

    Args:
        argv: Command-line arguments.

    Returns:
        0 when everything agrees, else 1.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tag", nargs="?", help=f"release tag, e.g. {TAG_PREFIX}0.1.0")
    parser.add_argument("--check", action="store_true", help="only check, print no notes")
    args = parser.parse_args(argv)
    found = versions()
    problems = marketplace_problems()
    if len(set(found.values())) != 1:
        problems.append(f"version sources disagree: {found}")
    version = found["plugin.json"]
    if args.tag and args.tag != f"{TAG_PREFIX}{version}":
        problems.append(f"tag {args.tag!r} does not match plugin.json version {version!r}")
    notes = notes_for(version)
    if not notes:
        problems.append(f"CHANGELOG.md has no '## [{version}] - YYYY-MM-DD' section")
    for problem in problems:
        print(f"release check: {problem}", file=sys.stderr)
    if not problems and not args.check:
        print(notes)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
