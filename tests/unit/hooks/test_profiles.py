"""Unit tests for pragmatic_arch.hooks.profiles (profiles, opt-in gate, project config)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.core.config import Config, HookSettings
from pragmatic_arch.hooks import profiles as pr

MakeRepo = Callable[..., Path]


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({}, (True, "standard")),
        ({pr.ENABLED_ENV: "false", pr.PROFILE_ENV: "strict"}, (False, "strict")),
        ({pr.ENABLED_ENV: " 0 "}, (False, "standard")),
        ({pr.ENABLED_ENV: "OFF"}, (False, "standard")),
        ({pr.ENABLED_ENV: "no"}, (False, "standard")),
        ({pr.ENABLED_ENV: "true", pr.PROFILE_ENV: " Minimal "}, (True, "minimal")),
        ({pr.ENABLED_ENV: "", pr.PROFILE_ENV: "paranoid"}, (True, "standard")),
    ],
)
def test_user_settings(environ: dict[str, str], expected: tuple[bool, str]) -> None:
    assert pr.user_settings(environ) == expected


def test_standard_profile_defaults() -> None:
    policy = pr.resolve({}, None)
    assert policy == pr.HookPolicy()
    assert policy.security
    assert policy.advisory
    assert (policy.security_block, policy.boundary, policy.min_precision) == (
        "secrets",
        "warn",
        "M",
    )
    assert not policy.test_pitfalls


def test_minimal_profile_keeps_only_security_hooks() -> None:
    policy = pr.resolve({pr.PROFILE_ENV: "minimal"}, Config())
    assert policy.security
    assert not policy.advisory
    assert not policy.reminders
    assert not policy.prompt_nudges
    assert policy.security_block == "secrets"


def test_strict_profile_tightens_everything() -> None:
    policy = pr.resolve({pr.PROFILE_ENV: "strict"}, Config())
    assert (policy.security_block, policy.boundary, policy.min_precision) == ("high", "block", "L")
    assert policy.test_pitfalls


def test_user_switch_turns_every_hook_off() -> None:
    policy = pr.resolve({pr.ENABLED_ENV: "false"}, Config())
    assert not policy.security
    assert not policy.advisory


def test_project_config_tightens_the_profile() -> None:
    cfg = Config(hooks=HookSettings(security_block="high", boundary="block"))
    policy = pr.resolve({}, cfg)
    assert (policy.security_block, policy.boundary) == ("high", "block")


def test_project_cannot_loosen_below_the_profile_except_explicit_off() -> None:
    cfg = Config(hooks=HookSettings(security_block="secrets", boundary="warn"))
    assert pr.resolve({pr.PROFILE_ENV: "strict"}, cfg).security_block == "high"
    off = Config(hooks=HookSettings(security_block="off", boundary="off"))
    policy = pr.resolve({pr.PROFILE_ENV: "strict"}, off)
    assert (policy.security_block, policy.boundary) == ("off", "off")


def test_project_switches_quiet_reminders_and_nudges() -> None:
    cfg = Config(hooks=HookSettings(reminders=False, prompt_nudges=False))
    policy = pr.resolve({}, cfg)
    assert policy.advisory
    assert not policy.reminders
    assert not policy.prompt_nudges


def test_project_disable_keeps_security_only_under_an_org_policy() -> None:
    cfg = Config(hooks=HookSettings(enabled=False))
    assert not pr.resolve({}, cfg).security
    governed = Config(hooks=HookSettings(enabled=False), policy_source="/org/policy.json")
    policy = pr.resolve({}, governed)
    assert policy.security
    assert not policy.advisory


def test_is_opted_in_markers(tmp_path: Path) -> None:
    assert not pr.is_opted_in(tmp_path)
    (tmp_path / ".pragmatic-arch.json").write_text("{}", encoding="utf-8")
    assert pr.is_opted_in(tmp_path)


@pytest.mark.parametrize(
    "marker", ["architecture-decision-log", "docs/architecture", "docs/adr", "adr"]
)
def test_marker_directories_opt_in(tmp_path: Path, marker: str) -> None:
    (tmp_path / marker).mkdir(parents=True)
    assert pr.is_opted_in(tmp_path)


def test_a_marker_file_with_a_directory_name_does_not_opt_in(tmp_path: Path) -> None:
    (tmp_path / "adr").write_text("not a dir", encoding="utf-8")
    assert not pr.is_opted_in(tmp_path)


def test_find_roots_prefers_the_nearest_opted_in_ancestor(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            ".git/HEAD": "ref\n",
            ".pragmatic-arch.json": "{}",
            "services/billing/docs/architecture/x.md": "",
            "services/billing/src/a.py": "",
            "services/web/src/b.py": "",
        }
    )
    billing = pr.find_roots(root / "services/billing/src")
    assert billing == pr.Roots(opted_in=root / "services/billing", repo=root)
    web = pr.find_roots(root / "services/web/src")
    assert web == pr.Roots(opted_in=root, repo=root)


def test_find_roots_stops_at_the_repository_boundary(make_repo: MakeRepo) -> None:
    root = make_repo({".pragmatic-arch.json": "{}", "inner/.git/HEAD": "", "inner/a.py": ""})
    assert pr.find_roots(root / "inner") == pr.Roots(opted_in=None, repo=root / "inner")


def test_find_roots_without_any_marker(tmp_path: Path) -> None:
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert pr.find_roots(deep, max_depth=2) == pr.Roots(None, None)


def test_find_roots_tolerates_unreadable_paths(tmp_path: Path) -> None:
    assert pr.find_roots(tmp_path / "missing" / "dir", max_depth=1) == pr.Roots(None, None)


@pytest.mark.parametrize(
    ("file_path", "cwd", "expected"),
    [
        ("/repo/src/a.py", "", "/repo/src"),
        ("src/a.py", "/repo", "/repo/src"),
        ("src/a.py", "", None),
        ("", "/repo", None),
    ],
)
def test_start_dir(file_path: str, cwd: str, expected: str | None) -> None:
    found = pr.start_dir(file_path, cwd)
    assert (found.as_posix() if found else None) == expected


def test_session_dir_falls_back_to_the_project_dir_env() -> None:
    assert pr.session_dir("/a", {}) == Path("/a")
    assert pr.session_dir("", {"CLAUDE_PROJECT_DIR": "/b"}) == Path("/b")
    assert pr.session_dir("", {}) is None


def test_project_config_valid_and_invalid(tmp_path: Path) -> None:
    (tmp_path / ".pragmatic-arch.json").write_text(
        json.dumps({"hooks": {"boundary": "block"}}), encoding="utf-8"
    )
    cfg = pr.project_config(tmp_path, {})
    assert cfg is not None
    assert cfg.hooks.boundary == "block"
    (tmp_path / ".pragmatic-arch.json").write_text("{broken", encoding="utf-8")
    assert pr.project_config(tmp_path, {}) is None


def test_fallback_config_applies_a_valid_policy_and_survives_a_broken_one(tmp_path: Path) -> None:
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"min_security_block": "high"}), encoding="utf-8")
    env = {"PRAGMATIC_ARCH_POLICY": str(policy)}
    assert pr.fallback_config(env).hooks.security_block == "high"
    policy.write_text("[]", encoding="utf-8")
    assert pr.fallback_config(env) == Config()


def test_advisory_project_requires_opt_in_valid_config_and_profile(make_repo: MakeRepo) -> None:
    root = make_repo({".pragmatic-arch.json": "{}", "src/a.py": ""})
    project = pr.advisory_project(root / "src", {})
    assert project is not None
    assert project.root == root
    assert project.policy.advisory
    assert pr.advisory_project(root / "src", {pr.PROFILE_ENV: "minimal"}) is None
    assert pr.advisory_project(None, {}) is None
    (root / ".pragmatic-arch.json").write_text("{bad", encoding="utf-8")
    assert pr.advisory_project(root / "src", {}) is None


def test_advisory_project_outside_opted_in_trees(tmp_path: Path) -> None:
    assert pr.advisory_project(tmp_path, {}) is None


def test_security_context_uses_project_config_or_safe_defaults(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            ".git/HEAD": "",
            ".pragmatic-arch.json": json.dumps({"hooks": {"security_block": "high"}}),
            "src/a.py": "",
        }
    )
    ctx = pr.security_context(root / "src", {})
    assert ctx.root == root
    assert ctx.config.hooks.security_block == "high"
    assert ctx.policy.security_block == "high"
    (root / ".pragmatic-arch.json").write_text("{bad", encoding="utf-8")
    broken = pr.security_context(root / "src", {})
    assert broken.config == Config()
    assert broken.policy.security_block == "secrets"


def test_security_context_without_project_uses_repo_or_cwd(make_repo: MakeRepo) -> None:
    repo = make_repo({".git/HEAD": "", "src/a.py": ""})
    assert pr.security_context(repo / "src", {}).root == repo
    plain = make_repo(repo.parent / "plain", {"sub/a.py": ""})
    assert pr.security_context(plain / "sub", {}, cwd=plain).root == plain
    assert pr.security_context(plain / "sub", {}).root is None
    assert pr.security_context(None, {}).root is None


def test_find_roots_without_repository_within_depth(tmp_path: Path) -> None:
    project = tmp_path / "p"
    (project / "docs" / "architecture").mkdir(parents=True)
    assert pr.find_roots(project, max_depth=1) == pr.Roots(opted_in=project, repo=None)


def test_adr_files_lists_numbered_records_in_order(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "architecture-decision-log/0002-use-postgresql.md": "",
            "architecture-decision-log/0001-record-architecture-decisions.md": "",
            "architecture-decision-log/0010-Adopt-Modular-Monolith.adoc": "",
            "architecture-decision-log/README.md": "",
            "architecture-decision-log/0003-bad name.md": "",
            "architecture-decision-log/0004-notes.pdf": "",
        }
    )
    (root / "architecture-decision-log" / "0005-a-directory.md").mkdir()
    files = pr.adr_files(root, Config())
    assert [(a.number, a.title) for a in files] == [
        (1, "record architecture decisions"),
        (2, "use postgresql"),
        (10, "adopt modular monolith"),
    ]
    assert files[0].name == "0001-record-architecture-decisions.md"
    assert files[0].mtime > 0


def test_adr_files_uses_the_configured_or_detected_dir(make_repo: MakeRepo) -> None:
    root = make_repo({"docs/adr/0001-x.md": "", "decisions/0001-y.md": ""})
    assert [a.title for a in pr.adr_files(root, Config())] == ["x"]
    assert [a.title for a in pr.adr_files(root, Config(adr_dir="decisions"))] == ["y"]
    assert pr.adr_files(root, Config(adr_dir="missing")) == ()


def test_is_adr_path(make_repo: MakeRepo) -> None:
    root = make_repo({"architecture-decision-log/0001-x.md": ""})
    cfg = Config()
    assert pr.is_adr_path(root, cfg, "architecture-decision-log/0002-new-choice.md")
    assert not pr.is_adr_path(root, cfg, "architecture-decision-log/README.md")
    assert not pr.is_adr_path(root, cfg, "src/0002-new-choice.md")
    assert not pr.is_adr_path(root, cfg, "architecture-decision-log/sub/0002-x.md")


def test_is_adr_path_with_a_decision_log_outside_the_project(tmp_path: Path) -> None:
    cfg = Config(adr_dir="/elsewhere/shared-log")
    assert not pr.is_adr_path(tmp_path, cfg, "x/0001-a.md")


def test_adr_files_ignore_logs_symlinked_out_of_the_project(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "0001-planted.md").write_text("# x\n", encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()
    (root / "architecture-decision-log").symlink_to(outside)
    assert pr.adr_files(root, Config()) == ()


def test_adr_file_pattern_is_shared_with_the_linter_and_ascii_only() -> None:
    from pragmatic_arch.adr import adl

    assert adl.RECORD_NUMBER == "[0-9]{4,15}"
    assert pr.ADR_FILE.pattern == adl.STRICT_FILENAME_PATTERN
    assert pr.ADR_FILE.match("123456789012345-x.md")
    assert not pr.ADR_FILE.match("1234567890123456-x.md")
    assert not pr.ADR_FILE.match("\u0661\u0662\u0663\u0664-x.md")
    assert not pr.ADR_FILE.match("0001-\u212a.md")
    assert pr.ADR_FILE.match("0001-Use-X.MD")
