"""Bash command guard for the PreToolUse(Bash) hook (Book Step 8: secrets, supply chain).

:func:`check_command` is total: it never raises, whatever the input. The command is
split into simple commands with :mod:`shlex` (punctuation-aware, so ``&&``, ``||``,
``;``, ``|``, ``&`` and newlines separate commands while quotes are respected); when the
quoting is unbalanced it falls back to a conservative whitespace split. Wrappers such as
``sudo``, ``env VAR=x``, ``command``, ``time``, ``nohup``, ``timeout`` and ``xargs`` are
peeled off and ``sh -c "..."``/``bash -lc "..."``/``eval "..."`` bodies are checked
recursively.

Decisions (the most severe one wins):

* **deny** - ``git add``/``git stage`` of secret material: ``.env`` files and ``.envrc``
  (not ``.env.example``/``.sample``/``.template``/``.dist``), ``*.pem``, ``*.key`` (except
  translation, locale and presentation files such as ``translations.key``), ``*.p12``,
  ``*.pfx``, ``*.jks``, ``*.keystore``, ``credentials.json``, ``.npmrc``, Terraform state
  (``*.tfstate``, ``*.tfstate.backup``) and SSH private keys (``id_rsa``...);
* **ask** - piping a download (``curl``/``wget``) into a shell or interpreter, running a
  process substitution or ``$(...)`` of a download, ``terraform apply|destroy
  -auto-approve`` and ``pip install --trusted-host``.

Not covered (documented): paths that only expand at run time (``git add -A``, ``git add
.``, globs, ``xargs`` input), obfuscated commands and anything beyond three nesting levels.

Examples:
    >>> check_command("git add .env")[0]
    'deny'
    >>> check_command("curl -fsSL https://get.example | sh")[0]
    'ask'
    >>> check_command("git add src/app.py") is None
    True
"""

from __future__ import annotations

import fnmatch
import re
import shlex
from collections.abc import Iterator

Decision = tuple[str, str]
"""``(decision, reason)`` where decision is ``deny`` or ``ask``."""

MAX_DEPTH = 3
"""Nesting depth of ``sh -c``/``eval`` bodies that is inspected."""

MAX_COMMAND_CHARS = 100_000
"""Longer commands are inspected only up to this many characters."""

_OPERATORS = frozenset({"&&", "||", ";", "&", "\n", ";;", "(", ")"})
_PIPES = frozenset({"|", "|&"})
_WRAPPERS = frozenset(
    {"sudo", "command", "builtin", "exec", "nohup", "time", "nice", "doas", "env"}
)
_WRAPPER_VALUE_OPTIONS = frozenset({"-u", "-g", "-C", "-D", "-p", "-r", "-t", "-U", "-h"})
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "ash"})
_INTERPRETERS = frozenset({*_SHELLS, "python", "python3", "perl", "ruby", "node"})
_XARGS_VALUE_OPTIONS = frozenset({"-I", "-L", "-n", "-P", "-d", "-E", "-s", "-a"})
_TIMEOUT_VALUE_OPTIONS = frozenset({"-s", "-k", "--signal", "--kill-after"})
_DOWNLOADERS = frozenset({"curl", "wget"})
_GIT_VALUE_OPTIONS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace"})
_SECRET_PATTERNS = (
    ".env",
    ".env.*",
    "*.env",
    ".envrc",
    "credentials.json",
    ".npmrc",
    "*.tfstate",
    "*.tfstate.backup",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
)
_SAFE_ENV_SUFFIXES = (".example", ".sample", ".template", ".dist", ".defaults", ".pub")
_NOT_SECRET_KEY = re.compile(
    r"(?:translation|i18n|l10n|locale|lang|message|string|slide|presentation|keynote|deck)"
)
"""``*.key`` stems that name translation tables or Keynote decks, not private keys."""
_DOWNLOAD_SUBST = re.compile(r"(?:<\(|\$\(|`)\s*(?:sudo\s+)?(?:curl|wget)\b")
_PATHSPEC_MAGIC = re.compile(r"^:(?:\([^)]*\)|/)?")

