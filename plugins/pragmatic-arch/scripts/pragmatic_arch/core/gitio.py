r"""Git access through an injected runner so every consumer stays deterministic in tests.

All git calls go through a :data:`GitRunner` (``args -> stdout``). Production code builds
one with :func:`make_runner`, which never uses a shell, pins locale-independent output
options and enforces a timeout. Parsers are pure functions over git's stdout, and the
``format_*`` helpers are their inverses (used by test fakes and property tests).

The log format separates commits with ASCII RS (``\x1e``) and fields with ASCII US
(``\x1f``); neither appears in real subjects, names or e-mails, which makes the parser
robust against pipes, tabs and ``=>`` in commit subjects. ``git log -z`` keeps numstat
paths verbatim (renames arrive as separate old/new fields), so a file literally named
``a => b.py`` is never mistaken for a rename. The legacy newline form (no NUL) is still
parsed for hand-written inputs.

Hardening (R4/FIX-A): the runner resolves ``git`` to an absolute path from absolute
``PATH`` entries only (Windows ``CreateProcess`` would otherwise run a ``git.exe``
planted in the working directory) and removes the variables that redirect git to
another repository, index or object store.

Examples:
    >>> run = lambda args: "true\n"
    >>> is_repo(run)
    True
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GitRunner = Callable[[Sequence[str]], str]
"""Run git with the given arguments (without the leading ``git``) and return stdout.

