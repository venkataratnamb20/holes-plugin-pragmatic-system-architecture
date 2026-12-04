"""Where pragmatic-arch keeps its own files: plugin data, per-repo cache, hook state.

Nothing the plugin generates for itself lives inside the user's repository: a cloned
repository could otherwise plant a forged cache that the SessionStart hook would inject
into the model's context (R4 enterprise review). Layout::

    <plugin data>/cache/<sha256(realpath(root))[:16]>/last-review.json
    <plugin data>/state/<session>.jsonl
    <plugin data>/policy.json            (optional organisation policy)

``<plugin data>`` is ``$CLAUDE_PLUGIN_DATA`` when Claude Code provides it, else
``%LOCALAPPDATA%/pragmatic-arch`` on Windows or ``$XDG_DATA_HOME/pragmatic-arch``
(``~/.local/share/pragmatic-arch``) elsewhere.

Examples:
    >>> plugin_data_dir({"CLAUDE_PLUGIN_DATA": "/data"}).as_posix()
    '/data'
    >>> review_cache_path("/repo", {"CLAUDE_PLUGIN_DATA": "/data"}).name
    'last-review.json'
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path

DATA_ENV = "CLAUDE_PLUGIN_DATA"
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


def plugin_data_dir(env: Mapping[str, str], *, is_windows: bool | None = None) -> Path:
    """Locate the plugin's private data directory.

    Args:
        env: Environment mapping.
        is_windows: Platform override (defaults to ``os.name == "nt"``).

    Returns:
        The directory (not created).
    """
    explicit = env.get(DATA_ENV)
    if explicit:
        return Path(explicit)
    windows = os.name == "nt" if is_windows is None else is_windows
    if windows:
        base = env.get("LOCALAPPDATA") or str(_home(env) / "AppData" / "Local")
    else:
        base = env.get("XDG_DATA_HOME") or str(_home(env) / ".local" / "share")
    return Path(base) / APP_DIR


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
        ``<plugin data>/cache/<repo key>``.
    """
    return plugin_data_dir(env) / "cache" / repo_key(root)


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
        ``<plugin data>/state``.
    """
    return plugin_data_dir(env) / "state"


def policy_path(env: Mapping[str, str]) -> Path:
    """Return the organisation policy file location.

    Args:
        env: Environment mapping (``PRAGMATIC_ARCH_POLICY`` overrides).

    Returns:
        Path of the (possibly missing) policy file.
    """
    explicit = env.get(POLICY_ENV)
    return Path(explicit) if explicit else plugin_data_dir(env) / POLICY_FILENAME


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