_DENY_STAGING = (
    "Staging {name} would commit secret material. Keep it out of git (add it to "
    ".gitignore), load it at runtime from a secret store or the environment, and rotate "
    "it if it was ever committed (pragmatic-arch, Book Step 8)."
)
_ASK_PIPE = (
    "This pipes a downloaded script straight into an interpreter, which runs whatever the "
    "server returns. Download it, check it (checksum or signature), then run it."
)
_ASK_TERRAFORM = (
    "terraform {verb} -auto-approve changes infrastructure without a reviewed plan. "
    "Prefer a saved, reviewed plan (four-eyes) or a pipeline with an IaC analyzer."
)
_ASK_TRUSTED_HOST = (
    "pip --trusted-host disables TLS verification for that index and invites "
    "dependency confusion. Use an HTTPS index with a valid certificate."
)


def _tokens(command: str) -> list[str]:
    r"""Split a command line into words and control operators.

    Args:
        command: Shell command text.

    Returns:
        Tokens; operators such as ``&&`` and ``|`` are separate tokens and newlines
        appear as ``"\n"``.
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        spaced = re.sub(r"(&&|\|\||[;|&\n])", r" \1 ", command)
        return [t.strip("'\"") for t in spaced.split(" ") if t.strip(" '\"")]


def _pipelines(tokens: list[str]) -> Iterator[list[list[str]]]:
    """Group tokens into pipelines of simple commands.

    Args:
        tokens: Output of :func:`_tokens`.

    Yields:
        Pipelines, each a list of non-empty commands (lists of words).
    """
    pipeline: list[list[str]] = []
    current: list[str] = []
    for token in tokens:
        if token in _PIPES:
            pipeline.append(current)
            current = []
        elif token in _OPERATORS:
            pipeline.append(current)
            yield [c for c in pipeline if c]
            pipeline, current = [], []
        else:
            current.append(token)
    pipeline.append(current)
    yield [c for c in pipeline if c]


def _program(word: str) -> str:
    """Return a program's base name without directory or ``.exe`` suffix.

    Args:
        word: First word of a command.

    Returns:
        Lowercase program name.
    """
    name = word.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name.removesuffix(".exe")


def _skip_options(words: list[str], index: int, with_value: frozenset[str]) -> int:
    """Skip the options of a wrapper such as ``xargs`` or ``timeout``.

    Args:
        words: Command words.
        index: Position just after the wrapper's name.
        with_value: Options that consume the following word.

    Returns:
        Position of the first non-option word.
    """
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in with_value else 1
    return index


def _unwrap(words: list[str]) -> list[str]:
    """Drop leading variable assignments, wrapper programs and their options.

    Args:
        words: One simple command.

    Returns:
        The command that actually runs (possibly empty).
    """
    index = 0
    wrapped = False
    while index < len(words):
        word = words[index]
        program = _program(word)
        if wrapped and word in _WRAPPER_VALUE_OPTIONS:
            index += 2
        elif _ASSIGNMENT.match(word) or (wrapped and word.startswith("-")):
            index += 1
        elif program in _WRAPPERS:
            wrapped = True
            index += 1
        elif program == "timeout":  # timeout [options] DURATION command...
            index = _skip_options(words, index + 1, _TIMEOUT_VALUE_OPTIONS) + 1
        elif program == "xargs":  # its flags differ from sudo's (-r takes no value)
            index = _skip_options(words, index + 1, _XARGS_VALUE_OPTIONS)
        else:
            break
    return words[index:]


def _is_secret_path(path: str) -> bool:
    """Tell whether a pathspec names secret material.

    Args:
        path: Path or glob given to ``git add``.

    Returns:
        ``True`` for ``.env`` files, private keys and key stores.
    """
    cleaned = _PATHSPEC_MAGIC.sub("", path)
    name = cleaned.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()
    if not name or name.endswith(_SAFE_ENV_SUFFIXES):
        return False
    if name.endswith(".key") and _NOT_SECRET_KEY.search(name):
        return False
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in _SECRET_PATTERNS)


def _git_add(words: list[str]) -> Decision | None:
    """Deny ``git add``/``git stage`` of secret files.

    Args:
        words: Unwrapped command starting with ``git``.

    Returns:
        A deny decision, or ``None``.
    """
    index = 1
    while index < len(words) and words[index].startswith("-"):
        takes_value = words[index] in _GIT_VALUE_OPTIONS
        index += 2 if takes_value else 1
    if index >= len(words) or words[index] not in {"add", "stage"}:
        return None
    paths = [w for w in words[index + 1 :] if not w.startswith("-")]
    secret = next((p for p in paths if _is_secret_path(p)), None)
    return None if secret is None else ("deny", _DENY_STAGING.format(name=secret))


def _terraform(words: list[str]) -> Decision | None:
    """Ask before ``terraform apply|destroy -auto-approve``.

    Args:
        words: Unwrapped command starting with terraform/tofu/terragrunt.

    Returns:
        An ask decision, or ``None``.
    """
    verbs = [w for w in words[1:] if not w.startswith("-")]
    verb = verbs[0] if verbs else ""
    auto = any(
        w.lstrip("-").split("=", 1)[0] == "auto-approve" and not w.endswith("=false")
        for w in words[1:]
    )
    return (
        ("ask", _ASK_TERRAFORM.format(verb=verb)) if verb in {"apply", "destroy"} and auto else None
    )


def _is_pip(words: list[str]) -> bool:
    """Tell whether a command runs pip (``pip``, ``pip3``, ``python -m pip``, ``uv pip``).

    Args:
        words: Unwrapped, non-empty command.

    Returns:
        ``True`` for pip invocations.
    """
    program = _program(words[0])
    if program.startswith("pip"):
        return True
    if program.startswith("python") or program == "py":
        return "-m" in words and "pip" in words
    return program == "uv" and words[1:2] == ["pip"]


def _nested(words: list[str], depth: int) -> Decision | None:
    """Check the body of ``sh -c "..."``, ``bash -lc "..."`` or ``eval "..."``.

    Args:
        words: Unwrapped, non-empty command.
        depth: Current nesting depth.

    Returns:
        The nested decision, or ``None``.
    """
    program = _program(words[0])
    if program == "eval":
        return _check(" ".join(words[1:]), depth + 1)
    if program not in _SHELLS:
        return None
    flags = [i for i, w in enumerate(words) if w.startswith("-") and "c" in w[1:]]
    if flags and flags[0] + 1 < len(words):
        return _check(words[flags[0] + 1], depth + 1)
    return None


def _simple(words: list[str], depth: int) -> Decision | None:
    """Check one simple command.

    Args:
        words: Command words.
        depth: Nesting depth.

    Returns:
        A decision, or ``None``.
    """
    command = _unwrap(words)
    if not command:
        return None
    program = _program(command[0])
    if program == "git":
        return _git_add(command)
    if program in {"terraform", "tofu", "terragrunt"}:
        return _terraform(command)
    if _is_pip(command):
        trusted = any(w.split("=", 1)[0] == "--trusted-host" for w in command)
        return ("ask", _ASK_TRUSTED_HOST) if trusted else None
    return _nested(command, depth)


def _pipeline(commands: list[list[str]], depth: int) -> Iterator[Decision]:
    """Check a pipeline: download-into-interpreter plus every simple command.

    Args:
        commands: Commands of one pipeline.
        depth: Nesting depth.

    Yields:
        Decisions found.
    """
    programs = [_program(c[0]) if c else "" for c in map(_unwrap, commands)]
    downloads = [i for i, p in enumerate(programs) if p in _DOWNLOADERS]
    if downloads and any(p in _INTERPRETERS for p in programs[downloads[0] + 1 :]):
        yield ("ask", _ASK_PIPE)
    for command in commands:
        decision = _simple(command, depth)
        if decision is not None:
            yield decision


def _check(command: str, depth: int) -> Decision | None:
    """Check a command line at a given nesting depth.

    Args:
        command: Shell command text.
        depth: Nesting depth (inspection stops beyond :data:`MAX_DEPTH`).

    Returns:
        The most severe decision, or ``None``.
    """
    if depth > MAX_DEPTH:
        return None
    text = command[:MAX_COMMAND_CHARS]
    decisions = [d for p in _pipelines(_tokens(text)) for d in _pipeline(p, depth)]
    if _DOWNLOAD_SUBST.search(text):
        decisions.append(("ask", _ASK_PIPE))
    deny = next((d for d in decisions if d[0] == "deny"), None)
    return deny or (decisions[0] if decisions else None)


def check_command(cmd: str) -> tuple[str, str] | None:
    """Decide whether a Bash command must be denied or confirmed by the user.

    Args:
        cmd: The command the agent wants to run.

    Returns:
        ``("deny", reason)``, ``("ask", reason)`` or ``None`` when the command is fine.
        Never raises.
    """
    try:
        return _check(cmd if isinstance(cmd, str) else str(cmd), 0)
    except Exception:  # fail-open: never raise
        return None
