"""Unit tests for secret detection, the allowlist and masking (secrets.py).

Secret-shaped strings are assembled from fragments so none is written to disk.
"""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.security.engine import scan
from pragmatic_arch.analyzers.security.secrets import (
    MASK,
    cap_for_context,
    entropy,
    looks_fake,
    lower_of,
    mask_secrets,
    name_strength,
    value_tier,
)


def j(*parts: str) -> str:
    return "".join(parts)


STRONG = j("Wh1sk", "ers&Paws2019")
AWS_ID = j("AK", "IA", "Q2E0A8F3B7C1D9E4")


def secrets_in(path: str, text: str) -> list[tuple[str, str]]:
    return [
        (f.rule_id, f.confidence)
        for f in scan(path, text, min_precision="L")
        if f.category == "exposed-secret"
    ]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("DB_PASSWORD", "strong"),
        ("clientSecret", "strong"),
        ("PAYMENT_API_KEY", "strong"),
        ("site_key", None),
        ("db_pwd", "weak"),
        ("secret_name", None),
        ("password_hash", None),
        ("is_secret", None),
        ("", None),
        ("color", None),
    ],
)
def test_name_strength(name: str, expected: str | None) -> None:
    assert name_strength(name) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (STRONG, "H"),
        ("postgres", None),
        ("aabb1122", "M"),
        ("abcdefgh", None),
        ("short", None),
        ("true", None),
        ("12345678", None),
        ("$2b$12$abcdefghijklmnopqrstuv", None),
        ("vetdesk", None),
        ("bearer-token", None),
        ("https://example.org/x", None),
        ("./config.json", None),
        ("settings.yaml", None),
        ("two words here", None),
        ("one Space!9x", "H"),
        ("one space", None),
        ("YourPassword9!", None),
        ("pm_test_123456", None),
    ],
)
def test_value_tier(value: str, expected: str | None) -> None:
    assert value_tier(value) == expected


def test_entropy_and_fakes() -> None:
    assert entropy("") == 0.0
    assert entropy("abab") == 1.0
    assert looks_fake("xxxxxxxx")
    assert looks_fake("aaaaaaB1")
    assert looks_fake("<token>")
    assert not looks_fake(STRONG)


def test_context_caps_and_precision_order() -> None:
    assert cap_for_context("H", frozenset({"fixture"})) == "L"
    assert cap_for_context("H", frozenset({"test"})) == "M"
    assert cap_for_context("L", frozenset({"docs"})) == "L"
    assert cap_for_context("H", frozenset()) == "H"
    assert lower_of("M", "H") == "M"


def test_typed_tokens_are_capped_by_context() -> None:
    line = f'k = "{AWS_ID}"\n'
    assert secrets_in("src/cfg.py", line) == [("SEC-SECRET-002", "high")]
    assert secrets_in("tests/test_cfg.py", line) == [("SEC-SECRET-002", "medium")]
    assert secrets_in("tests/fixtures/cfg.py", line) == [("SEC-SECRET-002", "low")]


def test_private_key_with_inline_body() -> None:
    pem = j("-----BEGIN ", "PRIVATE KEY-----")
    body = "MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQ"
    text = f'{{"key": "{pem}\\n{body}\\n"}}\n'
    assert ("SEC-SECRET-001", "high") in secrets_in("svc.json", text)


def test_url_credentials_skip_dev_defaults_and_echoed_users() -> None:
    assert secrets_in("a.py", 'u = "postgres://postgres:postgres@localhost/db"\n') == []
    assert secrets_in("a.py", 'u = "amqp://guest:guest@mq/"\n') == []
    real = j('u = "mysql://app:', "Pr0d-Secret-77", '@db.internal/app"\n')
    assert secrets_in("a.py", real) == [("SEC-SECRET-010", "high")]


def test_generic_assignment_syntaxes() -> None:
    assert secrets_in(".env", j("SECRET_KEY=", STRONG, "\n")) == [("SEC-SECRET-011", "high")]
    assert secrets_in("Dockerfile", j("ENV API_TOKEN ", STRONG, "\n")) == [
        ("SEC-SECRET-011", "high")
    ]
    assert secrets_in("app.yaml", j("  client_secret: ", STRONG, "\n")) == [
        ("SEC-SECRET-011", "high")
    ]
    assert secrets_in("svc.py", j('key = os.getenv("API_KEY", "', STRONG, '")\n')) == [
        ("SEC-SECRET-011", "high")
    ]
    assert secrets_in("svc.ts", j("const k = process.env.API_TOKEN || '", STRONG, "';\n")) == [
        ("SEC-SECRET-011", "high")
    ]


def test_weak_names_short_connection_passwords_and_dev_files_are_medium() -> None:
    assert secrets_in("a.py", j('db_pwd = "', STRONG, '"\n')) == [("SEC-SECRET-011", "medium")]
    conn = 'cs = "Server=db;User Id=sa;Password=Ab1!xy;"\n'
    assert secrets_in("a.cs", conn) == [("SEC-SECRET-011", "medium")]
    compose = "      ConnectionStrings__Db: Server=db;Password=Test@12345;\n"
    assert secrets_in("docker-compose.yml", compose) == [("SEC-SECRET-011", "medium")]


def test_the_most_certain_assignment_on_a_line_wins() -> None:
    weak_first = j('cfg = {"db_pwd": "', STRONG, '", "password": "', STRONG, 'Z"}\n')
    assert secrets_in("a.py", weak_first) == [("SEC-SECRET-011", "high")]
    strong_first = j('cfg = {"password": "', STRONG, '", "db_pwd": "', STRONG, 'Z"}\n')
    assert secrets_in("a.py", strong_first) == [("SEC-SECRET-011", "high")]


def test_mask_secrets_merges_overlaps_and_keeps_vendor_prefixes() -> None:
    assert mask_secrets("nothing here") == "nothing here"
    masked = mask_secrets(f'aws_key = "{AWS_ID}"')
    assert AWS_ID[4:] not in masked
    assert MASK in masked
    keyed = mask_secrets(f"token: {AWS_ID}")
    assert keyed.count(MASK) == 1
    assert mask_secrets('password = "${DB_PASSWORD}"') == 'password = "${DB_PASSWORD}"'
