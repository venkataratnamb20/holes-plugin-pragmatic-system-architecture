r"""The one glob implementation used everywhere (config, snapshots, modules, suppressions).

Semantics follow ``.gitignore`` intuition and are identical on every OS (``fnmatch``
ignores case on Windows and lets ``*`` cross ``/``, so it is never used):

* matching is case-sensitive on POSIX-style relative paths (``\`` is converted to ``/``);
* ``*`` and ``?`` never cross ``/``; ``[abc]``/``[!abc]`` classes are escaped safely;
* ``**`` spans directories and ``**/`` matches zero or more directories;
* a pattern without ``/`` matches the base name anywhere, unless ``anchored=True``;
* a pattern with ``/`` (or a leading ``/``) is anchored at the root; a trailing ``/``
  means "everything below this directory".

Examples:
    >>> match_any("src/modules/billing/api.py", ["src/modules/*/api.py"])
    True
    >>> match_any("src/a.py", ["*.py"]), match_any("src/a.py", ["*.py"], anchored=True)
    (True, False)
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache

_WILDCARDS = frozenset("*?[")


def normalise(path: str) -> str:
    r"""Normalise a relative path or pattern to POSIX form.

    Args:
        path: Path such as ``./src\a.py`` or ``/legacy/**``.

    Returns:
        ``src/a.py`` style text without a leading ``./`` or ``/``.
    """
    text = path.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def _char_class(body: str) -> str | None:
    """Translate the body of a ``[...]`` glob class into a safe regex class.

    Every character is escaped; ``a-z`` stays a range only when it is ascending, and
    negated classes never match ``/`` so they stay inside one path segment.

    Args:
        body: Text between the brackets (``!`` prefix means negation).

    Returns:
        Regex character class, or ``None`` when the class is empty (then ``[`` is literal).
    """
    negate = body.startswith("!")
    chars = body[1:] if negate else body
    if not chars:
        return None
    parts, i = [], 0
    while i < len(chars):
        if i + 2 < len(chars) and chars[i + 1] == "-" and chars[i] <= chars[i + 2]:
            parts.append(f"{re.escape(chars[i])}-{re.escape(chars[i + 2])}")
            i += 3
        else:
            parts.append(re.escape(chars[i]))
            i += 1
    return ("[^/" if negate else "[") + "".join(parts) + "]"


def _translate(pattern: str) -> str:
    """Translate one normalised glob into a regular-expression body.

    Args:
        pattern: Normalised glob.

    Returns:
        Regex source (without anchors).
    """
    out, i = [], 0
    while i < len(pattern):
        char = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif char == "*":
            out.append("[^/]*")
            i += 1
        elif char == "?":
            out.append("[^/]")
            i += 1
        elif char == "[" and "]" in pattern[i + 2 :]:
            end = pattern.index("]", i + 2)
            klass = _char_class(pattern[i + 1 : end])
            out.append(klass or re.escape(char))
            i = end + 1 if klass else i + 1
        else:
            out.append(re.escape(char))
            i += 1
    return "".join(out)


@lru_cache(maxsize=4096)
def compile_glob(pattern: str, *, anchored: bool = False) -> re.Pattern[str]:
    """Compile a glob (cached by pattern text; never by path or snapshot).

    Args:
        pattern: Glob as written by the user or an analyzer.
        anchored: Anchor patterns without ``/`` at the root instead of matching base
            names anywhere.

    Returns:
        Fully anchored regular expression.
    """
    text = normalise(pattern)
    if text.endswith("/"):
        text += "**"
    # Repeated ``**`` segments add nothing but nested backtracking: collapse them.
    text = re.sub(r"(?:\*\*/)+\*\*(?=/|$)", "**", re.sub(r"(?:\*\*/){2,}", "**/", text))
    prefix = "^" if anchored or "/" in text else "^(?:.*/)?"
    return re.compile(prefix + _translate(text) + "$")


def match_glob(path: str, pattern: str, *, anchored: bool = False) -> bool:
    """Match a relative path against one glob.

    Args:
        path: POSIX (or Windows) relative path.
        pattern: Glob.
        anchored: See :func:`compile_glob`.

    Returns:
        ``True`` on a match.
    """
    return bool(compile_glob(pattern, anchored=anchored).match(normalise(path)))


def match_any(path: str, patterns: Iterable[str], *, anchored: bool = False) -> bool:
    """Match a relative path against any of several globs.

    Args:
        path: Relative path.
        patterns: Globs.
        anchored: See :func:`compile_glob`.

    Returns:
        ``True`` when at least one glob matches.
    """
    text = normalise(path)
    return any(compile_glob(p, anchored=anchored).match(text) for p in patterns)


def match_path_or_parent(path: str, patterns: Iterable[str]) -> bool:
    """Tell whether a path or any ancestor directory matches any glob.

    This gives ignore lists their ``.gitignore`` meaning: ignoring a directory ignores
    everything below it.

    Args:
        path: Relative path.
        patterns: Globs.

    Returns:
        ``True`` when the path or an ancestor matches.
    """
    globs = tuple(patterns)
    if not globs:
        return False
    parts = normalise(path).split("/")
    prefixes = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    return any(match_any(prefix, globs) for prefix in prefixes)


def literal_prefix(pattern: str) -> str:
    """Return the directory part of a glob before its first wildcard.

    Args:
        pattern: Glob such as ``src/modules/billing/**`` or ``src/*/api``.

    Returns:
        ``src/modules/billing`` style prefix (empty when the glob starts with one).
    """
    parts = []
    for part in normalise(pattern).rstrip("/").split("/"):
        if _WILDCARDS & set(part):
            break
        parts.append(part)
    return "/".join(parts)


def is_literal(pattern: str) -> bool:
    """Tell whether a glob contains no wildcard at all.

    Args:
        pattern: Glob.

    Returns:
        ``True`` for plain paths.
    """
    return not (_WILDCARDS & set(pattern))
