"""Secret detection, the secret allowlist and evidence masking (Book Step 8, bonus issue).

Three families of detectors run on the lines that contain a rule's needles:

* **typed tokens** - shapes that identify a provider (AWS ``AKIA...``, GitHub ``ghp_``,
  ``<vendor>_live_`` payment keys, PEM private keys...): high precision on their own;
* **URL credentials** - ``scheme://user:password@host`` with a literal password;
* **generic assignments** - a secret-ish *name* (``password``, ``api_key``,
  ``client_secret``...) bound to a literal *value*, in code (``=``, ``:``, ``=>``), in
  ``.env``/properties/YAML/Dockerfile ``ENV`` syntax, in ADO.NET connection strings and
  as the default of an environment lookup (``getenv("API_KEY", "...")``). The value must
  look like a secret: not a reference (``${VAR}``, ``process.env``), not a placeholder
  (``changeme``, ``<token>``, ``xxx``), not a hash, path or identifier, at least eight
  characters; entropy and character classes separate H from M.

Allowlist and context (SPEC v1.1 section C.5): placeholder values are never reported;
files in ``fixtures``/``testdata`` and ``*.sample``/``.env.example`` are capped at L;
tests, examples, docs and dev set-ups (compose files) are capped at M, so hooks never
block them.

:func:`mask_secrets` hides every value the detectors recognise; the engine applies it to
all evidence before ``Rule.at`` redacts again, so no finding re-exposes a secret body.

Examples:
    >>> mask_secrets('db = "postgres://app:' + 'S3cr3t-Value' + '@db.internal/app"')
    'db = "postgres://app:****@db.internal/app"'
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

from pragmatic_arch.analyzers.security.source import (
    PRECISION_RANK,
    Hit,
    Precision,
    Source,
    windows,
)
from pragmatic_arch.core.textutil import tokens

MASK = "****"
"""Replacement for a secret value."""


@dataclass(frozen=True)
class _Typed:
    """One provider-specific token shape.

    Attributes:
        rule_id: Rule reported for a match.
        regex: Pattern with a ``value`` group holding the secret.
        keep: Leading characters of the value kept when masking (non-secret prefix).
        label: Short, non-secret description used as the finding key.
    """

    rule_id: str
    regex: re.Pattern[str]
    keep: int
    label: str


def _typed(rule_id: str, pattern: str, keep: int, label: str, flags: int = 0) -> _Typed:
    """Compile one typed token shape.

    Args:
        rule_id: Rule id.
        pattern: Regex with a ``value`` group.
        keep: Prefix length kept when masking.
        label: Finding key.
        flags: ``re`` flags.

    Returns:
        The shape.
    """
    return _Typed(rule_id, re.compile(pattern, flags), keep, label)


_B = r"(?<![A-Za-z0-9_\-])"
_E = r"(?![A-Za-z0-9_\-])"
_TYPED: tuple[_Typed, ...] = (
    _typed("SEC-SECRET-002", _B + r"(?P<value>(?:AKIA|ASIA)[0-9A-Z]{16})" + _E, 4, "aws-key-id"),
    _typed(
        "SEC-SECRET-003",
        r"aws_?secret_?access_?key[\"']?\s{0,8}[:=]\s{0,8}[\"']?(?P<value>[A-Za-z0-9/+=]{40})"
        r"(?![A-Za-z0-9/+=])",
        0,
        "aws-secret-key",
        re.IGNORECASE,
    ),
    _typed(
        "SEC-SECRET-004",
        _B + r"(?P<value>gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{22,255}"
        r"|glpat-[A-Za-z0-9_\-]{20,64})" + _E,
        4,
        "git-token",
    ),
    _typed("SEC-SECRET-005", _B + r"(?P<value>xox[abposr]-[A-Za-z0-9-]{10,200})", 4, "slack"),
    _typed(
        "SEC-SECRET-005",
        r"https://hooks\.slack\.com/services/(?P<value>T[A-Za-z0-9]{6,20}/B[A-Za-z0-9]{6,20}"
        r"/[A-Za-z0-9]{20,40})",
        0,
        "slack-webhook",
    ),
    _typed(
        "SEC-SECRET-006",
        _B + r"(?P<value>(?!pk_)[a-z][a-z0-9]{1,9}_live_[A-Za-z0-9]{16,200})" + _E,
        4,
        "live-key",
    ),
    _typed("SEC-SECRET-007", _B + r"(?P<value>AIza[0-9A-Za-z_\-]{35})" + _E, 4, "google-key"),
    _typed(
        "SEC-SECRET-008",
        _B + r"(?P<value>sk-(?:ant-[a-z0-9]{2,8}-|proj-)?(?=[A-Za-z0-9_\-]{0,200}[0-9])"
        r"(?=[A-Za-z0-9_\-]{0,200}[A-Z])[A-Za-z0-9_\-]{20,200})" + _E,
        4,
        "ai-key",
    ),
    _typed(
        "SEC-SECRET-009",
        _B + r"(?P<value>SG\.[\w\-]{22}\.[\w\-]{43}|npm_[A-Za-z0-9]{36}"
        r"|pypi-AgEIcHlwaS5vcmc[\w\-]{50,300}|shp(?:at|ss|ca|pa)_[a-fA-F0-9]{32}"
        r"|do[por]_v1_[a-f0-9]{64}|hvs\.[A-Za-z0-9_\-]{24,200})" + _E,
        4,
        "saas-token",
    ),
    _typed(
        "SEC-SECRET-009",
        r"AccountKey=(?P<value>[A-Za-z0-9+/]{80,100}={0,2})",
        0,
        "azure-account-key",
    ),
    _typed("SEC-SECRET-009", r"[?&]sig=(?P<value>[A-Za-z0-9%]{30,200})", 0, "azure-sas"),
    _typed(
        "SEC-SECRET-012",
        _B + r"(?P<value>eyJ[A-Za-z0-9_\-]{10,500}\.eyJ[A-Za-z0-9_\-]{10,2000}"
        r"\.[A-Za-z0-9_\-]{10,600})" + _E,
        4,
        "jwt",
    ),
)

_PRIVATE_KEY = re.compile(r"-----BEGIN[ A-Z0-9]{0,24}PRIVATE KEY(?: BLOCK)?-----")
_KEY_BODY = re.compile(r"^[A-Za-z0-9+/=]{40,}$")
_INLINE_BODY = re.compile(r"PRIVATE KEY(?: BLOCK)?-----(?:\\r)?\\n[A-Za-z0-9+/=]{40}")

_URL_CREDENTIALS = re.compile(
    r"\b(?P<scheme>[a-z][a-z0-9+.\-]{1,20})://(?P<user>[^:/@\s\"'`]{1,64}):"
    r"(?P<value>[^@/\s\"'`]{1,128})@(?P<host>[^/\s:\"'`?#]{1,255})",
    re.IGNORECASE,
)

_NAME = r"(?P<name>[A-Za-z_$][\w.$\-]{0,80})"
_QUOTED = re.compile(
    r"(?<![\w.$\-])(?:\[\s{0,4})?[\"']?" + _NAME + r"[\"']?(?:\s{0,4}\])?\s{0,8}"
    r"(?::=|=>|==|=|:)\s{0,8}(?:[bru]|f)?(?P<q>[\"'`])(?P<value>[^\"'`\n]{1,300})(?P=q)"
)
_ENV_STYLE = re.compile(
    r"^\s{0,40}(?:export\s{1,8})?" + _NAME + r"\s{0,8}[=:]\s{0,8}"
    r"(?P<value>[^\s\"'#{\[&*!|>][^\s#]{0,300})\s*(?:#.*)?$"
)
_DOCKER_ENV = re.compile(
    r"^\s{0,40}(?:ENV|ARG)\s{1,8}" + _NAME + r"(?:\s{0,8}=\s{0,8}|\s{1,8})"
    r"(?P<value>[^\s\"'$][^\s]{0,300})",
    re.IGNORECASE,
)
_CONNECTION = re.compile(
    r"[;\"']\s{0,4}(?P<name>password|pwd)\s{0,4}=\s{0,4}(?P<value>[^;\"'\s()\[\]{}]{4,128})",
    re.IGNORECASE,
)
_ENV_DEFAULT = re.compile(
    r"(?:getenv|environ\.get|environ\.setdefault|env\.get|config\.get)\(\s{0,8}[\"']"
    r"(?P<name>[\w.\-]{1,80})[\"']\s{0,8},\s{0,8}[\"'](?P<value>[^\"'\n]{1,300})[\"']"
    r"|process\.env\.(?P<jsname>\w{1,80})\s{0,8}(?:\?\?|\|\|)\s{0,8}[\"'`]"
    r"(?P<jsvalue>[^\"'`\n]{1,300})[\"'`]"
)

_STRONG_WORDS = frozenset(
    {"password", "passwd", "passphrase", "secret", "token", "apikey", "credential", "credentials"}
)
_WEAK_WORDS = frozenset({"pwd", "pass", "pw"})
_KEY_PREFIXES = frozenset(
    {
        "api",
        "access",
        "secret",
        "private",
        "auth",
        "signing",
        "encryption",
        "master",
        "session",
        "app",
        "license",
        "client",
        "service",
        "account",
        "hmac",
        "jwt",
    }
)
_SKIP_LAST = frozenset(
    {
        "url",
        "uri",
        "endpoint",
        "path",
        "file",
        "dir",
        "header",
        "name",
        "type",
        "id",
        "ids",
        "field",
        "column",
        "label",
        "policy",
        "length",
        "len",
        "min",
        "max",
        "pattern",
        "regex",
        "prompt",
        "placeholder",
        "hint",
        "template",
        "format",
        "ttl",
        "expiry",
        "expires",
        "expiration",
        "timeout",
        "version",
        "mode",
        "method",
        "kind",
        "ref",
        "env",
        "var",
        "algorithm",
        "alg",
        "count",
        "size",
        "provider",
        "store",
        "manager",
        "class",
        "service",
        "enabled",
        "required",
        "rotation",
        "schema",
        "scope",
        "scopes",
        "audience",
        "issuer",
        "location",
        "arn",
        "prefix",
        "suffix",
        "param",
        "parameter",
        "option",
        "options",
        "config",
        "setting",
        "settings",
        "flag",
        "route",
        "form",
        "input",
        "message",
        "error",
        "title",
        "text",
        "description",
        "help",
        "attribute",
        "property",
        "selector",
    }
)
_SKIP_ANY = frozenset({"hash", "hashed", "digest", "salt", "fingerprint", "checksum"})
_BOOLEAN_FIRST = frozenset({"is", "has", "use", "enable", "require", "show", "allow", "should"})

_REFERENCE = re.compile(
    r"^(?:\$|\{\{|%\(|%\{|#\{|<|@)|process\.env|os\.environ|getenv|env\(|secrets\.|vault:"
    r"|\$\{|\{\{"
)
_PLACEHOLDER_WORDS = (
    "changeme",
    "change-me",
    "change_me",
    "changethis",
    "change_this",
    "example",
    "dummy",
    "placeholder",
    "your_",
    "your-",
    "yourpassword",
    "xxx",
    "***",
    "todo",
    "fixme",
    "redacted",
    "replace",
    "insert",
    "enter",
    "sample",
    "fake",
    "mock",
    "notreal",
    "not-real",
    "test_",
    "_test",
    "<",
    ">",
)
_HASHED = re.compile(
    r"^(?:\$2[aby]?\$|\$argon2|\$[56]\$|pbkdf2_|sha256\$|\{bcrypt\}|\{ssha\})", re.IGNORECASE
)
_NAME_LIKE_VALUE = ("password", "passwd", "secret", "token", "apikey", "api_key", "api-key")
_IDENTIFIER = re.compile(r"^[a-z]+(?:[_.\-][a-z]+)?$")
_FILE_LIKE = re.compile(r"^[\w\-]{1,60}\.[a-z]{2,5}$")
_REPEATED = re.compile(r"(.)\1{5}")
_LITERALS = frozenset({"true", "false", "none", "null", "nil", "undefined", "yes", "no"})
_DEV_DEFAULTS = frozenset(
    {
        "postgres",
        "password",
        "pass",
        "root",
        "admin",
        "guest",
        "secret",
        "test",
        "dev",
        "mysql",
        "redis",
        "user",
        "sa",
        "rabbitmq",
    }
)
_MIN_VALUE = 8
_MIN_CONNECTION_VALUE = 4
_HIGH_ENTROPY = 3.0
_HIGH_CLASSES = 3
_ALL_CLASSES = 4


def entropy(value: str) -> float:
    """Shannon entropy of a string in bits per character.

    Args:
        value: Text.

    Returns:
        Entropy (0.0 for empty text).

    Examples:
        >>> entropy("aaaa"), round(entropy("abcd"), 1)
        (0.0, 2.0)
    """
    size = len(value)
    return -sum(n / size * math.log2(n / size) for n in Counter(value).values()) + 0.0


def _classes(value: str) -> int:
    """Count character classes (lower, upper, digit, other) in a value.

    Args:
        value: Text.

    Returns:
        Number of classes present (0-4).
    """
    return sum(
        (
            any(c.islower() for c in value),
            any(c.isupper() for c in value),
            any(c.isdigit() for c in value),
            any(not c.isalnum() for c in value),
        )
    )


def looks_fake(value: str) -> bool:
    """Tell whether a value is an obvious placeholder (SPEC v1.1 C.5 allowlist).

    Args:
        value: Candidate secret (non-empty).

    Returns:
        ``True`` for placeholders, references, repeated characters and documentation
        examples.

    Examples:
        >>> looks_fake("AKIA" + "X" * 16), looks_fake("${DB_PASSWORD}")
        (True, True)
    """
    lowered = value.lower()
    placeholder = any(word in lowered for word in _PLACEHOLDER_WORDS) or lowered.startswith("your")
    if placeholder or _REFERENCE.search(value):
        return True
    top = Counter(value).most_common(1)[0][1]
    return top * 2 >= len(value) or _REPEATED.search(value) is not None


def name_strength(name: str) -> str | None:
    """Classify an assigned name as a strong or weak secret name.

    Args:
        name: Variable, key or setting name.

    Returns:
        ``"strong"``, ``"weak"`` or ``None`` when it does not name a secret.

    Examples:
        >>> name_strength("DB_PASSWORD"), name_strength("secret_name"), name_strength("pwd")
        ('strong', None, 'weak')
    """
    words = tokens(name)
    if not words or words[-1] in _SKIP_LAST:
        return None
    if _SKIP_ANY.intersection(words) or words[0] in _BOOLEAN_FIRST:
        return None
    if _STRONG_WORDS.intersection(words):
        return "strong"
    if words[-1] == "key" and len(words) > 1 and words[-2] in _KEY_PREFIXES:
        return "strong"
    return "weak" if _WEAK_WORDS.intersection(words) else None


def value_tier(value: str, *, minimum: int = _MIN_VALUE) -> Precision | None:
    """Decide whether a literal value looks like a real secret, and how surely.

    Args:
        value: The assigned literal (without quotes).
        minimum: Minimum length for a value to count.

    Returns:
        ``"H"`` for long, varied values, ``"M"`` for weaker ones, ``None`` when the value
        is a reference, placeholder, literal word, hash, path, identifier or too short.

    Examples:
        >>> value_tier("changeme"), value_tier("Wh1sk" + "ers&Paws2019")
        (None, 'H')
    """
    text = value.strip()
    lowered = text.lower()
    spaces = sum(c.isspace() for c in text)
    sentence = spaces > 1 or (spaces == 1 and _classes(text) < _ALL_CLASSES)
    if len(text) < minimum or sentence or lowered in _LITERALS:
        return None
    if text.isdigit() or _HASHED.match(text) or looks_fake(text):
        return None
    if any(word in lowered for word in _NAME_LIKE_VALUE) or _IDENTIFIER.match(text):
        return None
    if text.startswith(("/", "./", "~/", "http")) or "://" in text or _FILE_LIKE.match(text):
        return None
    strong = len(text) >= _MIN_VALUE and (
        entropy(text) >= _HIGH_ENTROPY or _classes(text) >= _HIGH_CLASSES
    )
    return "H" if strong else "M"


def cap_for_context(precision: Precision, context: frozenset[str]) -> Precision:
    """Lower a secret finding's precision for allowlisted, test, example or doc files.

    Args:
        precision: Precision before context.
        context: Path context of the file.

    Returns:
        ``L`` for fixtures/allowlisted files, at most ``M`` for tests, examples, docs and
        dev set-ups, otherwise ``precision``.
    """
    if context & {"allowlist", "fixture"}:
        return "L"
    if context & {"test", "example", "docs", "dev"}:
        return lower_of(precision, "M")
    return precision


def lower_of(first: Precision, second: Precision) -> Precision:
    """Return the less precise of two tiers.

    Args:
        first: A tier.
        second: Another tier.

    Returns:
        The lower tier.

    Examples:
        >>> lower_of("H", "M"), lower_of("L", "M")
        ('M', 'L')
    """
    return first if PRECISION_RANK[first] <= PRECISION_RANK[second] else second


def _generic_matches(line: str, kinds: frozenset[str]) -> Iterator[tuple[str, str, int, int]]:
    """Find ``name = literal`` style assignments on one line (any supported syntax).

    Args:
        line: One line (or window).
        kinds: File kinds (select the unquoted syntaxes).

    Yields:
        ``(name, value, value_start, value_end)``.
    """
    for match in _QUOTED.finditer(line):
        yield match["name"], match["value"], match.start("value"), match.end("value")
    unquoted = []
    if kinds & {"env", "config", "yaml", "requirements", "text"}:
        unquoted.append(_ENV_STYLE)
    if "dockerfile" in kinds:
        unquoted.append(_DOCKER_ENV)
    for regex in unquoted:
        found = regex.search(line)
        if found:
            yield found["name"], found["value"], found.start("value"), found.end("value")
    for match in _ENV_DEFAULT.finditer(line):
        group, name = ("value", match["name"]) if match["name"] else ("jsvalue", match["jsname"])
        yield name, match[group], match.start(group), match.end(group)


def _candidates(line: str, kinds: frozenset[str]) -> list[tuple[str, str, int, int, int]]:
    """List every ``(name, value, start, end, minimum length)`` assignment on a line.

    Args:
        line: One line (or window).
        kinds: File kinds.

    Returns:
        Candidates; connection-string passwords accept shorter values.
    """
    found = [(n, v, s, e, _MIN_VALUE) for n, v, s, e in _generic_matches(line, kinds)]
    found.extend(
        (m["name"], m["value"], m.start("value"), m.end("value"), _MIN_CONNECTION_VALUE)
        for m in _CONNECTION.finditer(line)
    )
    return found


def _generic_hit(src: Source, number: int, line: str, offset: int) -> Hit | None:
    """Detect the most certain generic secret assignment on a line.

    Args:
        src: Source being scanned.
        number: 1-based line number.
        line: Window of the line.
        offset: Window offset within the line.

    Returns:
        The best hit on the line, if any.
    """
    best: Hit | None = None
    best_rank = 0
    for name, value, start, end, minimum in _candidates(line, src.kinds):
        strength = name_strength(name)
        tier = value_tier(value, minimum=minimum) if strength else None
        if tier is None:
            continue
        precision = tier if strength == "strong" else lower_of(tier, "M")
        if len(value.strip()) < _MIN_VALUE:
            precision = lower_of(precision, "M")
        precision = cap_for_context(precision, src.context)
        if PRECISION_RANK[precision] > best_rank:
            best_rank = PRECISION_RANK[precision]
            best = Hit(
                "SEC-SECRET-011",
                number,
                span=(offset + start, offset + end),
                key="-".join(tokens(name)),
                precision=precision,
            )
    return best


def _url_hits(src: Source, number: int, line: str, offset: int) -> Iterator[Hit]:
    """Detect URLs with literal credentials on one line.

    Args:
        src: Source being scanned.
        number: 1-based line number.
        line: Window of the line.
        offset: Window offset within the line.

    Yields:
        One hit per credential-bearing URL.
    """
    for match in _URL_CREDENTIALS.finditer(line):
        user, value = match["user"], match["value"]
        if looks_fake(value) or value.lower() in _DEV_DEFAULTS or value == user:
            continue
        yield Hit(
            "SEC-SECRET-010",
            number,
            span=(offset + match.start("value"), offset + match.end("value")),
            key=match["scheme"].lower(),
            precision=cap_for_context("H", src.context),
        )


def _private_key_hit(src: Source, number: int, line: str) -> Hit | None:
    """Detect a PEM private key whose body follows (inline or on the next line).

    Args:
        src: Source being scanned.
        number: 1-based line number.
        line: The line.

    Returns:
        A hit when a real key body is present.
    """
    match = _PRIVATE_KEY.search(line)
    if match is None:
        return None
    following = src.line(number + 1).strip()
    if not (_KEY_BODY.match(following) or _INLINE_BODY.search(line)):
        return None
    return Hit(
        "SEC-SECRET-001",
        number,
        span=match.span(),
        key="private-key",
        precision=cap_for_context("H", src.context),
    )


def _typed_hits(src: Source, number: int, line: str, offset: int) -> Iterator[Hit]:
    """Detect provider-specific tokens on one line.

    Args:
        src: Source being scanned.
        number: 1-based line number.
        line: Window of the line.
        offset: Window offset within the line.

    Yields:
        One hit per recognised token.
    """
    for shape in _TYPED:
        for match in shape.regex.finditer(line):
            if looks_fake(match["value"]):
                continue
            base: Precision = "M" if shape.rule_id == "SEC-SECRET-012" else "H"
            yield Hit(
                shape.rule_id,
                number,
                span=(offset + match.start("value"), offset + match.end("value")),
                key=shape.label,
                precision=cap_for_context(base, src.context),
            )


def secret_hits(src: Source, needles: tuple[str, ...]) -> Iterator[Hit]:
    """Run every secret detector on the lines that contain a needle.

    Generic assignments are skipped on lines where a typed token or URL credential was
    already found, so one secret yields one finding.

    Args:
        src: Source being scanned.
        needles: Lowercase needles of the secret rules that are wanted.

    Yields:
        Hits for ``SEC-SECRET-001`` .. ``SEC-SECRET-012``.
    """
    for number in src.lines_with(needles):
        full = src.line(number)
        key_hit = _private_key_hit(src, number, full)
        if key_hit is not None:
            yield key_hit
        for offset, window in windows(full):
            specific = [*_typed_hits(src, number, window, offset)]
            specific.extend(_url_hits(src, number, window, offset))
            yield from specific
            generic = None if specific else _generic_hit(src, number, window, offset)
            if generic is not None:
                yield generic


def _spans(line: str) -> list[tuple[int, int, int]]:
    """Collect ``(start, end, keep)`` of every secret value recognised on a line.

    Masking is deliberately broader than reporting: any literal bound to a secret-ish
    name is hidden, whatever its entropy, and only references stay readable.

    Args:
        line: Text.

    Returns:
        Spans, possibly overlapping.
    """
    spans = [
        (m.start("value"), m.end("value"), shape.keep)
        for shape in _TYPED
        for m in shape.regex.finditer(line)
    ]
    spans.extend((m.start("value"), m.end("value"), 0) for m in _URL_CREDENTIALS.finditer(line))
    spans.extend(
        (start, end, 0)
        for name, value, start, end, _ in _candidates(line, frozenset({"env", "dockerfile"}))
        if name_strength(name) and not _REFERENCE.search(value)
    )
    return spans


def mask_secrets(text: str) -> str:
    """Hide every secret value the detectors recognise in a line of text.

    Overlapping spans are merged; vendor prefixes (``AKIA``, ``ghp_``) stay visible so
    the kind of credential remains recognisable.

    Args:
        text: One line or a short snippet.

    Returns:
        The text with secret values replaced by ``****``.
    """
    merged: list[tuple[int, int, int]] = []
    for start, end, keep in sorted(_spans(text)):
        if merged and start < merged[-1][1]:
            first, last, kept = merged[-1]
            merged[-1] = (first, max(last, end), min(kept, keep))
        else:
            merged.append((start, end, keep))
    for start, end, keep in reversed(merged):
        text = text[: start + keep] + MASK + text[end:]
    return text
