"""Materialise example projects into temporary directories for deterministic evals.

``examples/legacy-bbom-py`` ships its git history as ``legacy-bbom-py.history.bundle``
(R4 §1 P0: a nested ``.git`` cannot be committed and shallow copies lose history). Every
eval run clones the bundle into a fresh temporary directory, so history-based analyzers
(branch lifetimes, hot spots) see exactly the same commits every time. Projects without
a bundle are copied, so a review never walks up into this repository's own git history.

Usage::

    python -m evals.materialize legacy-bbom-py      # prints the materialised path
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = REPO_ROOT / "examples"
_GIT_SAFE = (
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=",
    "-c",
    "protocol.allow=never",
)
_IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", ".mypy_cache", "*.pyc")


def clone_bundle(bundle: Path, dest: Path) -> Path:
    """Clone a git bundle into ``dest`` (which must not exist yet).

    Args:
        bundle: ``*.history.bundle`` file.
        dest: Target directory.

    Returns:
        ``dest``.

    Raises:
        FileNotFoundError: When the bundle is missing.
        subprocess.CalledProcessError: When git fails.
    """
    if not bundle.is_file():
        raise FileNotFoundError(bundle)
    # protocol.allow=never blocks every remote transport; the bundle is a local file,
    # which git reads through the "file" protocol it allows explicitly below.
    argv = ["git", *_GIT_SAFE, "-c", "protocol.file.allow=always", "clone", "--quiet"]
    subprocess.run(
        [*argv, str(bundle), str(dest)],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
    )
    return dest


def copy_tree(source: Path, dest: Path) -> Path:
    """Copy an example tree without caches.

    Args:
        source: Example directory.
        dest: Target directory (must not exist yet).

    Returns:
        ``dest``.
    """
    shutil.copytree(source, dest, ignore=_IGNORE, symlinks=True)
    return dest


def materialize(project: str, workdir: Path, examples: Path = EXAMPLES) -> Path:
    """Place one example project in ``workdir/<project>``.

    Args:
        project: Example name (directory under ``examples/``).
        workdir: Writable scratch directory.
        examples: Examples root.

    Returns:
        The project root to review.

    Raises:
        FileNotFoundError: When the example does not exist.
    """
    dest = workdir / project
    bundle = examples / f"{project}.history.bundle"
    if bundle.is_file():
        return clone_bundle(bundle, dest)
    source = examples / project
    if not source.is_dir():
        raise FileNotFoundError(source)
    return copy_tree(source, dest)


def main(argv: Sequence[str] | None = None) -> int:
    """Materialise one example and print its path.

    Args:
        argv: Command-line arguments.

    Returns:
        Exit status.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", help="example name, e.g. legacy-bbom-py")
    parser.add_argument("--dest", type=Path, help="scratch directory (default: a new temp dir)")
    args = parser.parse_args(argv)
    workdir = args.dest or Path(tempfile.mkdtemp(prefix="pa-eval-"))
    workdir.mkdir(parents=True, exist_ok=True)
    print(materialize(args.project, workdir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
