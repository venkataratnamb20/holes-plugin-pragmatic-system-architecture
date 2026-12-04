"""Unit tests for pragmatic_arch.hooks.findings (analyzer calls, allowlist, rendering)."""

from __future__ import annotations

import types
from pathlib import Path

import pytest

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.model import Severity
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.hooks import findings as fx
from pragmatic_arch.hooks import io as hio

FAKE_AWS_KEY = "AKIA" + "Q7ZRN2LTWB5XKJ3M"
"""A syntactically valid, fake AWS key, assembled so secret scanners skip this file."""
DOC_AWS_KEY = "AKIA" + "IOSFODNN7EXAMPLE"
"""AWS's documented example key, assembled the same way."""

SECRET = Rule(
    "SEC-SECRET-TEST",
    "exposed-secret",
    Severity.HIGH,
    8,
    "Cloud access key in source.",
    "Load it from the environment or a secret manager; rotate it.",
)
SQLI = Rule(
    "SEC-SQLI-TEST",
    "sql-injection",
    Severity.HIGH,
    8,
    "SQL built from input.",
    "Use parameterised queries.",
)


def _env(modules: dict[str, types.ModuleType]) -> hio.HookEnv:
    def importer(name: str) -> types.ModuleType:
        if name in modules:
            return modules[name]
        raise ModuleNotFoundError(name)

    return hio.HookEnv(environ={}, now=0.0, clock=lambda: 0.0, deadline=1.0, import_module=importer)


def _module(name: str, **attrs: object) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


def test_invoke_returns_value_or_none_on_missing_or_failing_helpers() -> None:
    def boom(*_a: object) -> None:
        raise RuntimeError("analyzer bug")

    env = _env({"m": _module("m", ok=lambda x: x * 2, boom=boom)})
    assert fx.invoke(env, "m", "ok", 2) == 4
    assert fx.invoke(env, "m", "boom") is None
    assert fx.invoke(env, "m", "missing") is None
    assert fx.invoke(env, "nope", "x") is None


def test_call_findings_keeps_only_finding_objects() -> None:
    finding = SECRET.at("a.py", 1)
    env = _env(
        {
            "m": _module(
                "m",
                good=lambda: (finding, "junk", 3),
                scalar=lambda: 5,
                text=lambda: "abc",
                none=lambda: None,
            )
        }
    )
    assert fx.call_findings(env, "m", "good") == (finding,)
    assert fx.call_findings(env, "m", "scalar") == ()
    assert fx.call_findings(env, "m", "text") == ()
    assert fx.call_findings(env, "m", "none") == ()
    assert fx.call_findings(env, "m", "missing") == ()


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        (".env.example", True),
        ("config/.env.sample", True),
        ("deploy/.env.template", True),
        ("settings.ini.sample", True),
        ("app.yml.example", True),
        ("tests/fixtures/keys.py", True),
        ("pkg/testdata/token.txt", True),
        ("src/app.py", False),
        (".env", False),
        ("fixtures.py", False),
    ],
)
def test_allowlisted_path(path: str, allowed: bool) -> None:
    assert fx.allowlisted_path(path) is allowed


@pytest.mark.parametrize(
    ("line", "placeholder"),
    [
        ('API_KEY = "changeme"', True),
        ("password: dummy-password-123", True),
        ("token = " + DOC_AWS_KEY, True),
        ('secret = "xxxxxxxxxxxx"', True),
        ("SECRET=${SECRET_FROM_VAULT}", True),
        ("api_key: <your-api-key>", True),
        ("api_key = your_api_key_here", True),
        ('password = "placeholder"', True),
        ('password = "s3cr3t-Value-9"', False),
    ],
)
def test_placeholder_lines(line: str, placeholder: bool) -> None:
    assert fx.placeholder_line(f"first\n{line}\nlast", 2) is placeholder


def test_placeholder_line_out_of_range_or_missing() -> None:
    assert fx.placeholder_line("x", None) is False
    assert fx.placeholder_line("x", 9) is False


def test_is_secret_uses_the_helper_or_falls_back_to_the_category() -> None:
    secret, sqli = SECRET.at("a.py", 1), SQLI.at("a.py", 2)
    assert fx.is_secret(_env({}), secret) is True
    assert fx.is_secret(_env({}), sqli) is False
    module = _module(fx.SECURITY, is_secret_finding=lambda f: f.rule_id == "SEC-SQLI-TEST")
    env = _env({fx.SECURITY: module})
    assert fx.is_secret(env, sqli) is True
    assert fx.is_secret(env, secret) is False


def test_exempt_secret_by_path_or_placeholder() -> None:
    env = _env({})
    real = SECRET.at("src/a.py", 1)
    assert not fx.exempt_secret(env, real, "src/a.py", "key = " + FAKE_AWS_KEY)
    assert fx.exempt_secret(env, real, "tests/fixtures/a.py", "key = " + FAKE_AWS_KEY)
    assert fx.exempt_secret(env, real, "src/a.py", "key = changeme")
    assert not fx.exempt_secret(env, SQLI.at("src/a.py", 1), "tests/fixtures/a.py", "x")


def test_unsuppressed_honours_inline_markers_disabled_rules_and_locks() -> None:
    text = "a = 1\nkey = 'x'  # pa-ignore[SEC-SECRET-TEST]: fixture\nq = run(sql)\n"
    found = (SECRET.at("src/a.py", 2), SQLI.at("src/a.py", 3))
    assert fx.unsuppressed(found, "src/a.py", text, Config()) == (found[1],)
    disabled = Config(disabled_rules=frozenset({"SEC-SQLI-*"}))
    assert fx.unsuppressed(found, "src/a.py", text, disabled) == ()
    locked = Config(disabled_rules=frozenset({"SEC-SQLI-*"}), locked_rules=frozenset({"SEC-*"}))
    assert fx.unsuppressed(found, "src/a.py", text, locked) == found  # locked: unsuppressible
    assert fx.unsuppressed((), "src/a.py", text, Config()) == ()


def test_ignored_path() -> None:
    cfg = Config(ignore_paths=("legacy/**", "vendor"))
    assert fx.ignored_path("legacy/a.py", cfg)
    assert fx.ignored_path("vendor/x/y.py", cfg)
    assert not fx.ignored_path("src/a.py", cfg)


def test_relative_path_inside_outside_and_without_root(tmp_path: Path) -> None:
    inside = tmp_path / "src" / "a.py"
    assert fx.relative_path(tmp_path, str(inside)) == "src/a.py"
    assert fx.relative_path(tmp_path / "src", "/elsewhere/b.py") == "elsewhere/b.py"
    assert fx.relative_path(None, "C:\\work\\c.py") == "C:/work/c.py"


def test_describe_renders_one_safe_line() -> None:
    finding = SECRET.at("src/a.py", 7, evidence="key = " + FAKE_AWS_KEY)
    line = fx.describe(finding, max_len=400)
    assert line.startswith("HIGH SEC-SECRET-TEST L7: Cloud access key in source.")
    assert "Fix: Load it from the environment" in line
    assert "\n" not in line
    no_line = fx.describe(
        Rule("SEC-X-Y", "xss", "medium", 8, "m\x1b[31m!", "r").at("a.py"), max_len=99
    )
    assert no_line == "MEDIUM SEC-X-Y: m! Fix: r"
    assert len(fx.describe(finding, max_len=20)) == 20


def test_shown_severity() -> None:
    assert fx.shown(SECRET.at("a.py"))
    assert fx.shown(SQLI.at("a.py", severity=Severity.MEDIUM))
    assert not fx.shown(SQLI.at("a.py", severity=Severity.LOW))
