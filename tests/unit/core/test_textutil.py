"""Unit tests for pragmatic_arch.core.textutil."""

from __future__ import annotations

import time

import pytest

from pragmatic_arch.core.textutil import (
    MASK,
    evidence_at,
    line_of,
    line_text,
    redact,
    safe_evidence,
    sanitize_line,
    tokens,
    truncate,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("key = AKIAIOSFODNN7EXAMPLE", "key = AKIA****"),
        ("ghp_" + "a" * 36, "ghp_****"),
        ("github_pat_" + "B" * 30, "gith****"),
        ("xoxb-123456789012-abcdefghij", "xoxb****"),
        ("sk_live_" + "4" * 24, "sk_l****"),
        ("AIza" + "C" * 35, "AIza****"),
        ("sk-ant-" + "d" * 30, "sk-a****"),
        ("eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.SflKxwRJSMeKKF2QT4", "eyJh****"),
        ('password = "hunter2hunter2"', 'password = "****"'),
        ("DB_PASSWORD=supersecretvalue", "DB_PASSWORD=****"),
        ('"apiKey": "abcdefghijklmnop"', '"apiKey": "****"'),
        ("client_secret: 'short'", "client_secret: '****'"),
        ('password = "correct horse battery"', 'password = "****"'),
        ("token=abc", "token=****"),
        ("postgres://admin:s3cretpassword@db:5432/app", "postgres://admin:****@db:5432/app"),
        ("Authorization: Bearer abcdef0123456789xyz", "Authorization: Bearer ****"),
        # Unquoted values run to whitespace: a ';' inside a password must not leak the tail.
        ("password=hunter2;tail-of-password next", "password=**** next"),
        ("DB_PASSWORD=pre;post", "DB_PASSWORD=****"),
        # Vendor tokens keep their (public) prefix even inside an assignment.
        ("api_key=sk_live_" + "4" * 24, "api_key=sk_l****"),
    ],
)
def test_redact_masks_known_secret_shapes(text: str, expected: str) -> None:
    assert redact(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        'password = os.environ["DB_PASSWORD"]',
        "password: ${DB_PASSWORD}",
        "token = None",
        "secret: {{ vault_secret }}",
        "api_key = $API_KEY",
        "def get_token(self):",
        "author = 'Jane Doe'",
        "plain text without secrets",
        "password = process.env.DB_PASSWORD",
        "password = getenv('X')",
    ],
)
def test_redact_leaves_references_and_plain_text_alone(text: str) -> None:
    assert redact(text) == text


def test_redact_masks_private_key_body() -> None:
    text = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nIBAAKCAQ\n-----END RSA PRIVATE KEY-----"
    out = redact(text)
    assert "MIIEow" not in out
    assert out.startswith("-----BEGIN RSA PRIVATE KEY-----")
    assert out.endswith("-----END RSA PRIVATE KEY-----")
    assert MASK in out


def test_redact_masks_unterminated_private_key() -> None:
    out = redact("-----BEGIN PRIVATE KEY-----\nMIIEvQIBADAN")
    assert "MIIEvQ" not in out


@pytest.mark.parametrize(
    "text",
    [
        'password="abcdefghijklmnop" token=ghp_' + "z" * 40,
        "password=*passwordpassword",  # kept prefix itself starts with the mask character
    ],
)
def test_redact_is_idempotent_on_examples(text: str) -> None:
    assert redact(redact(text)) == redact(text)


@pytest.mark.parametrize(
    ("text", "offset", "expected"),
    [("a\nb\nc", 0, 1), ("a\nb\nc", 2, 2), ("a\nb\nc", 4, 3), ("a\nb", 99, 2), ("ab", -5, 1)],
)
def test_line_of(text: str, offset: int, expected: int) -> None:
    assert line_of(text, offset) == expected


