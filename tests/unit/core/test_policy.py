"""Unit tests for pragmatic_arch.core.policy and its effect on load_config."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.core.config import CONFIG_FILENAME, Config, HookSettings, load_config
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.policy import Policy, apply_policy, load_policy, parse_policy

MakeRepo = Callable[..., Path]


def test_parse_policy_accepts_all_keys() -> None:
    policy = parse_policy(
        {"min_security_block": "high", "locked_rules": ["SEC-*"], "max_ignore_globs": 2},
        "/etc/p.json",
    )
    assert policy == Policy("high", frozenset({"SEC-*"}), 2, "/etc/p.json")


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ([], "expected a JSON object"),
        ({"bogus": 1}, "policy.bogus: unknown key"),
        ({"min_security_block": "max"}, "min_security_block"),
        ({"locked_rules": "SEC-*"}, "locked_rules"),
        ({"locked_rules": [""]}, "locked_rules"),
        ({"max_ignore_globs": -1}, "max_ignore_globs"),
        ({"max_ignore_globs": True}, "max_ignore_globs"),
    ],
)
def test_parse_policy_rejects_invalid(data: object, fragment: str) -> None:
    with pytest.raises(ConfigError, match=fragment):
        parse_policy(data)


def test_apply_policy_raises_floors_and_records_warnings() -> None:
    cfg = Config(
        hooks=HookSettings(security_block="off"),
        disabled_rules=frozenset({"SEC-SECRET-001", "MOD-CYCLE", "SEC-*"}),
        ignore_paths=("a/**", "b/**", "c/**"),
    )
    policy = Policy("secrets", frozenset({"SEC-SECRET-*"}), 2, "/p.json")
    out = apply_policy(cfg, policy)
    assert out.hooks.security_block == "secrets"
    assert out.ignore_paths == ("a/**", "b/**")
    assert out.locked_rules == frozenset({"SEC-SECRET-*"})
    assert out.policy_source == "/p.json"
    assert out.warnings == (
        "policy raised hooks.security_block to 'secrets'",
        "policy keeps locked rules enabled: SEC-*, SEC-SECRET-001",
        "policy honours only the first 2 ignore_paths entries",
    )


def test_apply_policy_leaves_compliant_configs_alone() -> None:
    cfg = Config(hooks=HookSettings(security_block="high"), ignore_paths=("a/**",))
    assert apply_policy(cfg, Policy()) is cfg
    out = apply_policy(cfg, Policy("secrets", frozenset(), 5, "/p.json"))
    assert (out.hooks, out.ignore_paths, out.warnings) == (cfg.hooks, cfg.ignore_paths, ())


def test_load_policy_from_env_path_and_data_dir(tmp_path: Path) -> None:
    assert load_policy({"PRAGMATIC_ARCH_HOME": str(tmp_path)}) == Policy()
    (tmp_path / "policy.json").write_text('{"max_ignore_globs": 1}', encoding="utf-8")
    assert load_policy({"PRAGMATIC_ARCH_HOME": str(tmp_path)}).max_ignore_globs == 1
    explicit = tmp_path / "org.json"
    explicit.write_text('{"locked_rules": ["X-Y"]}', encoding="utf-8")
    policy = load_policy({"PRAGMATIC_ARCH_POLICY": str(explicit)})
    assert policy.locked_rules == frozenset({"X-Y"})
    assert policy.source == str(explicit)


def test_load_policy_rejects_broken_files(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    with pytest.raises(ConfigError, match="policy: cannot load"):
        load_policy({"PRAGMATIC_ARCH_POLICY": str(bad)})


def test_load_config_applies_policy_even_without_project_file(
    make_repo: MakeRepo, tmp_path: Path
) -> None:
    policy = tmp_path / "org.json"
    policy.write_text(
        json.dumps({"min_security_block": "high", "locked_rules": ["SEC-*"]}), encoding="utf-8"
    )
    env = {"PRAGMATIC_ARCH_POLICY": str(policy)}
    root = make_repo(
        {
            CONFIG_FILENAME: json.dumps(
                {"hooks": {"security_block": "off"}, "disabled_rules": ["SEC-LOG-002"]}
            )
        }
    )
    cfg = load_config(root, env)
    assert cfg.hooks.security_block == "high"
    assert cfg.locked_rules == frozenset({"SEC-*"})
    empty = tmp_path / "empty"
    empty.mkdir()
    assert load_config(empty, env).hooks.security_block == "high"


@pytest.mark.parametrize("kind", ["fifo", "huge", "deep"])
def test_load_policy_rejects_hostile_files_quickly(tmp_path: Path, kind: str) -> None:
    import os
    import time

    from pragmatic_arch.core.fs import MAX_CONFIG_BYTES

    path = tmp_path / "policy.json"
    if kind == "fifo":
        if not hasattr(os, "mkfifo"):
            pytest.skip("needs FIFOs")
        os.mkfifo(path)
    elif kind == "huge":
        path.write_text("{}" + " " * MAX_CONFIG_BYTES, encoding="utf-8")
    else:
        path.write_bytes(b"[" * 100_000)
    started = time.monotonic()
    with pytest.raises(ConfigError, match="policy: cannot load"):
        load_policy({"PRAGMATIC_ARCH_POLICY": str(path)})
    assert time.monotonic() - started < 1


@pytest.mark.parametrize(
    ("glob", "expected"),
    [
        ("**", True),
        ("*", True),
        ("**/*", True),
        ("*/**", True),
        ("/**", True),
        ("[!.]*", True),
        ("?*", True),
        ("src/**", False),
        ("*.min.js", False),
        (".*", False),
        ("vendor/", False),
    ],
)
def test_is_catch_all(glob: str, expected: bool) -> None:
    from pragmatic_arch.core.policy import is_catch_all

    assert is_catch_all(glob) is expected


def test_apply_policy_drops_catch_all_ignore_globs_with_a_warning() -> None:
    cfg = Config(ignore_paths=("vendor/**", "**", "[!.]*"))
    out = apply_policy(cfg, Policy(source="/org/policy.json"))
    assert out.ignore_paths == ("vendor/**",)
    assert any("catch-all" in w and "'**'" in w for w in out.warnings)
    assert out.governed
    assert apply_policy(cfg, Policy()).ignore_paths == cfg.ignore_paths
    assert not cfg.governed


def test_in_memory_policies_still_mark_the_config_as_governed() -> None:
    out = apply_policy(Config(), Policy(min_security_block="secrets"))
    assert out.governed
    assert out.policy_source == "(in-memory policy)"
