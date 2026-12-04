"""Property tests for pragmatic_arch.core.textutil (redaction safety and helpers)."""

from __future__ import annotations

import string

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.core.textutil import line_index, line_of, redact, sanitize_line, tokens

_SECRET_ALPHABET = string.ascii_letters + string.digits
_NULL_WORDS = {"None", "null", "NULL", "nil", "true", "false", "True", "False", "undefined"}
_secrets = st.text(alphabet=_SECRET_ALPHABET, min_size=1, max_size=64).filter(
    lambda s: s not in _NULL_WORDS
)
_noise = st.text(
    alphabet=string.ascii_letters + string.digits + " .,:;=_-/'\"\n\t{}()[]$*",
    max_size=200,
)
_keys = st.sampled_from(
    ["password", "DB_PASSWORD", "api_key", "apiKey", "client_secret", "token", "access_key"]
)
_seps = st.sampled_from(["=", " = ", ": ", ":", "="])
_quotes = st.sampled_from(["", '"', "'"])


@given(text=st.text(max_size=400))
def test_redact_is_idempotent(text: str) -> None:
    once = redact(text)
    assert redact(once) == once


@given(text=_noise)
def test_redact_is_idempotent_on_assignment_like_noise(text: str) -> None:
    once = redact(text)
    assert redact(once) == once


@given(key=_keys, sep=_seps, quote=_quotes, secret=_secrets)
def test_assignment_secret_middle_never_leaks(key: str, sep: str, quote: str, secret: str) -> None:
    prefix = f"{key}{sep}{quote}"
    out = redact(f"{prefix}{secret}{quote}\n")
    assert out.startswith(prefix)
    tail = out[len(prefix) :]
    assert secret[4:] == "" or secret[4:] not in tail
    if len(secret) < 12:
        assert secret not in tail


@given(
    before=_noise,
    after=_noise,
    body=st.text(alphabet=string.ascii_uppercase + string.digits, min_size=16, max_size=16),
)
def test_aws_key_middle_never_leaks_inside_noise(before: str, after: str, body: str) -> None:
    secret = "AKIA" + body
    out = redact(f"{before} {secret} {after}")
    middle = secret[4:]
    assert out.count(middle) <= f"{before} {after}".count(middle)


@given(text=st.text(max_size=200), offset=st.integers(min_value=-10, max_value=300))
def test_line_of_is_within_bounds(text: str, offset: int) -> None:
    line = line_of(text, offset)
    assert 1 <= line <= text.count("\n") + 1


@given(identifier=st.text(max_size=60))
def test_tokens_are_lowercase_alphanumeric(identifier: str) -> None:
    for token in tokens(identifier):
        assert token
        assert token == token.lower()
        assert token.isalnum()


_fragments = st.sampled_from(
    [
        "password",
        "token",
        "secret",
        "api_key",
        "=",
        ":",
        " ",
        "\n",
        '"',
        "'",
        ",",
        ";",
        "Bearer ",
        "AKIA",
        "ABCDEFGHIJKLMNOP",
        "://",
        "@",
        "/",
        "*",
        "****",
        "abcd",
        "xyz123",
        "-----BEGIN RSA PRIVATE KEY-----",
        "-----END RSA PRIVATE KEY-----",
        "ghp_",
        "None",
        "${X}",
        "os.environ",
        "=>",
        ":=",
        "eyJ",
        ".",
        "sk-",
        "_",
        "-",
    ]
)


@given(parts=st.lists(_fragments, max_size=40))
def test_redact_is_idempotent_on_adversarial_fragments(parts: list[str]) -> None:
    text = "".join(parts)
    once = redact(text)
    assert redact(once) == once


@given(text=st.text(max_size=300), offsets=st.lists(st.integers(-5, 320), max_size=20))
def test_line_index_agrees_with_line_of(text: str, offsets: list[int]) -> None:
    lookup = line_index(text)
    assert [lookup(o) for o in offsets] == [line_of(text, o) for o in offsets]


@given(text=st.text(max_size=400), max_len=st.integers(1, 120))
def test_sanitize_line_is_single_printable_line(text: str, max_len: int) -> None:
    out = sanitize_line(text, max_len=max_len)
    assert len(out) <= max_len
    assert "\n" not in out
    assert "\x1b" not in out
    assert all(ord(c) >= 32 for c in out)
