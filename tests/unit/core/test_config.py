"""Unit tests for pragmatic_arch.core.config."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.analyzers import ANALYZER_MODULES, load_analyzers_with_errors
from pragmatic_arch.core.config import (
    ADR_DIR_CANDIDATES,
    CONFIG_FILENAME,
    DEFAULT_ADR_DIR,
    DEFAULT_THRESHOLDS,
    Config,
    ConfigError,
    HookSettings,
    ModuleSpec,
    config_to_dict,
    default_config,
    load_config,
    parse_config,
    resolve_adr_dir,
)
from pragmatic_arch.core.fs import MAX_CONFIG_BYTES

MakeRepo = Callable[..., Path]

FULL = {
    "docs_dir": "docs/arch/",
    "adr_dir": "docs/adr",
    "modules": [
        {
            "name": "billing",
            "paths": ["src/modules/billing/**"],
            "public": ["api.py", "contracts/**"],
            "allowed_deps": ["catalog"],
        },
        {"name": "catalog", "paths": ["./src/modules/catalog/**"], "complexity": "crud"},
    ],
    "ignore_paths": ["legacy/**"],
    "disabled_rules": ["SEC-LOG-002"],
    "thresholds": {"branch_max_age_days": 5, "god_module_share": 0.5},
    "hooks": {
        "enabled": False,
        "security_block": "high",
        "boundary": "block",
        "reminders": False,
        "prompt_nudges": False,
    },
}


def test_defaults() -> None:
    cfg = default_config()
    assert cfg == parse_config({})
    assert cfg == Config()
    assert cfg.docs_dir == "docs/architecture"
    assert cfg.adr_dir is None
    assert cfg.modules == ()
    assert cfg.disabled_rules == frozenset()
    assert cfg.hooks == HookSettings()
    assert cfg.thresholds["branch_max_age_days"] == 2
    assert cfg.thresholds.get("unknown", 7) == 7
    assert dict(cfg.thresholds) == dict(DEFAULT_THRESHOLDS)
    assert cfg.warnings == ()
    assert cfg.locked_rules == frozenset()
    assert cfg.policy_source is None


def test_default_thresholds_cover_spec_keys() -> None:
    expected = {
        "branch_max_age_days",
        "hotspot_top_n",
        "stale_flag_days",
        "god_module_share",
        "sync_chain_depth",
        "deployables_per_dev",
        "silo_share",
        "max_conditionals",
    }
    assert expected <= set(DEFAULT_THRESHOLDS)


def test_default_thresholds_list_the_analyzer_tuning_keys() -> None:
    assert {
        "branch_high_age_days": 14,
        "hotspot_min_commits": 5,
        "hotspot_min_fixes": 3,
        "cochange_min_commits": 5,
        "cfr_window_days": 7,
        "anemic_min_mutators": 2,
    }.items() <= dict(DEFAULT_THRESHOLDS).items()


def test_default_thresholds_agree_with_the_analyzers() -> None:
    specs, _errors = load_analyzers_with_errors(ANALYZER_MODULES, strict=False)
    assert {"history", "domain_model"} <= {s.name for s in specs}
    disagreements = {
        (spec.name, key): (value, DEFAULT_THRESHOLDS[key])
        for spec in specs
        for key, value in spec.thresholds.items()
        if key in DEFAULT_THRESHOLDS and DEFAULT_THRESHOLDS[key] != value
    }
    assert disagreements == {}


def test_parse_full_config() -> None:
    cfg = parse_config(FULL)
    assert cfg.docs_dir == "docs/arch"
    assert cfg.adr_dir == "docs/adr"
    billing, catalog = cfg.modules
    assert billing == ModuleSpec(
        "billing", ("src/modules/billing/**",), ("api.py", "contracts/**"), frozenset({"catalog"})
    )
    assert catalog.paths == ("src/modules/catalog/**",)
    assert catalog.allowed_deps is None
    assert catalog.complexity == "crud"
    assert billing.complexity is None
    assert cfg.ignore_paths == ("legacy/**",)
    assert cfg.disabled_rules == frozenset({"SEC-LOG-002"})
    assert cfg.thresholds["branch_max_age_days"] == 5
    assert cfg.thresholds["hotspot_top_n"] == 10
    assert cfg.hooks == HookSettings(False, "high", "block", False, False)
    assert cfg.module("billing") is billing
    assert cfg.module("nope") is None


def test_thresholds_are_read_only() -> None:
    cfg = parse_config({})
    with pytest.raises(TypeError):
        cfg.thresholds["x"] = 1  # type: ignore[index]


def test_unknown_keys_become_warnings() -> None:
    cfg = parse_config({"$schema": "x", "modulez": [], "hooks": {"enabeld": True}})
    assert cfg.warnings == ("unknown key 'modulez' ignored", "unknown key 'hooks.enabeld' ignored")


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ([], "top level: expected a JSON object"),
        ({"docs_dir": ""}, "docs_dir: expected a non-empty string"),
        ({"docs_dir": 3}, "docs_dir"),
        ({"adr_dir": 1}, "adr_dir: expected a non-empty string or null"),
        ({"modules": {}}, "modules: expected a list"),
        ({"modules": ["x"]}, "modules[0]: expected an object"),
        ({"modules": [{"paths": ["a/**"]}]}, "modules[0].name"),
        ({"modules": [{"name": "a", "paths": []}]}, "modules[0].paths: expected a non-empty list"),
        ({"modules": [{"name": "a", "paths": [""]}]}, "modules[0].paths[0]"),
        ({"modules": [{"name": "a", "paths": ["x"], "public": "api.py"}]}, "modules[0].public"),
        (
            {"modules": [{"name": "a", "paths": ["x"], "allowed_deps": [1]}]},
            "modules[0].allowed_deps[0]",
        ),
        ({"modules": [{"name": "a", "paths": ["x"], "colour": 1}]}, "modules[0].colour"),
        (
            {"modules": [{"name": "a", "paths": ["x"]}, {"name": "a", "paths": ["y"]}]},
            "modules[1].name: duplicate module 'a'",
        ),
        ({"ignore_paths": "legacy"}, "ignore_paths: expected a list"),
        ({"disabled_rules": [None]}, "disabled_rules[0]"),
        ({"thresholds": []}, "thresholds: expected an object"),
        ({"thresholds": {"x": True}}, "thresholds.x: expected a non-negative number"),
        ({"thresholds": {"x": -1}}, "thresholds.x"),
        ({"thresholds": {"x": float("nan")}}, "thresholds.x"),
        ({"thresholds": {"x": "1"}}, "thresholds.x"),
        ({"hooks": 1}, "hooks: expected an object"),
        (
            {"modules": [{"name": "a", "paths": ["x"], "complexity": "huge"}]},
            "modules[0].complexity: expected one of crud, complicated, complex",
        ),
        ({"ignore_paths": ["a" * 300]}, "ignore_paths[0]: glob too long or too complex"),
        ({"ignore_paths": ["*a*b*c*d*e*f*g*h*i*j*k*l*m"]}, "ignore_paths[0]: glob too long"),
        (
            {"modules": [{"name": "a", "paths": ["x"], "public": ["?" * 13]}]},
            "modules[0].public[0]",
        ),
        ({"hooks": {"enabled": "yes"}}, "hooks.enabled: expected true or false"),
        ({"hooks": {"security_block": "all"}}, "hooks.security_block: expected one of"),
        ({"hooks": {"boundary": "error"}}, "hooks.boundary: expected one of"),
    ],
)
def test_parse_rejects_invalid_values(data: object, fragment: str) -> None:
    with pytest.raises(ConfigError) as info:
        parse_config(data)
    assert fragment in str(info.value)
    assert info.value.reason in str(info.value)


def test_load_config_missing_file_gives_defaults(tmp_path: Path) -> None:
    assert load_config(tmp_path) == default_config()


def test_load_config_reads_file(make_repo: MakeRepo) -> None:
    root = make_repo({CONFIG_FILENAME: json.dumps(FULL)})
    assert load_config(root) == parse_config(FULL)


def test_load_config_accepts_utf8_bom(make_repo: MakeRepo) -> None:
    root = make_repo({CONFIG_FILENAME: "﻿" + json.dumps({"docs_dir": "d"})})
    assert load_config(root).docs_dir == "d"


def test_load_config_reports_invalid_json_with_location(make_repo: MakeRepo) -> None:
    root = make_repo({CONFIG_FILENAME: '{\n  "docs_dir": ,\n}'})
    with pytest.raises(ConfigError) as info:
        load_config(root)
    message = str(info.value)
    assert CONFIG_FILENAME in message
    assert "line 2" in message
    assert info.value.path is not None


def test_load_config_prefixes_validation_errors_with_path(make_repo: MakeRepo) -> None:
    root = make_repo({CONFIG_FILENAME: json.dumps({"hooks": {"boundary": "x"}})})
    with pytest.raises(ConfigError, match=r"\.pragmatic-arch\.json: hooks\.boundary"):
        load_config(root)


def test_load_config_unreadable_file(tmp_path: Path) -> None:
    (tmp_path / CONFIG_FILENAME).mkdir()
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path)


def test_config_to_dict_round_trips() -> None:
    cfg = parse_config(FULL)
    data = config_to_dict(cfg)
    assert json.loads(json.dumps(data)) == data
    assert parse_config(data) == cfg


def test_resolve_adr_dir(make_repo: MakeRepo, tmp_path: Path) -> None:
    assert ADR_DIR_CANDIDATES[0] == DEFAULT_ADR_DIR == "architecture-decision-log"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert resolve_adr_dir(empty, default_config()) == empty / "architecture-decision-log"
    root = make_repo({"docs/decisions/0001-x.md": "# 1. X\n"})
    assert resolve_adr_dir(root, default_config()) == root / "docs/decisions"
    configured = parse_config({"adr_dir": "records"})
    assert resolve_adr_dir(root, configured) == root / "records"


# ------------------------------------------------- hostile config files (FIX-A item 1)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_load_config_rejects_fifo_and_device_configs_without_blocking(tmp_path: Path) -> None:
    fifo_root = tmp_path / "fifo"
    fifo_root.mkdir()
    os.mkfifo(fifo_root / CONFIG_FILENAME)
    zero_root = tmp_path / "zero"
    zero_root.mkdir()
    (zero_root / CONFIG_FILENAME).symlink_to("/dev/zero")
    started = time.monotonic()
    for root in (fifo_root, zero_root):
        with pytest.raises(ConfigError, match="cannot read file"):
            load_config(root, {})
    assert time.monotonic() - started < 1


def test_load_config_rejects_oversized_configs(tmp_path: Path) -> None:
    padding = " " * (MAX_CONFIG_BYTES + 1)
    (tmp_path / CONFIG_FILENAME).write_text("{}" + padding, encoding="utf-8")
    with pytest.raises(ConfigError, match="larger than"):
        load_config(tmp_path, {})


def test_load_config_rejects_symlinks_escaping_the_repository(tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere.json"
    outside.write_text('{"docs_dir": "d"}', encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()
    (root / CONFIG_FILENAME).symlink_to(outside)
    with pytest.raises(ConfigError, match="outside"):
        load_config(root, {})
    (root / "shared.json").write_text('{"docs_dir": "d"}', encoding="utf-8")
    (root / CONFIG_FILENAME).unlink()
    (root / CONFIG_FILENAME).symlink_to(root / "shared.json")
    assert load_config(root, {}).docs_dir == "d"


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        (b'{"docs_dir": "\xff"}', "not UTF-8"),
        (b"[" * 100_000, "nested too deeply"),
        (b'{"thresholds": {"x": 1' + b"0" * 5000 + b"}}", "invalid JSON"),
        (b'{"thresholds": {"hotspot_top_n": 1' + b"0" * 400 + b"}}", "hotspot_top_n"),
    ],
)
def test_load_config_turns_every_decoding_failure_into_config_error(
    tmp_path: Path, content: bytes, fragment: str
) -> None:
    (tmp_path / CONFIG_FILENAME).write_bytes(content)
    with pytest.raises(ConfigError, match=fragment):
        load_config(tmp_path, {})


def test_hostile_config_still_gets_policy_floors_in_hooks(tmp_path: Path) -> None:
    from pragmatic_arch.hooks.profiles import security_context

    policy = tmp_path / "org.json"
    policy.write_text(json.dumps({"min_security_block": "high"}), encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()
    (root / CONFIG_FILENAME).write_bytes(b"[" * 100_000)
    ctx = security_context(root, {"PRAGMATIC_ARCH_POLICY": str(policy)})
    assert ctx.policy.security_block == "high"
    assert ctx.config.policy_source == str(policy)


# --------------------------------------------- repository-relative dirs (FIX-A item 4)


@pytest.mark.parametrize("key", ["docs_dir", "adr_dir"])
@pytest.mark.parametrize(
    "value", ["../outside", "/etc", "a/../../b", "..", "C:/Users/x", "\\\\server\\share", "~/x"]
)
def test_dirs_must_stay_inside_the_repository(key: str, value: str) -> None:
    with pytest.raises(ConfigError, match=f"{key}: must be a relative path inside"):
        parse_config({key: value})


def test_relative_dirs_are_still_accepted() -> None:
    cfg = parse_config({"docs_dir": "./docs/arch/", "adr_dir": "docs/a..b"})
    assert (cfg.docs_dir, cfg.adr_dir) == ("docs/arch", "docs/a..b")
