"""Unit tests for doctor's frontmatter reader and the ``pa`` invocation dry-parser."""

from __future__ import annotations

import argparse

import pytest

from pragmatic_arch import doctor
from pragmatic_arch.doctor import check_invocation, extract_invocations, parse_frontmatter


def _fm(body: str) -> dict[str, object] | None:
    return parse_frontmatter(f"---\n{body}\n---\nbody\n")[0]


def test_given_scalars_when_parsed_then_typed() -> None:
    data = _fm(
        "name: x\n"
        "on: yes\n"
        "off: off\n"
        "nothing: ~\n"
        "empty:\n"
        "count: 42\n"
        "neg: -3\n"
        "word: plain text # comment\n"
        "single: 'it''s'\n"
        'double: "say \\"hi\\""\n'
        "$schema: s\n"
        "# a comment line\n"
        "\n"
        "flow: [a, 'b', \"c\", 1]\n"
        "noflow: []\n"
    )
    assert data == {
        "name": "x",
        "on": True,
        "off": False,
        "nothing": None,
        "empty": None,
        "count": 42,
        "neg": -3,
        "word": "plain text",
        "single": "it's",
        "double": 'say "hi"',
        "$schema": "s",
        "flow": ["a", "b", "c", 1],
        "noflow": [],
    }


def test_given_blocks_when_parsed_then_lists_maps_and_block_scalars() -> None:
    data = _fm(
        "skills:\n"
        "  - alpha\n"
        "  - 'beta'\n"
        "  -\n"
        "metadata:\n"
        "  owner: me\n"
        "  tags: [x]\n"
        "literal: |\n"
        "  line one\n"
        "  line two\n"
        "\n"
        "folded: >\n"
        "  joined\n"
        "  words\n"
        "multi: first part\n"
        "  continues here\n"
        'quoted: "starts here\n'
        '  and ends here"\n'
    )
    assert data == {
        "skills": ["alpha", "beta", None],
        "metadata": {"owner": "me", "tags": ["x"]},
        "literal": "line one\nline two",
        "folded": "joined words",
        "multi": "first part continues here",
        "quoted": "starts here and ends here",
    }


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("no frontmatter\n", "no frontmatter"),
        ("", "no frontmatter"),
        ("---\nname: x\n", "not closed"),
        ("---\n  indented: x\n---\n", "cannot parse line"),
        ("---\nname: 'open\n---\n", "unterminated quoted string"),
        ('---\nname: "bad \\q"\n---\n', "invalid double-quoted string"),
        ("---\nname: [a, b\n---\n", "unterminated flow list"),
        ('---\nname: "\n---\n', "unterminated quoted string"),
    ],
)
def test_given_malformed_frontmatter_when_parsed_then_error(text: str, error: str) -> None:
    data, problem, _ = parse_frontmatter(text)
    assert data is None
    assert problem is not None
    assert error in problem


def test_given_values_when_truthy_and_tools_then_claude_code_semantics() -> None:
    assert doctor._truthy("Yes")
    assert doctor._truthy(1)
    assert not doctor._truthy("no")
    assert doctor._truthy(True)
    assert doctor._tool_names('Read, Grep, Bash(sh "x/pa" *)') == (
        "Read",
        "Grep",
        'Bash(sh "x/pa" *)',
    )
    assert doctor._tool_names(["Read", "Write Edit"]) == ("Read", "Write", "Edit")
    assert doctor._tool_names(None) == ()


def test_given_markdown_when_extracted_then_invocations_with_flags() -> None:
    text = (
        'allowed-tools: Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)\n'
        'Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" journey --path .` then\n'
        "sh ${CLAUDE_PLUGIN_ROOT}/scripts/pa stage | tee x && echo done\n"
        'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/pa.py" adr new "Unclosed title\n'
        'sh "${CLAUDE_PLUGIN_ROOT}"/scripts/pa sla downtime --availability 99.9 # comment\n'
    )
    found = extract_invocations(text, "x.md")
    assert [(i.line, i.args, i.quoted, i.legacy) for i in found] == [
        (2, ("journey", "--path", "."), True, False),
        (3, ("stage",), False, False),
        (4, ("adr", "new", '"Unclosed', "title"), True, True),
        (5, ("sla", "downtime", "--availability", "99.9"), True, False),
    ]


@pytest.mark.parametrize(
    "args",
    [
        ["journey", "--path", "."],
        ["journey", "--format=json"],
        ["journey", "--pa", "x"],
        ["adr", "new", "Use a modular monolith", "--supersedes", "3"],
        ["adr", "lint", "[--strict-book]", "--pair", "a", "b"],
        ["adr", "lint", "--many", "a", "b", "--strict-book"],
        ["scan", "all", "security", "--fail-on", "high"],
        ["scan", "[all|<analyzer>...]"],
        ["hook", "session-start", "label"],
        ["sla", "downtime", "--availability", "<pct>", "--convention", "book"],
        ["sla", "downtime|downtime"],
        ["adr", "<sub>"],
        ["review", "$ARGUMENTS"],
        ["decide", "--help"],
        ["--version"],
        ["stage", "*"],
        ["board", "..."],
    ],
)
def test_given_valid_invocations_when_checked_then_accepted(
    fake_parser: argparse.ArgumentParser, args: list[str]
) -> None:
    assert check_invocation(fake_parser, args) is None


@pytest.mark.parametrize(
    ("args", "problem"),
    [
        (["nope"], "unknown sub-command 'nope' for 'pa'"),
        (["adr", "drop"], "unknown sub-command 'drop' for 'adr'"),
        (["journey", "--bogus"], "unknown option '--bogus' for 'journey'"),
        (["journey", "-x"], "unknown option '-x' for 'journey'"),
        (["journey", "extra"], "unexpected argument 'extra' for 'journey'"),
        (["hook", "explode"], "invalid value 'explode' for 'hook' event"),
        (["sla", "downtime|uptime"], "unknown sub-command 'uptime' for 'sla'"),
        (["adr"], "'adr' needs a sub-command"),
        ([], "'pa' needs a sub-command"),
        (["--format", "json"], "'pa' needs a sub-command"),
    ],
)
def test_given_broken_invocations_when_checked_then_problem(
    fake_parser: argparse.ArgumentParser, args: list[str], problem: str
) -> None:
    result = check_invocation(fake_parser, args)
    assert result is not None
    assert result.startswith(problem)


def test_given_ambiguous_prefix_when_option_resolved_then_unknown() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--alpha")
    parser.add_argument("--alps")
    assert doctor._option(parser, "--al") is None
    assert doctor._option(parser, "--alph") is not None


def test_given_handler_default_when_checked_then_leaf_accepted() -> None:
    root = argparse.ArgumentParser()
    child = root.add_subparsers().add_parser("x")
    child.add_subparsers().add_parser("y")
    child.set_defaults(handler=print)
    assert check_invocation(root, ["x"]) is None
