"""Unit tests for the doctor's plugin checks against fixture plugin trees in tmp_path."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from pragmatic_arch import doctor
from pragmatic_arch.doctor import FAIL, PASS, WARN, Check, DoctorReport, Probes

MakePlugin = Callable[..., Path]
P = "plugins/pragmatic-arch"


def _checks(root: Path, probes: Probes, project: Path | None = None) -> dict[str, Check]:
    report = doctor.run(
        root, project or root, {"CLAUDE_PLUGIN_DATA": str(root / "_data")}, probes=probes
    )
    return {c.id: c for c in report.checks}


def _plugin_check(root: Path, probes: Probes, check_id: str) -> Check:
    return _checks(root, probes)[check_id]


def test_given_valid_plugin_when_checked_then_all_plugin_checks_pass(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    root = make_plugin()
    checks = _checks(root, probes)
    plugin = {k: v for k, v in checks.items() if k.startswith("plugin.")}
    assert {k: v.status for k, v in plugin.items()} == dict.fromkeys(plugin, PASS)
    assert checks["plugin.manifest"].message == "pragmatic-arch 0.1.0"
    assert checks["plugin.version"].message.startswith("0.1.0 in plugin.json, __version__")
    assert checks["plugin.cli-references"].message == "4 pa invocation(s) match the CLI"
    assert checks["plugin.skills"].message == "2 skills valid"
    assert any(d.startswith("skills/alpha/SKILL.md") for d in checks["plugin.descriptions"].details)


@pytest.mark.parametrize(
    ("manifest", "status", "message"),
    [
        (None, FAIL, "plugin.json missing"),
        ("{not json", FAIL, "plugin.json invalid JSON"),
        ("[]", FAIL, "plugin.json is not a JSON object"),
        ('{"name": "Bad Name"}', FAIL, "invalid plugin name 'Bad Name'"),
        ('{"name": "claude-x"}', FAIL, "reserved plugin name 'claude-x'"),
        ('{"name": "pragmatic-arch", "commands": "commands/"}', FAIL, "component path"),
        ('{"name": "pragmatic-arch", "author": "me"}', WARN, "plugin.json lacks version"),
    ],
)
def test_given_bad_manifest_when_checked_then_reported(
    make_plugin: MakePlugin, probes: Probes, manifest: str | None, status: str, message: str
) -> None:
    root = make_plugin({f"{P}/.claude-plugin/plugin.json": manifest})
    check = _plugin_check(root, probes, "plugin.manifest")
    assert check.status == status
    assert check.message.startswith(message)


def test_given_unreadable_manifest_when_checked_then_fail(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    root = make_plugin({f"{P}/.claude-plugin/plugin.json": None})
    (root / ".claude-plugin" / "plugin.json").mkdir(parents=True)
    assert _plugin_check(root, probes, "plugin.manifest").message == "plugin.json unreadable"


def _market(**entry: object) -> str:
    base = {"name": "pragmatic-arch", "source": f"./{P}", **entry}
    return json.dumps({"name": "m", "owner": {"name": "o"}, "plugins": ["junk", base]})


@pytest.mark.parametrize(
    ("market", "status", "message"),
    [
        ("{oops", FAIL, "marketplace.json invalid JSON"),
        ("[]", FAIL, "marketplace.json is not an object"),
        ('{"name": "m", "plugins": []}', FAIL, "marketplace.json lacks name"),
        (
            json.dumps({"name": "m", "owner": {"name": "o"}, "plugins": []}),
            FAIL,
            "no marketplace entry named 'pragmatic-arch'",
        ),
        (_market(version="0.1.0"), FAIL, "marketplace entry carries a version"),
        (_market(source="./elsewhere"), WARN, "entry source './elsewhere'"),
        (_market(source={"source": "github"}), PASS, "listed as pragmatic-arch"),
    ],
)
def test_given_marketplace_variants_when_checked_then_reported(
    make_plugin: MakePlugin, probes: Probes, market: str, status: str, message: str
) -> None:
    root = make_plugin({".claude-plugin/marketplace.json": market})
    check = _plugin_check(root, probes, "plugin.marketplace")
    assert (check.status, check.message[: len(message)]) == (status, message)


def test_given_installed_copy_when_checked_then_marketplace_and_versions_tolerant(
    tmp_path: Path, probes: Probes
) -> None:
    root = tmp_path / "cache" / "pragmatic-arch"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text('{"name": "p", "version": "1.0.0"}')
    (root / "scripts" / "pragmatic_arch").mkdir(parents=True)
    (root / "scripts" / "pragmatic_arch" / "__init__.py").write_text('__version__ = "1.0.0"\n')
    checks = _checks(root, probes)
    assert checks["plugin.marketplace"].status == PASS
    assert "installed copy" in checks["plugin.marketplace"].message
    assert checks["plugin.version"].details == ("plugin.json: 1.0.0", "__version__: 1.0.0")
    assert checks["plugin.skills"].status == WARN
    assert checks["plugin.commands"].status == WARN
    assert checks["plugin.agents"].status == WARN
    assert checks["plugin.hooks"].message.startswith("no hooks/hooks.json")
    assert checks["plugin.manifest"].status == WARN


def test_given_version_drift_when_checked_then_fail(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    root = make_plugin({"CHANGELOG.md": "## v0.2.0\n", "pyproject.toml": "[tool]\n"})
    check = _plugin_check(root, probes, "plugin.version")
    assert check.status == FAIL
    assert "CHANGELOG.md: 0.2.0" in check.details
    assert not any(d.startswith("pyproject") for d in check.details)


def test_given_no_version_anywhere_when_checked_then_warn(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    root = make_plugin(
        {
            f"{P}/.claude-plugin/plugin.json": '{"name": "pragmatic-arch"}',
            f"{P}/scripts/pragmatic_arch/core/version.py": "x = 1\n",
            "CHANGELOG.md": "nothing\n",
            "pyproject.toml": "[project]\nname = 'x'\n",
        }
    )
    assert _plugin_check(root, probes, "plugin.version").status == WARN


def test_given_broken_skills_when_checked_then_each_problem_listed(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    long_body = "\n".join(["x"] * 160)
    root = make_plugin(
        {
            f"{P}/skills/beta/SKILL.md": "---\nname: gamma\ndescription: Use when x.\n---\n",
            f"{P}/skills/delta/SKILL.md": "no frontmatter\n",
            f"{P}/skills/eps/SKILL.md": "---\nname: eps\n---\n",
            f"{P}/skills/zeta/SKILL.md": f"---\nname: zeta\ndescription: {'y' * 1100}\n---\n",
            f"{P}/skills/eta/SKILL.md": "---\nname: eta\ndescription: Helps.\n"
            f"user-invocable: false\n---\n{long_body}\n",
        }
    )
    (root / "skills" / "empty").mkdir()
    check = _plugin_check(root, probes, "plugin.skills")
    assert check.status == FAIL
    text = "\n".join(check.details)
    assert "FAIL: skills/beta/SKILL.md: name 'gamma' != directory 'beta'" in text
    assert "WARN: skills/beta/SKILL.md: knowledge skill without 'user-invocable: false'" in text
    assert "FAIL: skills/delta/SKILL.md: no frontmatter" in text
    assert "FAIL: skills/empty: SKILL.md missing" in text
    assert "FAIL: skills/eps/SKILL.md: description missing" in text
    assert "FAIL: skills/zeta/SKILL.md: description over 1024 chars" in text
    assert "WARN: skills/eta/SKILL.md: description should start with 'Use when'" in text
    assert "WARN: skills/eta/SKILL.md: 165 lines (budget 150)" in text


def test_given_broken_commands_when_checked_then_listed(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    root = make_plugin(
        {
            f"{P}/commands/loose.md": "---\ndescription: d\nallowed-tools: Read, Bash\n---\n",
            f"{P}/commands/bare.md": "---\nargument-hint: x\ndisable-model-invocation: true\n---\n",
            f"{P}/commands/broken.md": "---\ndescription: [x\n---\n",
        }
    )
    (root / "commands" / "dir.md").mkdir()
    check = _plugin_check(root, probes, "plugin.commands")
    text = "\n".join(check.details)
    assert check.status == FAIL
    assert "WARN: commands/loose.md: user verb without 'disable-model-invocation: true'" in text
    assert "WARN: commands/loose.md: allowed-tools pre-approves bare Bash" in text
    assert "FAIL: commands/bare.md: description missing" in text
    assert "FAIL: commands/broken.md: description: unterminated flow list" in text
    assert "FAIL: commands/dir.md: unreadable" in text


def test_given_broken_agents_when_checked_then_listed(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    root = make_plugin(
        {
            f"{P}/agents/release-reviewer.md": "---\nname: release-reviewer\n"
            f"description: {'z' * 300}\n---\n",
            f"{P}/agents/security-auditor.md": "---\nname: sec\ndescription: d\n"
            "tools: [Read, Write, Bash(git *)]\npermissionMode: plan\ncolor: magenta\n---\n",
            f"{P}/agents/helper.md": "---\ndescription: d\ntools: Read, Edit\n---\n",
            f"{P}/agents/bad.md": "x\n",
            f"{P}/agents/quiet-scout.md": "---\nname: quiet-scout\n---\n",
        }
    )
    check = _plugin_check(root, probes, "plugin.agents")
    text = "\n".join(check.details)
    assert "WARN: agents/release-reviewer.md: description over 250 chars" in text
    assert "FAIL: agents/release-reviewer.md: no 'tools' list" in text
    assert "WARN: agents/security-auditor.md: name 'sec' != file name" in text
    assert "FAIL: agents/security-auditor.md: reviewer has write tools Write" in text
    assert "WARN: agents/security-auditor.md: 'permissionMode' is ignored" in text
    assert "WARN: agents/security-auditor.md: unknown color 'magenta'" in text
    assert "FAIL: agents/helper.md: name missing" in text
    assert "WARN: agents/helper.md: reviewer has write tools Edit" in text
    assert "FAIL: agents/bad.md: no frontmatter" in text
    assert "FAIL: agents/quiet-scout.md: description missing" in text


def test_given_wrong_invocations_when_checked_then_cli_references_fail(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    doc = (
        "sh ${CLAUDE_PLUGIN_ROOT}/scripts/pa journey\n"
        'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/pa.py" stage\n'
        'sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" nope --x\n'
    )
    root = make_plugin({f"{P}/skills/alpha/references/x.md": doc, f"{P}/.hidden/y.md": doc})
    check = _plugin_check(root, probes, "plugin.cli-references")
    assert check.status == FAIL
    assert check.details == (
        'WARN: skills/alpha/references/x.md:1: quote "${CLAUDE_PLUGIN_ROOT}/scripts/pa"',
        "WARN: skills/alpha/references/x.md:2: legacy pa.py launcher; use sh .../scripts/pa",
        "FAIL: skills/alpha/references/x.md:3: pa nope --x → unknown sub-command 'nope' for "
        "'pa' (choose from capacity, economics, drivers, context-map, board, decide, review, "
        "stage, doctor, journey, adr, scan, hook, sla)",
    )


def test_given_failed_modules_when_checked_then_cli_commands_fail(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    def partial(warn: Callable[[str], None]) -> object:
        warn("warning: could not load pragmatic_arch.calc.cli (ImportError: x)")
        parser = doctor.argparse.ArgumentParser()
        parser.add_subparsers().add_parser("journey")
        return parser

    checks = _checks(make_plugin(), replace(probes, build_parser=partial))  # type: ignore[arg-type]
    cli = checks["plugin.cli-commands"]
    assert cli.status == FAIL
    assert cli.details[0].startswith("FAIL: load: warning: could not load")
    assert "FAIL: missing sub-command: sla" in cli.details
    assert checks["plugin.hooks"].status == FAIL  # no `hook` command → no valid handlers


def test_given_parser_without_commands_when_checked_then_all_missing(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    bare = replace(probes, build_parser=lambda _warn: doctor.argparse.ArgumentParser())
    checks = _checks(make_plugin(), bare)
    assert len(checks["plugin.cli-commands"].details) == len(doctor.EXPECTED_COMMANDS)


@pytest.mark.parametrize(
    ("hooks", "expected"),
    [
        ("{bad", "FAIL hooks.json invalid JSON"),
        ("[]", "FAIL hooks.json is not an object"),
        ('{"SessionStart": []}', 'FAIL: missing the top-level "hooks" object'),
        ('{"hooks": {"OnSave": []}}', "FAIL: OnSave: unknown hook event"),
        ('{"hooks": {"Stop": {}}}', 'FAIL: Stop[0]: matcher group needs a "hooks" list'),
        ('{"hooks": {"Stop": [{"hooks": ["x"]}]}}', "FAIL: Stop[0].hooks[0]: handler is not"),
    ],
)
def test_given_malformed_hooks_when_checked_then_reported(
    make_plugin: MakePlugin, probes: Probes, hooks: str, expected: str
) -> None:
    root = make_plugin({f"{P}/hooks/hooks.json": hooks})
    check = _plugin_check(root, probes, "plugin.hooks")
    rendered = f"{check.status} {check.message}\n" + "\n".join(check.details)
    assert expected in rendered


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"onFailure": "block"}, 'FAIL: SessionStart[0].hooks[0]: needs "onFailure"'),
        ({"timeout": None}, "WARN: SessionStart[0].hooks[0]: no timeout"),
        (
            {"command": "sh ${CLAUDE_PLUGIN_ROOT}/scripts/pa hook session-start"},
            'WARN: SessionStart[0].hooks[0]: quote "${CLAUDE_PLUGIN_ROOT}"',
        ),
        (
            {"command": 'sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" hook explode'},
            "FAIL: SessionStart[0].hooks[0]: 'pa hook explode' is not a hook handler",
        ),
        (
            {"command": 'sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" hook stop'},
            "WARN: SessionStart[0].hooks[0]: 'pa hook stop' wired to SessionStart",
        ),
        ({"command": "echo hi"}, None),
    ],
)
def test_given_handler_variants_when_checked_then_reported(
    make_plugin: MakePlugin, probes: Probes, override: dict[str, object], expected: str | None
) -> None:
    handler: dict[str, object] = {
        "type": "command",
        "command": 'sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" hook session-start',
        "timeout": 10,
        "onFailure": "continue",
        **override,
    }
    handler = {k: v for k, v in handler.items() if v is not None}
    hooks = {"hooks": {"SessionStart": [{"hooks": [handler]}]}}
    root = make_plugin({f"{P}/hooks/hooks.json": json.dumps(hooks)})
    check = _plugin_check(root, probes, "plugin.hooks")
    if expected is None:
        assert check.status == PASS
    else:
        assert expected in "\n".join(check.details)


def test_given_large_descriptions_when_checked_then_budget_warns(
    make_plugin: MakePlugin, probes: Probes
) -> None:
    long = "Use when " + "x" * 1000
    files = {
        f"{P}/skills/s{i}/SKILL.md": f"---\nname: s{i}\ndescription: {long}\n"
        "user-invocable: false\nwhen_to_use: also\n---\n"
        for i in range(7)
    }
    check = _plugin_check(make_plugin(files), probes, "plugin.descriptions")
    assert check.status == WARN
    assert "(budget 6000)" in check.message
    assert check.details[0].endswith("1013 chars")


def test_given_report_when_counted_then_ok_reflects_failures() -> None:
    report = DoctorReport("p", "q", (Check("a", PASS, "x"), Check("b", WARN, "y")))
    assert report.counts == {"PASS": 1, "WARN": 1, "FAIL": 0}
    assert report.ok
    failing = DoctorReport("p", "q", (Check("c", FAIL, "z", "fix it", ("d",) * 25),))
    assert not failing.ok
    text = doctor.report_text(failing)
    assert "fix: fix it" in text
    assert "… 5 more" in text
    assert text.endswith("Summary: 0 PASS, 0 WARN, 1 FAIL\n")
    assert doctor.report_text(DoctorReport("p", "q", ())).startswith("pragmatic-arch doctor")
