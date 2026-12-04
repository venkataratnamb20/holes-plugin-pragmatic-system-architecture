"""Every ``pa`` invocation written in plugin markdown parses with the real CLI (R4 §4).

Markdown shows commands with placeholders (``N``, ``[title]``, ``<path>``, ``a|b``); they
are normalised to concrete values before parsing with ``pragmatic_arch.cli.build_parser``.
``${CLAUDE_PLUGIN_ROOT}`` must always be quoted so paths with spaces work.
"""

from __future__ import annotations

import contextlib
import io
import re
import shlex

from pa_plugin_helpers import PLUGIN, plugin_markdown

from pragmatic_arch.cli import build_parser

INVOCATION = re.compile(r'sh "\$\{CLAUDE_PLUGIN_ROOT\}/scripts/pa"[ \t]+([^`\n]*)')
_CUT = re.compile(r"\s(\|\||\||&&|;|>|2>|#)\s")
_PLACEHOLDER = re.compile(r"^(<[^>]*>|\[[^\]]*\]|[A-Z][A-Z0-9_]*|\.\.\.|…|\$\w+)$")
_VAR = "${CLAUDE_PLUGIN_ROOT}"


def invocations() -> list[tuple[str, int, str]]:
    found = []
    for path in plugin_markdown():
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in INVOCATION.finditer(line):
                args = match.group(1).strip()
                if args.startswith("*"):  # allowed-tools prefix pattern
                    continue
                found.append((path.relative_to(PLUGIN).as_posix(), lineno, args))
    return found


def normalise(args: str) -> list[str] | None:
    """Turn a documented command into concrete argv (``None`` = not checkable).

    Placeholders that are option values become ``1``; a placeholder in a positional slot
    ends the checkable prefix (``pa hook <event>`` checks ``pa hook``).
    """
    tokens = shlex.split(_CUT.split(args)[0])
    argv: list[str] = []
    in_bracket = False
    for token in tokens:
        if in_bracket or (token.startswith("[") and not token.endswith("]")):
            in_bracket = not token.endswith("]")
            if argv and argv[-1].startswith("-"):
                argv.append("1")
            continue
        if token in {"...", "…"}:
            break
        if _PLACEHOLDER.match(token):
            if token.startswith("$"):
                continue
            if not argv or not argv[-1].startswith("-"):
                return argv or None  # positional placeholder: check the prefix only
            argv.append("1")
            continue
        argv.append(token.split("|")[0] if "|" in token and not token.startswith("-") else token)
    return argv or None


def parse_ok(argv: list[str]) -> tuple[bool, str]:
    """Parse argv; docs may omit required options, which ``argv + --help`` then checks."""
    for attempt in (argv, [*argv, "--help"]):
        err = io.StringIO()
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                build_parser().parse_args(attempt)
        except SystemExit as exc:
            message = (err.getvalue().strip().splitlines() or [""])[-1]
            if exc.code in (0, None):
                return True, ""
            if "arguments are required" not in message:
                return False, message
            continue
        return True, ""
    return False, "required arguments missing and --help failed"


def test_markdown_mentions_the_cli() -> None:
    assert len(invocations()) >= 20


def test_every_documented_pa_invocation_parses() -> None:
    failures = []
    for where, lineno, args in invocations():
        try:
            argv = normalise(args)
        except ValueError as exc:  # unbalanced quotes
            failures.append(f"{where}:{lineno}: {args!r} ({exc})")
            continue
        if argv is None:
            continue
        ok, message = parse_ok(argv)
        if not ok:
            failures.append(f"{where}:{lineno}: pa {' '.join(argv)} -> {message}")
    assert not failures, "\n".join(failures)


def test_plugin_root_variable_is_always_quoted() -> None:
    bad = []
    for path in sorted(PLUGIN.rglob("*")):
        if not path.is_file() or path.suffix not in {".md", ".json", ".sh", ""}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(re.escape(_VAR), text):
            start = match.start()
            before = text[start - 1] if start else ""
            # Shell commands must quote it; a code span starting with it is a file-tool path
            # (Read/Glob) or a prose mention, where quotes would become part of the path.
            if before not in {'"', "'", "`"}:
                line = text.count("\n", 0, start) + 1
                bad.append(f"{path.relative_to(PLUGIN)}:{line}")
    assert not bad, "unquoted ${CLAUDE_PLUGIN_ROOT}: " + ", ".join(bad)


def test_normalise_examples() -> None:
    assert normalise('adr new "Deployment strategy: [verdict]"') == [
        "adr",
        "new",
        "Deployment strategy: [verdict]",
    ]
    assert normalise("sla downtime --availability A") == ["sla", "downtime", "--availability", "1"]
    assert normalise("<group> <calc> …") is None
    assert normalise("hook <event>") == ["hook"]
    assert normalise("scan modules --path . | head") == ["scan", "modules", "--path", "."]
    assert normalise("doctor --project [project]") == ["doctor", "--project", "1"]
    assert normalise("review [--quick|--deep]") == ["review"]
    assert parse_ok(["economics", "component-share"]) == (True, "")
    assert parse_ok(["no-such-command"])[0] is False
