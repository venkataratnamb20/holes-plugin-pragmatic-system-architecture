r"""Where pragmatic-arch keeps its own files: plugin home, per-repo cache, hook state.

Nothing the plugin generates for itself lives inside the user's repository: a cloned
repository could otherwise plant a forged cache that the SessionStart hook would inject
into the model's context (R4 enterprise review). Layout::

    <plugin home>/cache/<sha256(realpath(root))[:16]>/last-review.json
    <plugin home>/state/<session>.jsonl
    <plugin home>/policy.json            (optional organisation policy)

``<plugin home>`` is ``$PRAGMATIC_ARCH_HOME`` when set to an absolute path (a relative
value would name a different directory for every working directory, so it is ignored),
else the per-user data directory of the operating system:

* Linux and other POSIX systems: ``$XDG_DATA_HOME/pragmatic-arch`` (only when absolute,
  as the XDG spec requires), else ``~/.local/share/pragmatic-arch``;
* macOS: ``~/Library/Application Support/pragmatic-arch``;
* Windows: ``%LOCALAPPDATA%\pragmatic-arch``, else ``~/AppData/Local/pragmatic-arch``.

Why not ``$CLAUDE_PLUGIN_DATA``: Claude Code exports it to hook processes but not to the
Bash tool, which is how commands and agents run ``pa``. Using it made ``pa review`` write
its cache to one directory while the SessionStart hook and ``pa doctor`` read another,
and let the organisation policy differ between hooks and commands. Every process must
resolve the same directory from what both environments share, so the location depends
only on ``PRAGMATIC_ARCH_HOME``, the home directory and the platform.
``PRAGMATIC_ARCH_POLICY`` still overrides the policy file alone.

Examples:
    >>> plugin_home({"PRAGMATIC_ARCH_HOME": "/data"}).as_posix()
    '/data'
    >>> plugin_home({"HOME": "/home/ada"}, platform="linux").as_posix()
    '/home/ada/.local/share/pragmatic-arch'
    >>> review_cache_path("/repo", {"PRAGMATIC_ARCH_HOME": "/data"}).name
    'last-review.json'
"""

from __future__ import annotations

import hashlib
import ntpath
import os
import posixpath
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

HOME_ENV = "PRAGMATIC_ARCH_HOME"
"""Environment variable that pins the plugin home (tests, CI, shared machines)."""
POLICY_ENV = "PRAGMATIC_ARCH_POLICY"
APP_DIR = "pragmatic-arch"
CACHE_FILENAME = "last-review.json"
POLICY_FILENAME = "policy.json"
_KEY_LENGTH = 16
_PRIVATE = 0o700
_PRIVATE_FILE = 0o600


class SymlinkRefusedError(OSError):
    """The destination is a symlink; replacing it would hide what the user committed."""


def _home(env: Mapping[str, str]) -> Path:
    """Return the user's home directory from the environment, with safe fallbacks.

    Args:
        env: Environment mapping.

    Returns:
        ``$HOME`` / ``%USERPROFILE%``, else :meth:`Path.home`, else the temp directory.
    """
    configured = env.get("HOME") or env.get("USERPROFILE")
    if configured:
        return Path(configured)
    try:
        return Path.home()
    except RuntimeError:
        return Path(tempfile.gettempdir())


def _windows_base(env: Mapping[str, str]) -> Path:
    """Return the per-user local application-data directory on Windows.

    Args:
        env: Environment mapping.

    Returns:
        ``%LOCALAPPDATA%``, else ``<home>/AppData/Local``.
    """
    local = env.get("LOCALAPPDATA")
    return Path(local) if local else _home(env) / "AppData" / "Local"


def _macos_base(env: Mapping[str, str]) -> Path:
    """Return the per-user application-support directory on macOS.

    Args:
        env: Environment mapping.

    Returns:
        ``<home>/Library/Application Support``.
    """
    return _home(env) / "Library" / "Application Support"


def _xdg_base(env: Mapping[str, str]) -> Path:
    """Return the XDG data directory (Linux and other POSIX systems).

    Args:
        env: Environment mapping.

    Returns:
        ``$XDG_DATA_HOME`` when it is absolute (relative values are invalid per the XDG
        spec and would differ between working directories), else ``<home>/.local/share``.
    """
    xdg = env.get("XDG_DATA_HOME")
    if xdg and Path(xdg).is_absolute():
        return Path(xdg)
    return _home(env) / ".local" / "share"


_PLATFORM_BASES: Mapping[str, Callable[[Mapping[str, str]], Path]] = {
    "win32": _windows_base,
    "darwin": _macos_base,
}
"""Data-directory strategy per ``sys.platform`` value (anything else uses XDG)."""


def plugin_home(env: Mapping[str, str], *, platform: str | None = None) -> Path:
    """Locate the plugin home: one directory for hooks and commands alike.

    Args:
        env: Environment mapping (an absolute ``PRAGMATIC_ARCH_HOME`` wins; a relative one
            and ``CLAUDE_PLUGIN_DATA`` are deliberately ignored, see the module docstring).
        platform: ``sys.platform``-style name (defaults to the running platform).

    Returns:
        The directory (not created).

    Examples:
        >>> plugin_home({"LOCALAPPDATA": "C:/L"}, platform="win32").as_posix()
        'C:/L/pragmatic-arch'
    """
    system = sys.platform if platform is None else platform
    explicit = env.get(HOME_ENV)
    if explicit and (ntpath if system == "win32" else posixpath).isabs(explicit):
        return Path(explicit)
    return _PLATFORM_BASES.get(system, _xdg_base)(env) / APP_DIR


