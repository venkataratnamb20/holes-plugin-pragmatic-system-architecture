"""Unit tests for the pre-write hook (deny secrets / H findings in NEW text only)."""

from __future__ import annotations

import json
import types
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.core.model import Finding
from pragmatic_arch.hooks import findings as fx
from pragmatic_arch.hooks import io as hio
from pragmatic_arch.hooks import pre_write

MakeRepo = Callable[..., Path]


@pytest.fixture
def scanner(kit: types.SimpleNamespace) -> types.SimpleNamespace:
    """A fake security analyzer: secret on AWS-key lines, SQLi on ``execute(f`` lines."""
    calls: list[tuple[str, str, str]] = []

    def scan_text(path: str, text: str, *, min_precision: str = "H") -> tuple[Finding, ...]:
        calls.append((path, text, min_precision))
        found = []
        for number, line in enumerate(text.splitlines(), 1):
            if kit.AWS_KEY in line:
                found.append(kit.SECRET.at(path, number, evidence=line))
            if "execute(f" in line:
                found.append(kit.SQLI.at(path, number, evidence=line))
            if "logger.info(user.email" in line:
                found.append(kit.LOG.at(path, number, evidence=line))
        return tuple(found)

    module = kit.module(fx.SECURITY, scan_text=scan_text)
    return types.SimpleNamespace(module=module, calls=calls)


def _write(path: str, content: str, cwd: str = "") -> hio.HookInput:
    return hio.HookInput.from_payload(
        {
            "hook_event_name": "PreToolUse",
            "session_id": "s",
            "cwd": cwd,
            "tool_name": "Write",
            "tool_input": {"file_path": path, "content": content},
        }
    )


def _reason(output: hio.HookOutput | None) -> str:
    assert isinstance(output, hio.PermissionDecision)
    assert output.decision == "deny"
    return output.reason


def test_secret_in_written_content_is_denied_with_remedy_and_ignore_syntax(
    make_repo: MakeRepo, make_env, scanner, kit
) -> None:
    root = make_repo({"src/.keep": ""})
    content = f"import os\nKEY = '{kit.AWS_KEY}'\n"
    output = pre_write.handle(
        _write(str(root / "src/settings.py"), content, cwd=str(root)),
        make_env(modules={fx.SECURITY: scanner.module}),
    )
    assert output is not None
    payload = json.loads(hio.serialise(output))
    assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"
    reason = _reason(output)
    assert reason == (
        "pragmatic-arch blocked writing src/settings.py: 1 high-precision security finding "
        "in the new text (Book Step 8).\n"
        "- HIGH SEC-SECRET-AWS L2: AWS access key in source. "
        "Fix: Load it from the environment or a secret manager and rotate the key.\n"
        "False positive? Add `pa-ignore[SEC-SECRET-AWS]: <reason>` on that line or the line "
        "above; the deny level is hooks.security_block in .pragmatic-arch.json."
    )
    assert kit.AWS_KEY not in hio.serialise(output)
    assert scanner.calls == [("src/settings.py", content, "H")]


def test_only_new_text_of_an_edit_is_scanned(make_repo: MakeRepo, make_env, scanner, kit) -> None:
    root = make_repo({"a.py": ""})
    inp = hio.HookInput.from_payload(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "Edit",
            "tool_input": {
                "file_path": str(root / "a.py"),
                "old_string": f"KEY = '{kit.AWS_KEY}'",
                "new_string": "KEY = os.environ['KEY']",
            },
        }
    )
    assert pre_write.handle(inp, make_env(modules={fx.SECURITY: scanner.module})) is None
    assert [c[1] for c in scanner.calls] == ["KEY = os.environ['KEY']"]


def test_multi_edit_findings_name_the_edit(make_repo: MakeRepo, make_env, scanner, kit) -> None:
    root = make_repo({"a.py": ""})
    inp = hio.HookInput.from_payload(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "MultiEdit",
            "tool_input": {
                "file_path": str(root / "a.py"),
                "edits": [
                    {"old_string": "a", "new_string": "fine = 1"},
                    {"old_string": "b", "new_string": f"x = 1\nKEY = '{kit.AWS_KEY}'"},
                    "garbage",
                    {"old_string": "c"},
                ],
            },
        }
    )
    reason = _reason(pre_write.handle(inp, make_env(modules={fx.SECURITY: scanner.module})))
    assert "- HIGH SEC-SECRET-AWS edit 2 L2: AWS access key in source." in reason


@pytest.mark.parametrize(
    "payload",
    [
        {"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {}},
        {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "/a"}},
        {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"content": "x"}},
        {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": "/a"}},
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "Edit",
            "tool_input": {"file_path": "/a", "new_string": ""},
        },
    ],
)
def test_irrelevant_or_empty_payloads_are_ignored(payload: dict, make_env, scanner) -> None:
    inp = hio.HookInput.from_payload(payload)
    assert pre_write.handle(inp, make_env(modules={fx.SECURITY: scanner.module})) is None
    assert scanner.calls == []


