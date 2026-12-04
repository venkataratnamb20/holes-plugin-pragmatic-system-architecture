"""I/O edge of the decision-log tooling: locate, read, write and ask git (thin, no logic).

Everything that touches the disk or git lives here so ``adl``, ``lint``, ``ops`` and
``index`` stay pure. Writes are atomic (temporary file + ``os.replace``), UTF-8 with LF
line endings, and a record file is never overwritten: records are immutable (book Step 7).
The log directory must resolve inside the repository (``--dir`` and ``adr_dir`` are
relative; symlinks are resolved), records are created with a hard link that fails when
the name exists, and files keep the user's umask-based permissions.
Git access goes through an injected :data:`~pragmatic_arch.core.gitio.GitRunner`.

Examples:
    >>> from pragmatic_arch.core.config import Config
    >>> resolve_dir(Path("/repo"), Config(), "docs/decisions").as_posix()
    '/repo/docs/decisions'
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from pragmatic_arch.adr.adl import AdrRecord, is_record_name, parse_record
from pragmatic_arch.core.artifacts import find_blocks
from pragmatic_arch.core.config import Config, repo_relative_dir, resolve_adr_dir
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.fs import DiskSource, inside_root
from pragmatic_arch.core.gitio import GitError, GitRunner, is_repo
from pragmatic_arch.core.paths import SymlinkRefusedError, atomic_write_text, create_new_text

__all__ = [
    "AdrLog",
    "create_file",
    "display_path",
    "first_committed_text",
    "git_history",
    "known_drivers",
    "load_log",
    "read_utf8",
    "record_names",
    "resolve_dir",
    "write_if_changed",
]


@dataclass(frozen=True)
class AdrLog:
    """A decision log as found on disk.

    Attributes:
        directory: Log directory.
        display: Repository-relative POSIX path of the directory ("" for the root;
            absolute when it lies outside the root).
        exists: Whether the directory exists.
        records: Parsed records, sorted by file name.
        texts: File name → current text.
    """

    directory: Path
    display: str
    exists: bool
    records: tuple[AdrRecord, ...] = ()
    texts: Mapping[str, str] = dataclasses.field(default_factory=lambda: MappingProxyType({}))


def resolve_dir(root: Path, cfg: Config, override: str | None) -> Path:
    """Locate the log: ``--dir`` > config ``adr_dir`` > existing candidate > default.

    Args:
        root: Repository root.
        cfg: Configuration.
        override: ``--dir`` value, relative to the root.

    Returns:
        Directory path (may not exist yet).

    Raises:
        ConfigError: When ``--dir`` is absolute or uses ``..``, or the directory resolves
            (through a symlink) outside the repository.
    """
    if override:
        directory = Path(root) / repo_relative_dir(override, "--dir")
    else:
        directory = resolve_adr_dir(root, cfg)
    if not inside_root(root, directory):
        raise ConfigError(f"{directory.name}: decision log resolves outside the repository")
    return directory


def display_path(root: Path, path: Path) -> str:
    """Render a path relative to the repository root.

    Args:
        root: Repository root.
        path: Path to show.

    Returns:
        POSIX relative path ("" for the root itself), or the absolute POSIX path when the
        path lies outside the root.
    """
    try:
        relative = path.resolve().relative_to(Path(root).resolve())
    except ValueError:
        return path.resolve().as_posix()
    text = relative.as_posix()
    return "" if text == "." else text


def record_names(directory: Path) -> tuple[str, ...]:
    """List record files (numbered text files; symlinks and sub-directories skipped).

    Args:
        directory: Log directory.

    Returns:
        Sorted file names (empty when the directory is missing).
    """
    if not directory.is_dir():
        return ()
    with os.scandir(directory) as entries:
        names = [
            e.name for e in entries if e.is_file(follow_symlinks=False) and is_record_name(e.name)
        ]
    return tuple(sorted(names))


def load_log(root: Path, directory: Path) -> AdrLog:
    """Read and parse every record of a log.

    Files that cannot be read as text (binary, larger than 1 MB, unreadable) are kept
    as records marked ``readable=False`` so the linter can report them.

    Args:
        root: Repository root.
        directory: Log directory.

    Returns:
        The log.
    """
    display = display_path(root, directory)
    if not directory.is_dir():
        return AdrLog(directory, display, exists=False)
    source = DiskSource(directory)
    records: list[AdrRecord] = []
    texts: dict[str, str] = {}
    for name in record_names(directory):
        text = source.read(name)
        record = parse_record(text, name)
        if not text and (directory / name).stat().st_size > 0:
            record = dataclasses.replace(record, readable=False)
        texts[name] = text
        records.append(record)
    return AdrLog(directory, display, True, tuple(records), MappingProxyType(texts))


def create_file(path: Path, text: str) -> Path:
    """Create a new file atomically; never overwrite (records are immutable).

    Args:
        path: Destination.
        text: Content.

    Returns:
        The path.

    Raises:
        ConfigError: When the file already exists (even as a dangling symlink).
        OSError: When it cannot be written.
    """
    try:
        return create_new_text(path, text)
    except FileExistsError as exc:
        message = f"{path.as_posix()}: already exists; records are never overwritten"
        raise ConfigError(message) from exc


def read_utf8(path: Path) -> str | None:
    """Read a UTF-8 text file.

    Args:
        path: File.

    Returns:
        The text, or ``None`` when the file does not exist.

    Raises:
        ConfigError: When the file is not valid UTF-8 (it is left untouched).
    """
    if not path.is_file():
        return None
    try:
        return path.read_bytes().decode("utf-8").removeprefix("\ufeff")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path.as_posix()}: not UTF-8 text; refusing to rewrite it") from exc


def write_if_changed(path: Path, text: str) -> bool:
    """Write a file atomically unless it already has exactly this content.

    Args:
        path: Destination.
        text: Content.

    Returns:
        ``True`` when the file was written.

    Raises:
        ConfigError: When an existing file is not UTF-8 or is a symlink.
    """
    if path.is_symlink():
        raise ConfigError(f"{path.as_posix()}: is a symlink; refusing to replace it")
    if read_utf8(path) == text:
        return False
    try:
        atomic_write_text(path, text, refuse_symlink=True)
    except SymlinkRefusedError as exc:  # swapped in after the check above
        raise ConfigError(f"{path.as_posix()}: {exc}") from exc
    return True


def first_committed_text(run: GitRunner, name: str) -> str | None:
    """Return a record's content as first committed (renames followed).

    Args:
        run: Git runner rooted at the log directory.
        name: Record file name.

    Returns:
        The first committed text, or ``None`` when the file was never committed.

    Raises:
        GitError: When git fails.
    """
    output = run(
        [
            "log", "--follow", "--diff-filter=A", "--relative", "--name-only", "--no-color",
            "--format=%x1e%H", "--", name,
        ]
    )  # fmt: skip
    commits = [chunk for chunk in output.split("\x1e") if chunk.strip()]
    if not commits:
        return None
    lines = [line.strip() for line in commits[-1].splitlines() if line.strip()]
    sha, path = lines[0], (lines[1] if len(lines) > 1 else name)
    return run(["show", f"{sha}:./{path}"]).replace("\r\n", "\n")


def git_history(
    run: GitRunner, names: Sequence[str], texts: Mapping[str, str]
) -> tuple[dict[str, tuple[str, str]], tuple[str, ...]]:
    """Collect (first committed, current) texts for the immutability check.

    Args:
        run: Git runner rooted at the log directory.
        names: Record file names to check.
        texts: Current texts by file name.

    Returns:
        ``(history, notes)``; notes explain skipped files or a missing repository.
    """
    if not is_repo(run):
        return {}, ("git immutability check skipped: the log is not inside a git work tree",)
    history: dict[str, tuple[str, str]] = {}
    notes: list[str] = []
    for name in names:
        try:
            first = first_committed_text(run, name)
        except GitError as exc:
            notes.append(f"git immutability check skipped for {name}: {exc}")
            continue
        if first is not None:
            history[name] = (first, texts.get(name, ""))
    return history, tuple(notes)


def known_drivers(root: Path, docs_dir: str) -> frozenset[str] | None:
    """Read driver ids from the ``pragmatic-arch drivers`` blocks of the artifacts.

    Args:
        root: Repository root.
        docs_dir: Artifacts directory (``Config.docs_dir``).

    Returns:
        The ids, or ``None`` when no valid drivers register exists.
    """
    ids: set[str] = set()
    found = False
    for block in find_blocks(root, docs_dir).get("drivers", ()):
        drivers = block.data.get("drivers") if block.data is not None else None
        if not isinstance(drivers, list):
            continue
        found = True
        ids.update(
            item["id"].strip()
            for item in drivers
            if isinstance(item, Mapping) and isinstance(item.get("id"), str)
        )
    return frozenset(ids) if found else None