plugin_data_dir = plugin_home
"""Backward-compatible name of :func:`plugin_home` (hooks and doctor import it)."""


def repo_key(root: Path | str) -> str:
    """Derive a stable, filesystem-safe key for a repository root.

    Args:
        root: Repository root (resolved, so symlinked paths share one key).

    Returns:
        First 16 hex characters of ``sha256(normcase(realpath(root)))``.
    """
    real = os.path.normcase(os.path.realpath(root))
    return hashlib.sha256(real.encode("utf-8", "surrogatepass")).hexdigest()[:_KEY_LENGTH]


def cache_dir(root: Path | str, env: Mapping[str, str]) -> Path:
    """Return the per-repository cache directory (not created).

    Args:
        root: Repository root.
        env: Environment mapping.

    Returns:
        ``<plugin home>/cache/<repo key>``.
    """
    return plugin_home(env) / "cache" / repo_key(root)


def review_cache_path(root: Path | str, env: Mapping[str, str]) -> Path:
    """Return where the last review of a repository is cached.

    Args:
        root: Repository root.
        env: Environment mapping.

    Returns:
        ``<cache dir>/last-review.json``.
    """
    return cache_dir(root, env) / CACHE_FILENAME


def state_dir(env: Mapping[str, str]) -> Path:
    """Return the hook session-state directory (not created).

    Args:
        env: Environment mapping.

    Returns:
        ``<plugin home>/state``.
    """
    return plugin_home(env) / "state"


def policy_path(env: Mapping[str, str]) -> Path:
    """Return the organisation policy file location.

    Args:
        env: Environment mapping (``PRAGMATIC_ARCH_POLICY`` overrides).

    Returns:
        Path of the (possibly missing) policy file.
    """
    explicit = env.get(POLICY_ENV)
    return Path(explicit) if explicit else plugin_home(env) / POLICY_FILENAME


def ensure_private_dir(path: Path) -> Path:
    """Create a directory readable only by the current user (``0700`` on POSIX).

    Args:
        path: Directory to create.

    Returns:
        The directory.

    Raises:
        OSError: When it cannot be created.
    """
    path.mkdir(mode=_PRIVATE, parents=True, exist_ok=True)
    path.chmod(_PRIVATE)  # mkdir's mode is masked by umask; on Windows this is a no-op
    return path


def shared_file_mode() -> int:
    """Return the mode a normally created file gets (``0o666`` minus the umask).

    Returns:
        Permission bits, e.g. ``0o644`` under the usual ``022`` umask.
    """
    current = os.umask(0o022)
    os.umask(current)
    return 0o666 & ~current


def _temp_copy(path: Path, text: str, *, private: bool) -> Path:
    r"""Write text to a temporary sibling of ``path`` with the final permissions.

    Args:
        path: Final destination (its parent is created when missing).
        text: Content (UTF-8, ``\n`` line endings).
        private: ``0600`` (plugin state) instead of the umask-based shared mode.

    Returns:
        The temporary file.

    Raises:
        OSError: When it cannot be written (nothing is left behind).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed before it is returned
        "w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    )
    temp = Path(handle.name)
    try:
        with handle:
            handle.write(text)
        temp.chmod(_PRIVATE_FILE if private else shared_file_mode())
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return temp


def atomic_write_text(
    path: Path, text: str, *, private: bool = False, refuse_symlink: bool = False
) -> Path:
    r"""Write UTF-8 text with ``\n`` line endings atomically (temp file + ``os.replace``).

    Readers never observe a half-written file, which matters because hooks and reviews
    may run concurrently. Files meant for the user (reports, ADRs, baselines) get the
    umask-based mode like any editor would create; plugin state is ``0600``.

    Args:
        path: Destination file; its parent directory is created when missing.
        text: Content.
        private: Make the file readable by the current user only.
        refuse_symlink: Refuse to replace a destination that is a symlink.

    Returns:
        The destination path.

    Raises:
        SymlinkRefusedError: When ``refuse_symlink`` and the destination is a symlink.
        OSError: When the file cannot be written.
    """
    if refuse_symlink and path.is_symlink():
        raise SymlinkRefusedError(f"{path.name} is a symlink; refusing to replace it")
    temp = _temp_copy(path, text, private=private)
    try:
        temp.replace(path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return path


def create_new_text(path: Path, text: str, *, private: bool = False) -> Path:
    """Create a file that must not exist yet, atomically and without races.

    The content goes to a temporary file first and is then hard-linked into place:
    ``os.link`` fails when the destination exists -- even as a dangling symlink planted
    to redirect the write -- so a concurrent creator is never overwritten. File systems
    without hard links fall back to an exclusive ``O_CREAT | O_EXCL`` create.

    Args:
        path: Destination (its parent is created when missing).
        text: Content.
        private: Make the file readable by the current user only.

    Returns:
        The destination path.

    Raises:
        FileExistsError: When ``path`` already exists (in any form).
        OSError: When the file cannot be written.
    """
    temp = _temp_copy(path, text, private=private)
    try:
        try:
            os.link(temp, path)
        except FileExistsError:
            raise
        except OSError:  # no hard links here (FAT, some network shares)
            _exclusive_copy(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def _exclusive_copy(source: Path, path: Path) -> None:
    """Copy a file to a destination that must not exist (``O_EXCL``, never a symlink).

    Args:
        source: File to copy.
        path: Destination.

    Raises:
        FileExistsError: When the destination exists.
        OSError: When it cannot be written.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, source.stat().st_mode & 0o777)
    with os.fdopen(fd, "wb") as handle:
        handle.write(source.read_bytes())
