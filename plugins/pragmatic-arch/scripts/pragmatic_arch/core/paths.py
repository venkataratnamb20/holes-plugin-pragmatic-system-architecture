r"""Where pragmatic-arch keeps its own files: plugin home, per-repo cache, hook state.

Nothing the plugin generates for itself lives inside the user's repository: a cloned
repository could otherwise plant a forged cache that the SessionStart hook would inject
into the model's context (R4 enterprise review). Layout::

    <plugin home>/cache/<sha256(realpath(root))[:16]>/last-review.json
    <plugin home>/state/<session>.jsonl
    <plugin home>/policy.json            (optional organisation policy)

``<plugin home>`` is ``$PRAGMATIC_ARCH_HOME`` when set, else the per-user data directory
of the operating system:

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
import os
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
        env: Environment mapping (``PRAGMATIC_ARCH_HOME`` wins; ``CLAUDE_PLUGIN_DATA`` is
            deliberately ignored, see the module docstring).
        platform: ``sys.platform``-style name (defaults to the running platform).

    Returns:
        The directory (not created).

    Examples:
        >>> plugin_home({"LOCALAPPDATA": "C:/L"}, platform="win32").as_posix()
        'C:/L/pragmatic-arch'
    """
    explicit = env.get(HOME_ENV)
    if explicit:
        return Path(explicit)
    system = sys.platform if platform is None else platform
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


def atomic_write_text(path: Path, text: str) -> Path:
    r"""Write UTF-8 text with ``\n`` line endings atomically (temp file + ``os.replace``).

    Readers never observe a half-written file, which matters because hooks and reviews
    may run concurrently.

    Args:
        path: Destination file; its parent directory is created when missing.
        text: Content.

    Returns:
        The destination path.

    Raises:
        OSError: When the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed before os.replace
        "w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    )
    try:
        with handle:
            handle.write(text)
        Path(handle.name).replace(path)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise
    return path
