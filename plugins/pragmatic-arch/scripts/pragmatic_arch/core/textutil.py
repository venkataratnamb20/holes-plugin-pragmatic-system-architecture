"""Small pure text helpers: secret redaction, line arithmetic and identifier tokens.

Redaction is a Pipeline of regex passes (private-key blocks, URL credentials, bearer
tokens, well-known token shapes, then ``key = value`` assignments). Every pass masks with
the same :func:`_mask` function, which leaves already-masked values untouched, so
:func:`redact` is idempotent. Only vendor-prefixed token shapes (``AKIA…``, ``ghp_…``)
keep their first characters, which are public format markers; passwords and other
generic values are masked entirely, because their first characters are the secret.
Book Step 8 (exposed passwords and sensitive data in logs): tool output must never
re-expose the secret it reports. Every pattern uses bounded
quantifiers around its anchors so redaction stays linear on minified or adversarial
input (hooks run it on every edit).

Examples:
    >>> redact('password = "hunter2hunter2"')
    'password = "****"'
    >>> tokens("getUserByID")
    ('get', 'user', 'by', 'id')
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Callable

MASK = "****"
"""Replacement for the hidden part of a secret."""

_KEEP = 4
_KEEP_MIN_LENGTH = 12  # shorter secrets are masked entirely: 4 chars would reveal too much
_ELLIPSIS = "…"

_MASKED = re.compile(r".{0,4}\*{4,}", re.DOTALL)
_REFERENCE = re.compile(
    r"""(?x)
    \$\{ | \{\{ | %\( | <[A-Za-z_]          # templating placeholders
    | \$[A-Z_][A-Z0-9_]*$                    # $ENV_VAR
    | (?:os\.environ|os\.getenv|getenv|process\.env|env\(|ENV\[
       |System\.getenv|Environment\.GetEnvironmentVariable|config\(|settings\.)
    """
)
_REFERENCE_WORDS = frozenset(
    {"None", "null", "NULL", "nil", "true", "false", "True", "False", "undefined"}
)

_PRIVATE_KEY = re.compile(
    r"(?P<head>-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----)"
    r"(?P<body>.*?)"
    r"(?P<tail>-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)
_URL_CREDENTIALS = re.compile(
    r"(?P<head>\b[a-z][a-z0-9+.-]{0,30}://[^:/@\s]{1,128}:)(?P<value>[^@/\s]{1,256})(?P<tail>@)",
    re.IGNORECASE,
)
_AUTH_HEADER = re.compile(
    r"(?P<head>\b(?:Bearer|Basic)\s+)(?P<value>[A-Za-z0-9\-._~+/]{8,}=*)",
    re.IGNORECASE,
)
_TOKEN_SHAPES = re.compile(
    r"""(?x)
    (?<![A-Za-z0-9_\-])
    (?P<value>
        (?:AKIA|ASIA)[0-9A-Z]{16}                       # AWS access key id
      | gh[pousr]_[A-Za-z0-9]{30,}                      # GitHub tokens
      | github_pat_[A-Za-z0-9_]{22,}                    # GitHub fine-grained PAT
      | xox[abposr]-[A-Za-z0-9-]{10,}                   # Slack
      | (?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}        # Stripe secret/restricted
      | AIza[0-9A-Za-z_\-]{35}                          # Google API key
      | sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}           # OpenAI / Anthropic
      | eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}  # JWT
    )
    (?![A-Za-z0-9_\-])
    """
)
_ASSIGNMENT = re.compile(
    r"""(?xi)
    (?P<head>
      (?<![\w.\-])[\w.\-]{0,64}?
      (?:password|passwd|pwd|secret|token|api[_\-]?key|access[_\-]?key|private[_\-]?key
         |credentials?|auth[_\-]?key|client[_\-]?secret)
      [\w.\-]{0,64}
      ["']?[ \t]{0,16}(?:=>|:=|[:=])[ \t]{0,16}
    )
    (?: "(?P<dq>[^"\n]+)"?
      | '(?P<sq>[^'\n]+)'?
      | (?P<bare>[^\s"']\S*)
    )
    """
)


def _mask(value: str, *, keep_prefix: bool = False) -> str:
    """Mask one secret value.

    Args:
        value: The secret text (without surrounding quotes).
        keep_prefix: Keep the first four characters of long values; only for vendor
            token shapes, whose prefix is a public format marker.

    Returns:
        ``value`` unchanged when it is already masked, otherwise :data:`MASK`, preceded
        by the first four characters when ``keep_prefix`` and the value has at least 12.
    """
    if _MASKED.fullmatch(value):
        return value
    keep = value[:_KEEP] if keep_prefix and len(value) >= _KEEP_MIN_LENGTH else ""
    return keep + MASK


def _is_reference(value: str) -> bool:
    """Tell whether an assigned value is an indirection rather than a literal secret.

    Args:
        value: The assigned value.

    Returns:
        ``True`` for environment lookups, template placeholders and null-like words.
    """
    return value in _REFERENCE_WORDS or bool(_REFERENCE.match(value))


def _replace_group(
    pattern: re.Pattern[str], fn: Callable[[re.Match[str]], str]
) -> Callable[[str], str]:
    """Build a redaction pass from a pattern and a match rewriter.

    Args:
        pattern: Compiled regular expression.
        fn: Function producing the replacement text for a match.

    Returns:
        A function applying the substitution to a whole text.
    """
    return lambda text: pattern.sub(fn, text)


def _private_key(match: re.Match[str]) -> str:
    """Mask the body of a PEM private-key block, keeping its armour lines.

    Args:
        match: Match of :data:`_PRIVATE_KEY`.

    Returns:
        The block with its body replaced by :data:`MASK`.
    """
    body = match.group("body")
    if body.strip() in ("", MASK):
        return match.group(0)
    tail = match.group("tail")
    return f"{match.group('head')}\n{MASK}" + (f"\n{tail}" if tail else "")


def _head_value_tail(match: re.Match[str]) -> str:
    """Mask the ``value`` group of a match and keep the rest verbatim.

    Args:
        match: Match with ``head`` and ``value`` (and optionally ``tail``) groups.

    Returns:
        The rewritten match text.
    """
    groups = match.groupdict()
    return f"{groups['head']}{_mask(groups['value'])}{groups.get('tail') or ''}"


def _token(match: re.Match[str]) -> str:
    """Mask a well-known token shape.

    Args:
        match: Match of :data:`_TOKEN_SHAPES`.

    Returns:
        The masked token (its vendor prefix kept).
    """
    return _mask(match.group("value"), keep_prefix=True)


def _assignment(match: re.Match[str]) -> str:
    """Mask the value of a ``secret-ish-key = value`` assignment.

    Args:
        match: Match of :data:`_ASSIGNMENT`.

    Returns:
        The assignment with its literal value masked; references are kept.
    """
    text = match.group(0)
    # The alternation guarantees exactly one of the value groups participated.
    name = next(n for n in ("dq", "sq", "bare") if match.group(n) is not None)
    value = match.group(name)
    if _is_reference(value):
        return text
    start, end = (pos - match.start() for pos in match.span(name))
    return text[:start] + _mask(value) + text[end:]


_PASSES: tuple[Callable[[str], str], ...] = (
    _replace_group(_PRIVATE_KEY, _private_key),
    _replace_group(_URL_CREDENTIALS, _head_value_tail),
    _replace_group(_AUTH_HEADER, _head_value_tail),
    _replace_group(_TOKEN_SHAPES, _token),
    _replace_group(_ASSIGNMENT, _assignment),
)


def redact(text: str) -> str:
    """Mask secrets (keys, tokens, passwords, private keys) in free text.

    Vendor token shapes keep their first four characters so the kind of credential stays
    recognisable; every other value (passwords, generic keys, URL credentials, bearer
    tokens) is replaced entirely. Unquoted assignment values run to the next whitespace.
    The function is idempotent.

    Args:
        text: Any text, typically an evidence snippet or a log line.

    Returns:
        The text with every recognised secret value masked.

    Examples:
        >>> redact("aws_key=AKIAIOSFODNN7EXAMPLE")
        'aws_key=AKIA****'
    """
    for apply_pass in _PASSES:
        text = apply_pass(text)
    return text


def line_of(text: str, offset: int) -> int:
    r"""Convert a character offset into a 1-based line number.

    Args:
        text: The full text.
        offset: Character offset; clamped into ``[0, len(text)]``.

    Returns:
        The 1-based line containing the offset.

    Examples:
        >>> line_of("a\nb", 2)
        2
    """
    clamped = min(max(offset, 0), len(text))
    return text.count("\n", 0, clamped) + 1


_WORDS = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")


def tokens(identifier: str) -> tuple[str, ...]:
    """Split a snake, camel, Pascal or kebab identifier into lowercase words.

    Args:
        identifier: Identifier such as ``getUserByID`` or ``user_id``.

    Returns:
        The ASCII words in order, lowercased.

    Examples:
        >>> tokens("HTTPServer_v2")
        ('http', 'server', 'v', '2')
    """
    return tuple(word.lower() for word in _WORDS.findall(identifier))


def line_text(text: str, line: int) -> str:
    """Return the content of one 1-based line (empty when out of range).

    Args:
        text: The full text.
        line: 1-based line number.

    Returns:
        The line without its terminator.
    """
    lines = text.splitlines()
    return lines[line - 1] if 1 <= line <= len(lines) else ""


def truncate(text: str, max_len: int) -> str:
    """Shorten text to ``max_len`` characters, marking the cut with an ellipsis.

    Args:
        text: Text to shorten.
        max_len: Maximum length of the result.

    Returns:
        The text itself when short enough, otherwise a prefix ending in ``…``.
    """
    if max_len <= 0:
        return ""
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + _ELLIPSIS


def evidence_at(text: str, line: int, *, max_len: int = 160) -> str:
    """Build a safe evidence snippet from one line of a file.

    The line is stripped and redacted *before* the final truncation (so a cut cannot
    leave half a secret unmatched). Very long (minified) lines are first clipped to a
    window several times ``max_len`` wide, which bounds the redaction cost while any
    secret visible in the final snippet still lies wholly inside the window.

    Args:
        text: Full file content.
        line: 1-based line number.
        max_len: Maximum snippet length.

    Returns:
        The redacted, stripped and truncated line.
    """
    return safe_evidence(line_text(text, line), max_len=max_len)


def safe_evidence(text: str, *, max_len: int = 160) -> str:
    """Make any snippet safe to show: stripped, clipped, redacted, then truncated.

    The text is clipped to a window several times ``max_len`` wide before redaction
    (bounding the cost on minified input); any secret visible in the final snippet still
    lies wholly inside that window, so it is always masked.

    Args:
        text: Raw snippet.
        max_len: Maximum length of the result.

    Returns:
        The redacted, truncated snippet.
    """
    window = text.strip()[: max(4 * max_len, 1024)]
    return truncate(redact(window), max_len)


def line_index(text: str) -> Callable[[int], int]:
    r"""Precompute line starts so many offsets map to lines in O(log n) each.

    Args:
        text: The full text.

    Returns:
        A function ``offset -> 1-based line`` (offsets are clamped like :func:`line_of`).

    Examples:
        >>> line_index("a\nb\nc")(4)
        3
    """
    starts = [i for i, char in enumerate(text) if char == "\n"]
    size = len(text)
    return lambda offset: bisect.bisect_left(starts, min(max(offset, 0), size)) + 1


_NAME_UNSAFE = re.compile(r"[^A-Za-z0-9 ._/-]+")
_NAME_CUT = "..."
NAME_CHARS = 40
"""Longest repository-controlled name shown to the model."""


def quote_name(text: str, *, max_len: int = NAME_CHARS, keep_end: bool = False) -> str:
    """Render a repository-controlled name (ADR title, module, file, component) as data.

    Hooks put such names into the model's context; a hostile repository could name a
    file or module after an instruction. Every character outside ``[A-Za-z0-9 ._/-]`` is
    dropped (so the name cannot close the quotes or carry markup), whitespace collapses,
    the length is capped and the result is wrapped in double quotes.

    Args:
        text: Untrusted name.
        max_len: Maximum length inside the quotes (``...`` marks a cut).
        keep_end: Keep the end instead of the start (file paths: the file name matters).

    Returns:
        The quoted, bounded name.

    Examples:
        >>> quote_name("0001 use `postgres`; now!")
        '"0001 use postgres now"'
    """
    cleaned = " ".join(_NAME_UNSAFE.sub(" ", _ANSI.sub("", text)).split())
    if len(cleaned) > max_len:
        room = max(max_len - len(_NAME_CUT), 0)
        cleaned = (
            _NAME_CUT + cleaned[len(cleaned) - room :].lstrip()
            if keep_end
            else cleaned[:room].rstrip() + _NAME_CUT
        )
    return f'"{cleaned}"'


_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]+")


def sanitize_line(text: str, *, max_len: int = 200) -> str:
    r"""Make repository-controlled text safe to show the model or a terminal.

    Removes ANSI escape sequences, control and bidi characters, collapses whitespace,
    redacts secrets and caps the length (Book Step 8: never trust input you did not
    produce; R4 SessionStart hardening).

    Args:
        text: Untrusted text such as an ADR title or a finding message.
        max_len: Maximum length of the result.

    Returns:
        A single printable line.

    Examples:
        >>> sanitize_line("\x1b[31mDrop\x1b[0m\ttables\n now")
        'Drop tables now'
    """
    plain = _CONTROL.sub(" ", _ANSI.sub("", text[: 8 * max(max_len, 1)]))
    return safe_evidence(" ".join(plain.split()), max_len=max_len)