def test_oversized_new_text_is_skipped(make_repo: MakeRepo, make_env, scanner, kit) -> None:
    root = make_repo({"a.py": ""})
    big = kit.AWS_KEY + "\n" + "x" * pre_write.MAX_SCAN_CHARS
    output = pre_write.handle(
        _write(str(root / "a.py"), big), make_env(modules={fx.SECURITY: scanner.module})
    )
    assert output is None
    assert scanner.calls == []


def test_secrets_mode_lets_other_high_findings_through(
    make_repo: MakeRepo, make_env, scanner
) -> None:
    root = make_repo({"a.py": ""})
    content = "cur.execute(f'select {x}')\n"
    env = make_env(modules={fx.SECURITY: scanner.module})
    assert pre_write.handle(_write(str(root / "a.py"), content), env) is None


def test_high_mode_denies_high_findings_but_not_medium(
    make_repo: MakeRepo, make_env, scanner
) -> None:
    root = make_repo({".pragmatic-arch.json": json.dumps({"hooks": {"security_block": "high"}})})
    env = make_env(modules={fx.SECURITY: scanner.module})
    sqli = "cur.execute(f'select {x}')\n"
    assert "SEC-SQLI-PY" in _reason(pre_write.handle(_write(str(root / "a.py"), sqli), env))
    log = "logger.info(user.email)\n"
    assert pre_write.handle(_write(str(root / "b.py"), log), env) is None


def test_strict_profile_implies_high_mode(make_repo: MakeRepo, make_env, scanner) -> None:
    root = make_repo({"a.py": ""})
    env = make_env(
        modules={fx.SECURITY: scanner.module},
        environ={"CLAUDE_PLUGIN_OPTION_HOOK_PROFILE": "strict"},
    )
    sqli = "cur.execute(f'select {x}')\n"
    assert pre_write.handle(_write(str(root / "a.py"), sqli), env) is not None


@pytest.mark.parametrize(
    ("config", "environ"),
    [
        ({"hooks": {"security_block": "off"}}, {}),
        ({}, {"CLAUDE_PLUGIN_OPTION_HOOKS_ENABLED": "false"}),
        ({"hooks": {"enabled": False}}, {}),
        ({"ignore_paths": ["src/**"]}, {}),
    ],
)
def test_switches_and_ignored_paths_disable_the_deny(
    make_repo: MakeRepo, make_env, scanner, kit, *, config: dict, environ: dict
) -> None:
    root = make_repo({".pragmatic-arch.json": json.dumps(config)})
    env = make_env(modules={fx.SECURITY: scanner.module}, environ=environ)
    output = pre_write.handle(_write(str(root / "src/a.py"), f"K='{kit.AWS_KEY}'"), env)
    assert output is None


def test_org_policy_keeps_the_deny_when_the_project_turns_it_off(
    make_repo: MakeRepo, make_env, scanner, kit, tmp_path: Path
) -> None:
    root = make_repo({".pragmatic-arch.json": json.dumps({"hooks": {"security_block": "off"}})})
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"min_security_block": "secrets"}), encoding="utf-8")
    env = make_env(
        modules={fx.SECURITY: scanner.module}, environ={"PRAGMATIC_ARCH_POLICY": str(policy)}
    )
    assert pre_write.handle(_write(str(root / "a.py"), f"K='{kit.AWS_KEY}'"), env) is not None


def test_invalid_project_config_still_denies_secrets(
    make_repo: MakeRepo, make_env, scanner, kit
) -> None:
    root = make_repo({".pragmatic-arch.json": "{not json"})
    env = make_env(modules={fx.SECURITY: scanner.module})
    assert pre_write.handle(_write(str(root / "a.py"), f"K='{kit.AWS_KEY}'"), env) is not None


@pytest.mark.parametrize(
    ("rel", "line"),
    [
        (".env.example", "AWS_KEY={key}"),
        ("tests/fixtures/creds.py", "KEY = '{key}'"),
        ("src/a.py", "KEY = '{key}'  # example only"),
        ("src/a.py", "KEY = '{key}'  # pa-ignore[SEC-SECRET-AWS]: test double"),
    ],
)
def test_allowlist_placeholders_and_inline_ignores(
    make_repo: MakeRepo, make_env, scanner, kit, *, rel: str, line: str
) -> None:
    root = make_repo({"x": ""})
    env = make_env(modules={fx.SECURITY: scanner.module})
    content = line.format(key=kit.AWS_KEY) + "\n"
    assert pre_write.handle(_write(str(root / rel), content, cwd=str(root)), env) is None


def test_relative_file_path_uses_the_session_cwd(
    make_repo: MakeRepo, make_env, scanner, kit
) -> None:
    root = make_repo({"a.py": ""})
    env = make_env(modules={fx.SECURITY: scanner.module})
    output = pre_write.handle(_write("src/a.py", f"K='{kit.AWS_KEY}'", cwd=str(root)), env)
    assert "writing src/a.py" in _reason(output)