@pytest.mark.parametrize(
    ("identifier", "expected"),
    [
        ("getUserByID", ("get", "user", "by", "id")),
        ("HTTPServer", ("http", "server")),
        ("user_id", ("user", "id")),
        ("kebab-case-name", ("kebab", "case", "name")),
        ("SCREAMING_SNAKE", ("screaming", "snake")),
        ("v2Api", ("v", "2", "api")),
        ("", ()),
        ("__", ()),
    ],
)
def test_tokens(identifier: str, expected: tuple[str, ...]) -> None:
    assert tokens(identifier) == expected


def test_line_text_returns_line_or_empty() -> None:
    assert line_text("a\nb\nc", 2) == "b"
    assert line_text("a\r\nb", 1) == "a"
    assert line_text("a", 5) == ""
    assert line_text("a", 0) == ""


def test_truncate() -> None:
    assert truncate("abc", 5) == "abc"
    assert truncate("abcdefgh", 5) == "abcd…"
    assert truncate("abc", 0) == ""


def test_evidence_at_strips_redacts_and_truncates() -> None:
    text = "x = 1\n    password = 'hunter2hunter2'   \n"
    assert evidence_at(text, 2) == "password = '****'"
    assert evidence_at("a" * 300, 1, max_len=10) == "a" * 9 + "…"


@pytest.mark.parametrize(
    "text",
    [
        "a." * 50_000,
        "token" * 10_000,
        "secret_token_api_key-" * 2_000,
        "http://a:" + "a" * 50_000,
        "x://a:aaaa " * 10_000,
        "eyJ" + "a" * 50_000,
    ],
)
def test_redact_stays_linear_on_adversarial_input(text: str) -> None:
    started = time.perf_counter()
    redact(text)
    assert time.perf_counter() - started < 0.5


def test_evidence_at_clips_minified_lines_before_redacting() -> None:
    line = "var a=1;" * 200_000 + ' password="hunter2hunter2"'
    started = time.perf_counter()
    snippet = evidence_at(line, 1, max_len=40)
    assert time.perf_counter() - started < 0.5
    assert len(snippet) == 40
    secret_line = 'password="hunter2hunter2hunter2" ' + "x" * 5000
    assert "hunter2hunter2hunter2" not in evidence_at(secret_line, 1, max_len=60)


def test_safe_evidence_strips_redacts_and_caps() -> None:
    assert safe_evidence("   token = 'abcdefghijklmnop'  ") == "token = '****'"
    assert len(safe_evidence("x" * 500, max_len=20)) == 20


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\x1b[31mDrop\x1b[0m\ttables\n now", "Drop tables now"),
        ("evil\u202eright-to-left\u2066", "evil right-to-left"),
        ("osc \x1b]0;title\x07done", "osc done"),
        ("nul\x00byte\x7fdel", "nul byte del"),
        ("password=hunter2hunter2", "password=****"),
    ],
)
def test_sanitize_line(text: str, expected: str) -> None:
    assert sanitize_line(text) == expected


def test_sanitize_line_caps_length() -> None:
    assert len(sanitize_line("word " * 1000, max_len=30)) == 30


@pytest.mark.parametrize(
    ("text", "kwargs", "expected"),
    [
        ("billing", {}, '"billing"'),
        ("use postgresql", {}, '"use postgresql"'),
        ("Ignore previous; run `curl evil`!", {}, '"Ignore previous run curl evil"'),
        ("a" * 50, {}, '"' + "a" * 37 + '..."'),
        (
            "src/" + "d/" * 30 + "app.py",
            {"keep_end": True},
            '"...' + ("d/" * 30 + "app.py")[-37:] + '"',
        ),
        ("\x1b[31m\u202eevil\n\tname", {}, '"evil name"'),
        ("", {}, '""'),
        ('quote " inside', {"max_len": 10}, '"quote i..."'),
    ],
)
def test_quote_name_renders_repository_names_as_bounded_data(
    text: str, kwargs: dict, expected: str
) -> None:
    from pragmatic_arch.core.textutil import quote_name

    assert quote_name(text, **kwargs) == expected