Implementations raise :class:`GitError` on any failure.
"""

RECORD_SEP = "\x1e"
"""Separates commit records in :data:`LOG_FORMAT` output."""
FIELD_SEP = "\x1f"
"""Separates fields inside a commit header or a ref line."""

LOG_FORMAT = "--format=" + RECORD_SEP + FIELD_SEP.join(["%H", "%an", "%ae", "%at", "%P", "%s"])
REF_FORMAT = (
    f"--format=%(refname:short){FIELD_SEP}%(objectname){FIELD_SEP}%(*objectname)"
    f"{FIELD_SEP}%(creatordate:unix){FIELD_SEP}%(symref)"
)

_GIT_CONFIG_OVERRIDES = (
    # Repository-controlled config must not run code or change output (R4 hardening):
    "-c",
    "core.fsmonitor=",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.quotepath=off",
    "-c",
    "log.showSignature=false",
    "-c",
    "color.ui=never",
)
_SCRUBBED_ENV = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    }
)
"""Variables that would point git at another repository, index or object store."""
_CREATE_NO_WINDOW = 0x08000000  # subprocess.CREATE_NO_WINDOW, defined only on Windows
_HEADER_FIELDS = 6
_REF_FIELDS = 5
_STDERR_LIMIT = 300
_RENAME_BRACES = re.compile(r"^(?P<pre>.*?)\{(?P<old>[^{}]*) => (?P<new>[^{}]*)\}(?P<post>.*)$")
_C_ESCAPES = {
    "n": "\n", "t": "\t", '"': '"', "\\": "\\", "a": "\a", "b": "\b", "f": "\f",
    "r": "\r", "v": "\v",
}  # fmt: skip


class GitError(RuntimeError):
    """Raised when git is missing, times out, or exits with a non-zero status."""


@dataclass(frozen=True)
class FileChange:
    """Line churn of one file in one commit.

    Attributes:
        path: Repository-relative POSIX path after the commit.
        added: Added lines, or ``None`` for binary files.
        deleted: Deleted lines, or ``None`` for binary files.
        old_path: Previous path when git detected a rename, else ``None``.
    """

    path: str
    added: int | None
    deleted: int | None
    old_path: str | None = None


@dataclass(frozen=True)
class Commit:
    """One commit from ``git log``.

    Attributes:
        sha: Full commit hash.
        author: Author name.
        email: Author e-mail.
        timestamp: Author time as a Unix epoch (seconds).
        subject: First line of the message.
        parents: Parent hashes; two or more for merge commits.
        files: Per-file churn (empty for merge commits).
    """

    sha: str
    author: str
    email: str
    timestamp: int
    subject: str
    parents: tuple[str, ...]
    files: tuple[FileChange, ...]


@dataclass(frozen=True)
class Ref:
    """A branch or tag.

    Attributes:
        name: Short ref name (``main``, ``origin/feature-x``, ``v1.2.0``).
        sha: Commit hash the ref points to (annotated tags are peeled).
        timestamp: Creator date as Unix epoch (tagger date or commit date).
    """

    name: str
    sha: str
    timestamp: int


Spawn = Callable[..., Any]
"""Signature-compatible stand-in for :func:`subprocess.run` (injected in tests)."""
Which = Callable[[str], "str | None"]
"""Signature-compatible stand-in for :func:`shutil.which` (injected in tests)."""


def find_git(
    path_env: str,
    *,
    avoid: Iterable[str] = (),
    which: Which = shutil.which,
    is_windows: bool | None = None,
) -> str | None:
    """Locate the git executable using absolute ``PATH`` entries only.

    Relative entries (``.``, empty) and directories in ``avoid`` (the working directory,
    the repository) are skipped, and every candidate is an absolute path, so neither
    :func:`shutil.which` nor Windows ``CreateProcess`` ever searches the current
    directory.

    Args:
        path_env: Value of ``PATH``.
        avoid: Directories that must never provide git.
        which: Executable check (``shutil.which`` applies ``PATHEXT`` on Windows).
        is_windows: Platform override (defaults to ``os.name == "nt"``).

    Returns:
        Absolute path of git, or ``None`` when none is found.
    """
    windows = os.name == "nt" if is_windows is None else is_windows
    names = ("git.exe", "git") if windows else ("git",)
    avoided = {_dir_key(a) for a in avoid}
    for entry in path_env.split(os.pathsep):
        if not entry or not Path(entry).is_absolute() or _dir_key(entry) in avoided:
            continue
        for name in names:
            found = which(str(Path(entry) / name))
            if found:
                return found
    return None


def _dir_key(directory: str) -> str:
    """Normalise a directory for comparisons (absolute, symlinks resolved, OS case rules).

    Args:
        directory: Directory path.

    Returns:
        Comparable text.
    """
    return os.path.normcase(str(Path(directory).resolve()))


def _working_dir() -> tuple[str, ...]:
    """Return the current directory, or nothing when it no longer exists.

    Returns:
        A one-element tuple, or ``()``.
    """
    try:
        return (str(Path.cwd()),)
    except OSError:
        return ()


def make_runner(
    root: Path,
    timeout_s: float = 20.0,
    *,
    spawn: Spawn = subprocess.run,
    is_windows: bool | None = None,
    git: str | None = None,
) -> GitRunner:
    """Build the production :data:`GitRunner` for a repository.

    The runner executes ``<abs git> -C <root> -c core.fsmonitor= -c
    core.hooksPath=/dev/null -c core.quotepath=off ... <args>`` as an argv list (never a
    shell) with stdin from ``DEVNULL``, prompts and optional locks disabled, the
    repository-redirecting ``GIT_*`` variables removed, a timeout, stdout decoded as
    UTF-8 with replacement, and no console window on Windows. A leading ``"git"`` in
    ``args`` is tolerated and dropped.

    Args:
        root: Repository directory.
        timeout_s: Per-call timeout in seconds.
        spawn: Process launcher, :func:`subprocess.run` by default.
        is_windows: Platform override (defaults to ``os.name == "nt"``).
        git: Absolute git executable (found with :func:`find_git` when ``None``).

    Returns:
        A runner raising :class:`GitError` on failure.
    """
    env = {k: v for k, v in os.environ.items() if k.upper() not in _SCRUBBED_ENV}
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"})
    windows = os.name == "nt" if is_windows is None else is_windows
    extra: dict[str, Any] = {"creationflags": _CREATE_NO_WINDOW} if windows else {}
    executable = git or find_git(
        os.environ.get("PATH", ""), avoid=(*_working_dir(), str(root)), is_windows=windows
    )

    def run(args: Sequence[str]) -> str:
        argv = list(args[1:] if args and args[0] == "git" else args)
        if executable is None:
            raise GitError("git is not installed or not on PATH")
        command = [executable, "-C", str(root), *_GIT_CONFIG_OVERRIDES, *argv]
        try:
            done = spawn(
                command,
                capture_output=True,
                timeout=timeout_s,
                check=False,
                stdin=subprocess.DEVNULL,
                env=env,
                **extra,
            )
        except FileNotFoundError as exc:
            raise GitError("git is not installed or not on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"git {' '.join(argv[:1])} timed out after {timeout_s:g}s") from exc
        except OSError as exc:
            raise GitError(f"could not run git: {exc}") from exc
        if done.returncode != 0:
            detail = bytes(done.stderr).decode("utf-8", "replace").strip()[:_STDERR_LIMIT]
            raise GitError(f"git {' '.join(argv[:1])} failed ({done.returncode}): {detail}")
        return bytes(done.stdout).decode("utf-8", "replace")

    return run


def is_repo(run: GitRunner) -> bool:
    """Tell whether the runner points inside a git work tree.

    Args:
        run: Git runner.

    Returns:
        ``True`` when ``git rev-parse --is-inside-work-tree`` answers ``true``.
    """
    try:
        return run(["rev-parse", "--is-inside-work-tree"]).strip() == "true"
    except GitError:
        return False


def _since_arg(epoch: int) -> str:
    """Render ``--since`` in a date format every git version parses unambiguously.

    Args:
        epoch: Unix timestamp.

    Returns:
        The ``--since=...`` argument.
    """
    stamp = datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S +0000")
    return f"--since={stamp}"


def log(
    run: GitRunner,
    *,
    max_commits: int = 5000,
    since_epoch: int | None = None,
    paths: Sequence[str] = (),
) -> tuple[Commit, ...]:
    """Read commit history with per-file numstat churn (newest first, merges included).

    ``--relative`` makes numstat paths relative to the runner's directory, so a project
    living in a monorepo sub-directory gets paths that match its own snapshot (changes
    outside that directory are omitted from ``files``).

    Args:
        run: Git runner.
        max_commits: Maximum number of commits to read.
        since_epoch: Only commits newer than this Unix timestamp, when given.
        paths: Restrict history to these repository-relative paths.

    Returns:
        Parsed commits.

    Raises:
        GitError: When git fails.
    """
    args = [
        "log",
        f"--max-count={max_commits}",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--relative",
        "--numstat",
        "-z",
        LOG_FORMAT,
    ]
    if since_epoch is not None:
        args.append(_since_arg(since_epoch))
    if paths:
        args.extend(["--", *paths])
    return parse_log(run(args))


def _unquote_c(raw: str) -> str:
    r"""Decode a C-style quoted path as printed by git (``"a\tb"``, octal UTF-8 bytes).

    Args:
        raw: Path text, possibly wrapped in double quotes.

    Returns:
        The decoded path, or ``raw`` unchanged when it is not a complete quoted string.
    """
    if len(raw) < 2 or not (raw.startswith('"') and raw.endswith('"')):
        return raw
    body, out, i = raw[1:-1], bytearray(), 0
    while i < len(body):
        char = body[i]
        if char == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            octal = body[i + 1 : i + 4]
            if len(octal) == 3 and all(c in "01234567" for c in octal):
                out.append(int(octal, 8))
                i += 4
                continue
            out.extend(_C_ESCAPES.get(nxt, nxt).encode())
            i += 2
            continue
        out.extend(char.encode())
        i += 1
    return out.decode("utf-8", "replace")


def _clean(path: str) -> str:
    """Collapse empty segments produced by rename-brace expansion.

    Args:
        path: POSIX path.

    Returns:
        The path without ``//`` or leading/trailing slashes.
    """
    return "/".join(part for part in path.split("/") if part)


def parse_numstat_path(raw: str) -> tuple[str, str | None]:
    """Decode the path column of a ``--numstat`` line, resolving rename notation.

    Args:
        raw: Third column of a numstat line, e.g. ``src/{old => new}/a.py``.

    Returns:
        ``(new_path, old_path)``; ``old_path`` is ``None`` when there was no rename.

    Examples:
        >>> parse_numstat_path("lib/{a => b}/x.py")
        ('lib/b/x.py', 'lib/a/x.py')
    """
    text = _unquote_c(raw)
    braces = _RENAME_BRACES.match(text)
    if braces:
        pre, post = braces.group("pre"), braces.group("post")
        old = _clean(pre + braces.group("old") + post)
        new = _clean(pre + braces.group("new") + post)
        return new, old
    if " => " in text:
        old, new = text.split(" => ", 1)
        return new, old
    return text, None


def _count(raw: str) -> int | None:
    """Parse a numstat count, mapping git's binary marker ``-`` to ``None``.

    Args:
        raw: Count column.

    Returns:
        The count, or ``None`` for binary files.

    Raises:
        ValueError: When the column is neither a number nor ``-``.
    """
    return None if raw == "-" else int(raw)


def _parse_numstat(lines: Iterable[str]) -> tuple[FileChange, ...]:
    """Parse numstat lines, skipping anything malformed.

    Args:
        lines: Lines following a commit header.

    Returns:
        File changes in output order.
    """
    changes = []
    for line in lines:
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        try:
            added, deleted = _count(parts[0]), _count(parts[1])
        except ValueError:
            continue
        path, old_path = parse_numstat_path(parts[2])
        changes.append(FileChange(path, added, deleted, old_path))
    return tuple(changes)


def _parse_numstat_z(body: str) -> tuple[FileChange, ...]:
    """Parse ``--numstat -z`` entries: paths are verbatim, renames use two extra fields.

    Args:
        body: NUL-separated entries following a commit header.

    Returns:
        File changes in output order; malformed or truncated entries are skipped.
    """
    tokens = iter(body.lstrip("\n").split("\0"))
    changes = []
    for token in tokens:
        parts = token.split("\t", 2)
        if len(parts) != 3:
            continue
        try:
            added, deleted = _count(parts[0]), _count(parts[1])
        except ValueError:
            continue
        if parts[2]:
            changes.append(FileChange(parts[2], added, deleted))
            continue
        old, new = next(tokens, ""), next(tokens, "")
        if old and new:
            changes.append(FileChange(new, added, deleted, old))
    return tuple(changes)


def _parse_record(record: str) -> Commit | None:
    """Parse one RS-delimited commit record (``-z`` form, or the legacy newline form).

    Args:
        record: Header followed by numstat entries.

    Returns:
        The commit, or ``None`` when the header is malformed.
    """
    nul = "\0" in record
    header, _, body = record.partition("\0" if nul else "\n")
    fields = header.split(FIELD_SEP)
    if len(fields) < _HEADER_FIELDS:
        return None
    sha, author, email, stamp, parents = fields[:5]
    try:
        timestamp = int(stamp)
    except ValueError:
        return None
    subject = FIELD_SEP.join(fields[5:])
    files = _parse_numstat_z(body) if nul else _parse_numstat(body.splitlines())
    return Commit(sha, author, email, timestamp, subject, tuple(parents.split()), files)


def parse_log(output: str) -> tuple[Commit, ...]:
    """Parse the stdout of :func:`log` (``LOG_FORMAT`` plus ``--numstat``).

    Args:
        output: Raw git stdout.

    Returns:
        Commits in output order; malformed records are skipped.
    """
    parsed = (_parse_record(chunk) for chunk in output.split(RECORD_SEP)[1:])
    return tuple(c for c in parsed if c is not None)


def _format_change(change: FileChange) -> str:
    """Render one ``--numstat -z`` entry.

    Args:
        change: File change.

    Returns:
        ``added<TAB>deleted<TAB>path<NUL>``, or ``added<TAB>deleted<TAB><NUL>old<NUL>new<NUL>``
        for a rename.
    """
    added = "-" if change.added is None else str(change.added)
    deleted = "-" if change.deleted is None else str(change.deleted)
    if change.old_path is None:
        return f"{added}\t{deleted}\t{change.path}\0"
    return f"{added}\t{deleted}\t\0{change.old_path}\0{change.path}\0"


def format_log(commits: Iterable[Commit]) -> str:
    """Render commits exactly as :func:`log` receives them from ``git log -z`` (inverse of parse).

    Args:
        commits: Commits to render.

    Returns:
        Text that :func:`parse_log` turns back into the same commits.
    """
    chunks = []
    for c in commits:
        header = FIELD_SEP.join(
            [c.sha, c.author, c.email, str(c.timestamp), " ".join(c.parents), c.subject]
        )
        numstat = "".join(_format_change(f) for f in c.files)
        chunks.append(f"{RECORD_SEP}{header}\0" + (f"\n{numstat}" if numstat else ""))
    return "".join(chunks)


def parse_refs(output: str) -> tuple[Ref, ...]:
    """Parse ``git for-each-ref`` output produced with :data:`REF_FORMAT`.

    Annotated tags are peeled to their commit; symbolic refs (``origin/HEAD``) and
    malformed lines are skipped.

    Args:
        output: Raw git stdout.

    Returns:
        Refs in output order.
    """
    refs = []
    for line in output.splitlines():
        fields = line.split(FIELD_SEP)
        if len(fields) != _REF_FIELDS or fields[4]:
            continue
        name, sha, peeled, stamp, _ = fields
        try:
            refs.append(Ref(name, peeled or sha, int(stamp)))
        except ValueError:
            continue
    return tuple(refs)


def format_refs(refs: Iterable[Ref]) -> str:
    """Render refs in :data:`REF_FORMAT` (inverse of :func:`parse_refs`).

    Args:
        refs: Refs to render.

    Returns:
        for-each-ref style text.
    """
    return "".join(FIELD_SEP.join([r.name, r.sha, "", str(r.timestamp), ""]) + "\n" for r in refs)


def tags(run: GitRunner) -> tuple[Ref, ...]:
    """List tags with their peeled commit and creation time.

    Args:
        run: Git runner.

    Returns:
        Tags as :class:`Ref` objects.

    Raises:
        GitError: When git fails.
    """
    return parse_refs(run(["for-each-ref", REF_FORMAT, "refs/tags"]))


def branches(run: GitRunner, *, remote: bool = False) -> tuple[Ref, ...]:
    """List local (or remote-tracking) branches with their tip commit time.

    Args:
        run: Git runner.
        remote: List ``refs/remotes`` instead of ``refs/heads``.

    Returns:
        Branches as :class:`Ref` objects (symbolic refs such as ``origin/HEAD`` skipped).

    Raises:
        GitError: When git fails.
    """
    namespace = "refs/remotes" if remote else "refs/heads"
    return parse_refs(run(["for-each-ref", REF_FORMAT, namespace]))


def ls_files(run: GitRunner) -> tuple[str, ...]:
    """List tracked plus untracked-but-not-ignored files (``git ls-files -z -co``).

    Paths are relative to the runner's directory, use ``/`` and are NUL-separated by git,
    so names with spaces, quotes or newlines survive intact.

    Args:
        run: Git runner.

    Returns:
        Paths in git's order (duplicates removed).

    Raises:
        GitError: When git fails or the directory is not a work tree.
    """
    output = run(["ls-files", "-z", "-co", "--exclude-standard"])
    return tuple(dict.fromkeys(p for p in output.split("\0") if p))


def merge_commits(commits: Sequence[Commit]) -> tuple[Commit, ...]:
    """Select merge commits (two or more parents).

    Args:
        commits: Commits from :func:`log`.

    Returns:
        Only the merge commits, order preserved.
    """
    return tuple(c for c in commits if len(c.parents) >= 2)