def test_missing_security_analyzer_means_no_decision(make_repo: MakeRepo, make_env, kit) -> None:
    root = make_repo({"a.py": ""})
    assert pre_write.handle(_write(str(root / "a.py"), f"K='{kit.AWS_KEY}'"), make_env()) is None


def test_many_findings_are_summarised_and_secrets_in_messages_are_redacted(
    make_repo: MakeRepo, make_env, kit
) -> None:
    leaky = kit.SECRET.at("a.py", 1, message=f"Found {kit.AWS_KEY} in code.")

    def scan_text(path: str, text: str, *, min_precision: str = "H") -> tuple[Finding, ...]:
        return tuple(kit.SECRET.at(path, n, key=str(n)) if n > 1 else leaky for n in range(1, 9))

    root = make_repo({"a.py": ""})
    env = make_env(modules={fx.SECURITY: kit.module(fx.SECURITY, scan_text=scan_text)})
    reason = _reason(pre_write.handle(_write(str(root / "a.py"), "x\n" * 9), env))
    assert kit.AWS_KEY not in reason
    assert "8 high-precision security findings" in reason
    assert "(+3 more)" in reason
    assert reason.count("\n- ") == pre_write.MAX_LISTED


@pytest.mark.skipif(not hasattr(__import__("os"), "mkfifo"), reason="needs FIFOs and /dev/zero")
@pytest.mark.parametrize("kind", ["fifo", "dev-zero", "huge"])
def test_hostile_config_file_never_disables_the_policy_deny(
    make_repo: MakeRepo, make_env, scanner, kit, tmp_path: Path, *, kind: str
) -> None:
    import os
    import time

    root = make_repo({"src/a.py": "", "docs/architecture/drivers.md": "# Drivers\n"})
    config = root / ".pragmatic-arch.json"
    if kind == "fifo":
        os.mkfifo(config)
    elif kind == "dev-zero":
        config.symlink_to("/dev/zero")
    else:
        config.write_text('{"hooks": {"security_block": "off"}}' + " " * 300_000, encoding="utf-8")
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"min_security_block": "secrets"}), encoding="utf-8")
    env = make_env(
        modules={fx.SECURITY: scanner.module}, environ={"PRAGMATIC_ARCH_POLICY": str(policy)}
    )
    started = time.monotonic()
    output = pre_write.handle(_write(str(root / "src/a.py"), f"K='{kit.AWS_KEY}'"), env)
    assert time.monotonic() - started < 1
    assert "blocked writing src/a.py" in _reason(output)


@pytest.mark.parametrize(
    ("config", "line"),
    [
        ({}, "K = '{key}'  # pa-ignore[SEC-SECRET-AWS]: test double"),
        ({}, "K = '{key}'  # pa-ignore[*]"),
        ({"ignore_paths": ["src/**"]}, "K = '{key}'"),
        ({"disabled_rules": ["SEC-SECRET-*"]}, "K = '{key}'"),
    ],
)
def test_under_a_policy_the_repository_cannot_suppress_secret_denies(
    make_repo: MakeRepo, make_env, scanner, kit, tmp_path: Path, *, config: dict, line: str
) -> None:
    root = make_repo({".pragmatic-arch.json": json.dumps(config)})
    policy = tmp_path / "policy.json"
    policy.write_text("{}", encoding="utf-8")
    env = make_env(
        modules={fx.SECURITY: scanner.module}, environ={"PRAGMATIC_ARCH_POLICY": str(policy)}
    )
    content = line.format(key=kit.AWS_KEY) + "\n"
    reason = _reason(pre_write.handle(_write(str(root / "src/a.py"), content), env))
    assert "pa-ignore" not in reason
    assert "organisation policy" in reason


def test_under_a_policy_locked_high_rules_cannot_be_suppressed_either(
    make_repo: MakeRepo, make_env, scanner, tmp_path: Path
) -> None:
    root = make_repo({".pragmatic-arch.json": json.dumps({"hooks": {"security_block": "high"}})})
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"locked_rules": ["SEC-SQLI-*"]}), encoding="utf-8")
    env = make_env(
        modules={fx.SECURITY: scanner.module}, environ={"PRAGMATIC_ARCH_POLICY": str(policy)}
    )
    marked = "cur.execute(f'{q}')  # pa-ignore[SEC-SQLI-PY]\n"
    assert pre_write.handle(_write(str(root / "src/a.py"), marked), env) is not None
    unlocked = make_env(modules={fx.SECURITY: scanner.module})
    assert pre_write.handle(_write(str(root / "src/a.py"), marked), unlocked) is None


def test_new_text_over_200_kb_is_never_regex_scanned(
    make_repo: MakeRepo, make_env, scanner
) -> None:
    assert pre_write.MAX_SCAN_CHARS == 200 * 1024
