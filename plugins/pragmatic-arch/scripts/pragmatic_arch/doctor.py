r"""Health checks for the plugin installation and for the current project (``pa doctor``).

``doctor`` answers two questions: *is the plugin itself well-formed?* (manifests, version
consistency, skills, commands, agents, hooks, the ``pa`` invocations written in the
markdown, built-in self-checks, the description budget, a usable Python, a writable plugin
home) and *why is the plugin quiet in this project?* (configuration and organisation
policy, opt-in, decision log, effective hook profile, the last hook error, git history,
the review cache). Every check yields ``PASS``, ``WARN`` or ``FAIL`` with a one-line message, a fix
and details; the command exits 1 when any check fails.

Checks are a Registry of small functions (Strategy) over an immutable
:class:`PluginContext` / :class:`ProjectContext`; every side effect (PATH lookups,
interpreter probes, building the CLI parser, the in-process hook dry run, the clock) is
injected through :class:`Probes` so the checks are deterministic under test.

Frontmatter is parsed with a small YAML-subset reader (:func:`parse_frontmatter`): plain,
single- and double-quoted scalars, block (``|``/``>``) scalars, flow and block lists and
one level of nested mappings, which is everything Claude Code component files use.

Examples:
    >>> parse_frontmatter('---\nname: x\ndescription: "Use when y"\n---\nbody\n')[0]
    {'name': 'x', 'description': 'Use when y'}
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import types
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO

from pragmatic_arch.core.clikit import EXIT_FINDINGS, EXIT_OK, common_parent, emit, output_format
from pragmatic_arch.core.config import Config, load_config, resolve_adr_dir
from pragmatic_arch.core.errors import ConfigError
from pragmatic_arch.core.paths import HOME_ENV, plugin_home, review_cache_path, state_dir
from pragmatic_arch.core.policy import is_catch_all
from pragmatic_arch.core.render import to_plain
from pragmatic_arch.core.textutil import sanitize_line
from pragmatic_arch.journey import ADR_FILE, is_opted_in

__all__ = [
    "EXPECTED_COMMANDS",
    "FAIL",
    "HOOK_EVENTS",
    "PASS",
    "WARN",
    "Check",
    "DoctorReport",
    "HookRun",
    "Invocation",
    "Probes",
    "check_invocation",
    "dry_run_hooks",
    "extract_invocations",
    "last_error_path",
    "parse_frontmatter",
    "register_cli",
    "report_text",
    "run",
    "run_self_checks",
]

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
"""Check outcomes, from fine to broken."""

_RANK: Mapping[str, int] = {PASS: 0, WARN: 1, FAIL: 2}
MIN_PYTHON = (3, 10)
DESCRIPTION_BUDGET = 6_000
"""Total model-visible description characters before Claude Code starts dropping some."""
SKILL_DESCRIPTION_MAX = 1_024
AGENT_DESCRIPTION_MAX = 250
SKILL_LINES_MAX = 150
HOOK_BUDGET_S = 1.5
LAST_ERROR_FILE = "last-error.json"
"""Fallback name of the hook runtime's last-error record inside ``state_dir``."""
PROFILE_ENV = "CLAUDE_PLUGIN_OPTION_HOOK_PROFILE"
ENABLED_ENV = "CLAUDE_PLUGIN_OPTION_HOOKS_ENABLED"
PROFILES: tuple[str, ...] = ("minimal", "standard", "strict")
_FALSE = frozenset({"0", "false", "no", "off"})
_TRUE = frozenset({"1", "true", "yes", "on"})

EXPECTED_COMMANDS: tuple[str, ...] = (
    "sla",
    "capacity",
    "economics",
    "adr",
    "drivers",
    "context-map",
    "board",
    "decide",
    "scan",
    "review",
    "stage",
    "journey",
    "doctor",
    "hook",
)
"""Top-level ``pa`` sub-commands of SPEC §4.2 (each module registers through ``register_cli``)."""

HOOK_EVENTS: frozenset[str] = frozenset(
    {
        "SessionStart", "Setup", "UserPromptSubmit", "UserPromptExpansion",
        "PreSkillShellCommand", "PreToolUse", "PermissionRequest", "PermissionDenied",
        "PostToolUse", "PostToolUseFailure", "PostToolBatch", "Notification",
        "MessageDisplay", "SubagentStart", "SubagentStop", "TaskCreated", "TaskCompleted",
        "Stop", "StopFailure", "TeammateIdle", "InstructionsLoaded", "ConfigChange",
        "CwdChanged", "DirectoryAdded", "FileChanged", "WorktreeCreate", "WorktreeRemove",
        "PreCompact", "PostCompact", "PreModelSwitch", "PostModelSwitch", "Elicitation",
        "ElicitationResult", "SessionEnd",
    }
)  # fmt: skip
"""Claude Code hook events (research/plugin-format.md §7.2)."""

PA_EVENT_FOR: Mapping[str, frozenset[str]] = {
    "session-start": frozenset({"SessionStart"}),
    "user-prompt": frozenset({"UserPromptSubmit"}),
    "pre-write": frozenset({"PreToolUse"}),
    "pre-bash": frozenset({"PreToolUse"}),
    "post-write": frozenset({"PostToolUse"}),
    "stop": frozenset({"Stop"}),
}
"""Claude Code event each ``pa hook`` handler expects."""

_READ_ONLY_AGENT = re.compile(r"(?:reviewer|auditor|scout|grader)$")
_WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
_IGNORED_AGENT_KEYS = ("hooks", "mcpServers", "permissionMode", "initialPrompt")
_COLORS = frozenset({"red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan"})
_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_RESERVED_PREFIXES = ("claude-", "anthropic-", "anthropics-", "cc-plugin-")
_RESERVED_NAMES = frozenset({"claude", "anthropic", "anthropics", "claude-code", "claude-mods"})
_LAUNCHER = re.compile(
    r"(?P<quote>[\"']?)\$\{CLAUDE_PLUGIN_ROOT\}(?P=quote)?"
    r"(?P<path>/scripts/pa(?:\.py)?)(?P<end>[\"']?)(?P<args>[^\n`]*)"
)
_OPERATOR = re.compile(r"\s(?:\|\||\||&&|;|2?>>?|<|#)(?:\s|$)")
_PLACEHOLDER_START = ("<", "{", "$", "*", "…")
_VERSION_PY = re.compile(r"""__version__\s*=\s*["']([^"']+)["']""")
_CHANGELOG_ENTRY = re.compile(r"^##\s*\[?v?(\d+\.\d+\.\d+[^\]\s)]*)\]?", re.MULTILINE)
_PYPROJECT_VERSION = re.compile(r"""^version\s*=\s*["']([^"']+)["']""", re.MULTILINE)


# --------------------------------------------------------------------------- results


@dataclass(frozen=True)
class Check:
    """One health check result.

    Attributes:
        id: Stable check id (``plugin.skills``, ``project.config`` ...).
        status: ``PASS``, ``WARN`` or ``FAIL``.
        message: One line describing the outcome.
        fix: What to do about it (empty on ``PASS``).
        details: Individual problems or facts, one per line.
    """

    id: str
    status: str
    message: str
    fix: str = ""
    details: tuple[str, ...] = ()


@dataclass(frozen=True)
class DoctorReport:
    """Every check for one plugin root and one project.

    Attributes:
        plugin_root: Plugin directory checked.
        project: Project directory checked.
        checks: Results in check order.
    """

    plugin_root: str
    project: str
    checks: tuple[Check, ...]

    @property
    def counts(self) -> dict[str, int]:
        """Return the number of checks per status.

        Returns:
            ``{"PASS": n, "WARN": n, "FAIL": n}``.
        """
        return {s: sum(1 for c in self.checks if c.status == s) for s in (PASS, WARN, FAIL)}

    @property
    def ok(self) -> bool:
        """Tell whether no check failed.

        Returns:
            ``True`` without any ``FAIL``.
        """
        return self.counts[FAIL] == 0


def _worst(statuses: Iterable[str]) -> str:
    """Return the most severe status.

    Args:
        statuses: Statuses.

    Returns:
        ``PASS`` when empty.
    """
    return max(statuses, key=_RANK.__getitem__, default=PASS)


def _summary(
    check_id: str, problems: Sequence[tuple[str, str]], ok: str, fix: str, total: int
) -> Check:
    """Fold many ``(status, detail)`` problems into one check.

    Args:
        check_id: Check id.
        problems: Problems found.
        ok: Message when nothing is wrong.
        fix: Fix shown when something is wrong.
        total: Number of items inspected (for the message).

    Returns:
        The check.
    """
    if not problems:
        return Check(check_id, PASS, ok)
    status = _worst(s for s, _ in problems)
    message = f"{len(problems)} problem(s) in {total} item(s)"
    return Check(check_id, status, message, fix, tuple(f"{s}: {d}" for s, d in problems))


# --------------------------------------------------------------------------- frontmatter


class FrontmatterError(ValueError):
    """Frontmatter that Claude Code would not parse (the component loses its metadata)."""


def _scalar(text: str) -> object:
    """Convert a plain YAML scalar.

    Args:
        text: Unquoted scalar text.

    Returns:
        ``bool``, ``int``, ``None`` or the string.
    """
    lowered = text.lower()
    if lowered in {"true", "yes", "on"}:
        return True
    if lowered in {"false", "no", "off"}:
        return False
    if lowered in {"null", "~", ""}:
        return None
    return int(text) if re.fullmatch(r"-?\d+", text) else text


def _strip_comment(text: str) -> str:
    """Drop a trailing `` # comment`` from a plain scalar.

    Args:
        text: Scalar text.

    Returns:
        Text without the comment.
    """
    return re.split(r"\s+#", text, maxsplit=1)[0].strip()


def _quoted(text: str, key: str) -> str:
    """Decode a single- or double-quoted scalar.

    Args:
        text: Text starting with a quote.
        key: Key for error messages.

    Returns:
        The decoded string.

    Raises:
        FrontmatterError: When the quotes are unbalanced or the escapes invalid.
    """
    quote = text[0]
    if len(text) < 2 or not text.endswith(quote):
        raise FrontmatterError(f"{key}: unterminated quoted string")
    if quote == "'":
        return text[1:-1].replace("''", "'")
    try:
        decoded = json.loads(text)
    except ValueError as exc:
        raise FrontmatterError(f"{key}: invalid double-quoted string ({exc})") from exc
    return str(decoded)  # a JSON text that starts and ends with a quote is a string


def _flow_list(text: str) -> list[object]:
    """Decode a ``[a, "b", c]`` flow list (no nesting).

    Args:
        text: Text in brackets.

    Returns:
        The items.
    """
    inner = text[1:-1].strip()
    if not inner:
        return []
    return [
        _quoted(item, "item") if item[:1] in {'"', "'"} else _scalar(item)
        for item in (part.strip() for part in inner.split(","))
    ]


def _dedent(lines: Sequence[str]) -> list[str]:
    """Remove the common indentation of the non-blank lines.

    Args:
        lines: Indented lines.

    Returns:
        Dedented lines (blank lines kept empty).
    """
    widths = [len(line) - len(line.lstrip()) for line in lines if line.strip()]
    cut = min(widths, default=0)
    return [line[cut:] if line.strip() else "" for line in lines]


def _value(key: str, rest: str, block: Sequence[str]) -> object:
    """Decode the value of one key from its inline text and indented continuation.

    Args:
        key: Key (for error messages).
        rest: Text after ``key:``.
        block: Indented lines that follow.

    Returns:
        The value.

    Raises:
        FrontmatterError: On malformed input.
    """
    body = _dedent(block)
    if rest[:1] in {"|", ">"}:
        lines = [line.rstrip() for line in body]
        while lines and not lines[-1]:
            lines.pop()
        return "\n".join(lines) if rest[0] == "|" else " ".join(x for x in lines if x)
    if rest[:1] in {'"', "'"}:
        joined = " ".join([rest, *(line.strip() for line in body if line.strip())])
        return _quoted(joined, key)
    if rest.startswith("["):
        if not rest.endswith("]"):
            raise FrontmatterError(f"{key}: unterminated flow list")
        return _flow_list(rest)
    if not rest:
        items = [line for line in body if line.strip()]
        if items and all(line.startswith("- ") or line == "-" for line in items):
            return [
                _quoted(line[2:].strip(), key)
                if line[2:3] in {'"', "'"}
                else _scalar(_strip_comment(line[2:]))
                for line in items
            ]
        return _mapping(body) if items else None
    words = [_strip_comment(rest), *(line.strip() for line in body if line.strip())]
    return _scalar(" ".join(w for w in words if w))


_KEY = re.compile(r"^([A-Za-z0-9_$][A-Za-z0-9_.$-]*)\s*:(?:\s+(.*)|\s*)$")


def _mapping(lines: Sequence[str]) -> dict[str, object]:
    """Parse a block mapping (YAML subset).

    Args:
        lines: Mapping lines at indentation 0.

    Returns:
        Key → value.

    Raises:
        FrontmatterError: On a line that is neither ``key: value`` nor a continuation.
    """
    data: dict[str, object] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        match = _KEY.match(line)
        if match is None:
            raise FrontmatterError(f"cannot parse line {line.strip()[:60]!r}")
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j][:1] in {" ", "\t"}):
            j += 1
        key = match.group(1)
        data[key] = _value(key, (match.group(2) or "").strip(), lines[i + 1 : j])
        i = j
    return data


def parse_frontmatter(text: str) -> tuple[dict[str, object] | None, str | None, int]:
    """Parse the YAML frontmatter of a component file.

    Args:
        text: Whole file.

    Returns:
        ``(data or None, error or None, number of lines in the file)``.
    """
    lines = text.splitlines()
    total = len(lines)
    if not lines or lines[0].strip() != "---":
        return None, "no frontmatter (file must start with ---)", total
    end = next((i for i in range(1, total) if lines[i].strip() == "---"), None)
    if end is None:
        return None, "frontmatter is not closed with ---", total
    try:
        return _mapping(lines[1:end]), None, total
    except FrontmatterError as exc:
        return None, str(exc), total


def _truthy(value: object) -> bool:
    """Interpret a frontmatter boolean the way Claude Code does.

    Args:
        value: Parsed value.

    Returns:
        ``True`` for ``true``/``yes``/``on``/``1``.
    """
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUE


def _tool_names(value: object) -> tuple[str, ...]:
    """Split a ``tools``/``allowed-tools`` value into tool names.

    Args:
        value: Comma string or list.

    Returns:
        Names such as ``Read`` or ``Bash(sh ...)``.
    """
    items = value if isinstance(value, list) else [value] if isinstance(value, str) else []
    names: list[str] = []
    for item in items:
        text, depth, current = str(item), 0, ""
        for char in text:
            depth += (char == "(") - (char == ")")
            if char in ", " and depth == 0:
                names.append(current)
                current = ""
            else:
                current += char
        names.append(current)
    return tuple(n.strip() for n in names if n.strip())


# --------------------------------------------------------------------------- probes


@dataclass(frozen=True)
class HookRun:
    """Outcome of dry-running one hook handler in-process.

    Attributes:
        event: ``pa hook`` event.
        seconds: Wall time.
        error: Why it failed (empty when it emitted nothing or one JSON object).
    """

    event: str
    seconds: float
    error: str = ""


PythonProbe = Callable[[Sequence[str]], "tuple[int, int] | None"]
ParserFactory = Callable[[Callable[[str], None]], argparse.ArgumentParser]
DryRun = Callable[[Path, Mapping[str, str]], Sequence[HookRun]]
ImportModule = Callable[[str], types.ModuleType]


def probe_python(command: Sequence[str]) -> tuple[int, int] | None:
    """Ask an interpreter for its version the way the ``scripts/pa`` launcher does.

    Args:
        command: Interpreter command (``["python3"]``, ``["py", "-3"]``).

    Returns:
        ``(major, minor)``, or ``None`` when it cannot run.
    """
    code = "import sys;print('%d.%d' % sys.version_info[:2])"
    try:
        done = subprocess.run(
            [*command, "-S", "-c", code],
            capture_output=True,
            text=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.match(r"(\d+)\.(\d+)", done.stdout.strip())
    return (int(match.group(1)), int(match.group(2))) if match else None


def _default_parser(warn: Callable[[str], None]) -> argparse.ArgumentParser:
    """Build the real ``pa`` parser, collecting module load warnings.

    Args:
        warn: Sink for load warnings.

    Returns:
        The parser.
    """
    from pragmatic_arch import cli  # noqa: PLC0415 - cli imports this module

    return cli.build_parser(warn=warn)


_DRY_PAYLOADS: Mapping[str, Mapping[str, object]] = {
    "session-start": {"hook_event_name": "SessionStart", "source": "startup"},
    "user-prompt": {"hook_event_name": "UserPromptSubmit", "prompt": "should we add kafka?"},
    "pre-write": {
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": "pragmatic_arch_doctor_probe.py", "content": "x = 1\n"},
    },
    "pre-bash": {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "git status"},
    },
    "post-write": {
        "hook_event_name": "PostToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": "pragmatic_arch_doctor_probe.py", "content": "x = 1\n"},
        "tool_response": {},
    },
    "stop": {"hook_event_name": "Stop", "stop_hook_active": False},
}
"""Harmless payloads used to dry-run each hook handler."""


def _output_error(stdout: str) -> str:
    """Validate a hook's stdout: nothing, or exactly one JSON object.

    Args:
        stdout: Captured output.

    Returns:
        A problem description, or ``""``.
    """
    text = stdout.strip()
    if not text:
        return ""
    try:
        decoded = json.loads(text)
    except ValueError:
        return "stdout is not a single JSON object"
    return "" if isinstance(decoded, dict) else "stdout is JSON but not an object"


def _error_text(record: Mapping[str, object]) -> str:
    """Render a last-error record (``ts``, ``event``, ``error_type``, ``message``).

    Args:
        record: Decoded ``last-error.json``.

    Returns:
        One sanitised line.
    """
    parts = (record.get(k) for k in ("ts", "event", "error_type", "message"))
    return " ".join(sanitize_line(str(p), max_len=300) for p in parts if p not in (None, ""))


def last_error_path(
    env: Mapping[str, str], import_module: ImportModule = importlib.import_module
) -> Path:
    """Locate the hook runtime's last-error record.

    The hook runtime owns the location (``hooks.state.last_error_path``); the import is
    guarded so ``doctor`` still works when the hooks package is missing or broken.

    Args:
        env: Environment (plugin home).
        import_module: Importer.

    Returns:
        The record path (it may not exist).
    """
    try:
        located = import_module("pragmatic_arch.hooks.state").last_error_path(env)
    except Exception:  # fall back to the documented location
        return state_dir(env) / LAST_ERROR_FILE
    return Path(located)


def _pop_last_error(env: Mapping[str, str]) -> str:
    """Read and delete the last-error record a dry run left behind.

    Args:
        env: Dry-run environment (temporary plugin home).

    Returns:
        The error text, or ``""``.
    """
    path = last_error_path(env)
    data, error = _json_file(path)
    if error == "missing":
        return ""
    path.unlink(missing_ok=True)
    return _error_text(data) if isinstance(data, dict) else "unreadable last-error.json"


def dry_run_hooks(
    project: Path,
    env: Mapping[str, str],
    *,
    import_module: ImportModule = importlib.import_module,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[HookRun, ...]:
    """Run every hook handler in-process on a harmless payload (state in a temp dir).

    The watchdog is disabled (it would exit the doctor process) and ``PRAGMATIC_ARCH_HOME``
    points at a temporary directory, so a dry run never writes session state, error
    records or caches into the user's real plugin home.

    Args:
        project: Project directory used as ``cwd`` of the payloads.
        env: Environment.
        import_module: Importer (tests inject a fake runtime).
        clock: Monotonic clock.

    Returns:
        One result per event, or one ``runtime`` error when the runtime is unavailable.
    """
    try:
        runtime = import_module("pragmatic_arch.hooks.runtime")
        events = tuple(runtime.EVENTS)
    except Exception as exc:  # report, never raise: doctor must always finish
        return (HookRun("runtime", 0.0, f"{type(exc).__name__}: {exc}"),)
    results: list[HookRun] = []
    with tempfile.TemporaryDirectory(prefix="pa-doctor-") as data:
        run_env = {**env, HOME_ENV: data, "PRAGMATIC_ARCH_DEBUG": "1"}
        for event in events:
            payload = {
                "session_id": "pragmatic-arch-doctor",
                "cwd": project.as_posix(),
                **_DRY_PAYLOADS.get(event, {}),
            }
            out, err = io.StringIO(), io.StringIO()
            started = clock()
            try:
                handler = runtime.load_handler(event)
                runtime.run_hook(
                    handler,
                    stdin=io.BytesIO(json.dumps(payload).encode()),
                    stdout=out,
                    env=run_env,
                    clock=clock,
                    stderr=err,
                    watchdog=lambda *_args: lambda: None,
                )
            except Exception as exc:  # a broken handler module is a finding, not a crash
                err.write(f"{type(exc).__name__}: {exc}")
            trace = [line for line in err.getvalue().splitlines() if line.strip()]
            recorded = _pop_last_error(run_env)
            error = trace[-1] if trace else recorded or _output_error(out.getvalue())
            results.append(HookRun(event, round(clock() - started, 3), sanitize_line(error)))
    return tuple(results)


SMOKE_ARGS: tuple[tuple[str, ...], ...] = (
    ("adr", "list", "--path", "."),
    ("context-map", "validate", "--path", "."),
    ("board", "lint", "events.board.md"),
    ("sla", "downtime", "--availability", "99.9"),
    (
        "sla",
        "budget",
        "--availability",
        "99.9",
        "--deploys-per-month",
        "20",
        "--downtime-per-deploy-min",
        "5",
        "--hours-per-day",
        "14",
        "--days-per-week",
        "6",
        "--deploys-outside-window",
    ),
    ("capacity", "rps", "--requests-per-day", "86400"),
    (
        "economics",
        "payback",
        "--current-monthly",
        "100",
        "--new-monthly",
        "50",
        "--migration-cost",
        "600",
    ),
    ("decide", "deployment", "--path", "."),
)
"""Representative command lines the real parser must accept (parsed, never run)."""

SELF_CHECK_HELPERS: tuple[tuple[str, str], ...] = (("pragmatic_arch.decide.cli", "self_check"),)
"""``(module, function)`` self-checks: each returns a tuple of problems (Registry)."""

SelfChecks = Callable[[argparse.ArgumentParser], Sequence[str]]


def _smoke_problem(parser: argparse.ArgumentParser, argv: Sequence[str]) -> str | None:
    """Parse one representative command line with the real parser (nothing runs).

    Args:
        parser: Root ``pa`` parser.
        argv: Command line after the launcher.

    Returns:
        A problem, or ``None`` (also when the top-level command is missing: the
        ``plugin.cli-commands`` check reports that already).
    """
    sub = _subparsers(parser)
    if sub is None or argv[0] not in sub.choices:
        return None
    where = "pa " + " ".join(argv)
    try:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            namespace = parser.parse_args(list(argv))
    except SystemExit:  # argparse reports usage errors by exiting
        return f"{where}: does not parse"
    handler = getattr(namespace, "func", None) or getattr(namespace, "handler", None)
    return None if callable(handler) else f"{where}: no handler"


def _helper_problems(module: str, name: str, import_module: ImportModule) -> tuple[str, ...]:
    """Run one registered self-check function; never raises.

    Args:
        module: Dotted module name.
        name: Function name.
        import_module: Importer.

    Returns:
        Problems, each prefixed with ``module.name``.
    """
    label = f"{module}.{name}"
    try:
        helper = getattr(import_module(module), name, None)
        if not callable(helper):
            return (f"{label}: not available",)
        result = helper()
    except Exception as exc:  # a self-check reports, it never crashes doctor
        return (sanitize_line(f"{label}: {type(exc).__name__}: {exc}", max_len=300),)
    if not isinstance(result, tuple):
        return (f"{label}: returned {type(result).__name__}, not a tuple of problems",)
    return tuple(sanitize_line(f"{label}: {problem}", max_len=300) for problem in result)


def run_self_checks(
    parser: argparse.ArgumentParser,
    *,
    smoke: Sequence[Sequence[str]] = SMOKE_ARGS,
    helpers: Sequence[tuple[str, str]] = SELF_CHECK_HELPERS,
    import_module: ImportModule = importlib.import_module,
) -> tuple[str, ...]:
    """Parse the representative command lines and run every registered self-check.

    Args:
        parser: Root ``pa`` parser.
        smoke: Command lines to parse.
        helpers: ``(module, function)`` self-checks to run.
        import_module: Importer.

    Returns:
        Problems in registry order (empty when healthy).
    """
    problems = [p for p in (_smoke_problem(parser, argv) for argv in smoke) if p]
    for module, name in helpers:
        problems += _helper_problems(module, name, import_module)
    return tuple(problems)


def _now() -> datetime:
    """Return the current UTC time (the default clock).

    Returns:
        Timezone-aware datetime.
    """
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Probes:
    """Side-effect providers (Dependency Injection; replaced in tests).

    Attributes:
        which: PATH lookup.
        python_version: Interpreter version probe.
        running_version: Version of the interpreter running ``doctor``.
        is_windows: Platform switch.
        build_parser: Builds the ``pa`` parser and reports module load warnings.
        hook_dry_run: Runs the hook handlers in-process.
        now: Clock for cache ages.
        hook_profile: Profile given on the command line (Bash cannot see plugin options).
        self_checks: Parses representative command lines and runs built-in self-checks.
    """

    which: Callable[[str], str | None] = shutil.which
    python_version: PythonProbe = probe_python
    running_version: tuple[int, int] = (sys.version_info[0], sys.version_info[1])
    is_windows: bool = os.name == "nt"
    build_parser: ParserFactory = _default_parser
    hook_dry_run: DryRun = dry_run_hooks
    now: Callable[[], datetime] = _now
    hook_profile: str | None = None
    self_checks: SelfChecks = run_self_checks


# --------------------------------------------------------------------------- invocations


@dataclass(frozen=True)
class Invocation:
    """One ``pa`` invocation written in a markdown file.

    Attributes:
        path: Plugin-relative file.
        line: 1-based line.
        args: Tokens after the launcher.
        quoted: ``${CLAUDE_PLUGIN_ROOT}`` path is quoted.
        legacy: Uses ``pa.py`` instead of the ``pa`` launcher.
    """

    path: str
    line: int
    args: tuple[str, ...]
    quoted: bool
    legacy: bool


def _tokens(raw: str) -> tuple[str, ...]:
    """Split the text after the launcher into shell words, stopping at operators.

    Args:
        raw: Text after the launcher path on the same line.

    Returns:
        Tokens (``shlex`` when the quoting is balanced, else whitespace split).
    """
    text = _OPERATOR.split(f" {raw} ", maxsplit=1)[0]
    try:
        return tuple(shlex.split(text))
    except ValueError:
        return tuple(text.split())


def extract_invocations(text: str, path: str) -> tuple[Invocation, ...]:
    """Find every ``sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" <args>`` in markdown.

    Permission patterns such as ``Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)`` are
    skipped: they are not invocations.

    Args:
        text: Markdown.
        path: Path recorded on the results.

    Returns:
        Invocations in document order.
    """
    found: list[Invocation] = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in _LAUNCHER.finditer(line):
            before = line[: match.start()].rstrip()
            if before.endswith(("Bash(sh", "Bash(")):
                continue
            quoted = bool(match.group("quote")) or bool(match.group("end"))
            legacy = match.group("path").endswith(".py")
            args = _tokens(match.group("args"))
            found.append(Invocation(path, number, args, quoted, legacy))
    return tuple(found)


def _is_placeholder(token: str) -> bool:
    """Tell whether a token stands for "anything" in documentation.

    Args:
        token: Shell word.

    Returns:
        ``True`` for ``<x>``, ``{x}``, ``$VAR``, ``*``, ``...`` and similar.
    """
    return token.startswith(_PLACEHOLDER_START) or token in {"...", "…"} or not token


def _subparsers(
    parser: argparse.ArgumentParser,
) -> argparse._SubParsersAction[argparse.ArgumentParser] | None:
    """Return the sub-command action of a parser, if any.

    Args:
        parser: Parser.

    Returns:
        The action or ``None``.
    """
    return next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)


def _option(parser: argparse.ArgumentParser, token: str) -> argparse.Action | None:
    """Resolve an option string (exact, or a unique ``--long`` prefix as argparse allows).

    Args:
        parser: Parser.
        token: ``--name`` or ``--name=value``.

    Returns:
        The action, or ``None`` when unknown or ambiguous.
    """
    name = token.split("=", 1)[0]
    options = parser._option_string_actions
    if name in options:
        return options[name]
    if not name.startswith("--"):
        return None
    hits = {id(a): a for opt, a in options.items() if opt.startswith(name)}
    return next(iter(hits.values())) if len(hits) == 1 else None


def _alternatives(token: str) -> tuple[str, ...]:
    """Expand documentation alternatives (``validate|render``) and strip ``[...]``.

    Args:
        token: Shell word.

    Returns:
        Alternatives to check.
    """
    return tuple(token.strip("[]").split("|"))


@dataclass(frozen=True)
class _State:
    """Where a dry parse stands.

    Attributes:
        parser: Parser that reads the next token.
        path: Sub-commands chosen so far.
        position: Index of the next positional action.
        values: Option values still to skip (``-1`` = greedy until the next option).
    """

    parser: argparse.ArgumentParser
    path: tuple[str, ...] = ()
    position: int = 0
    values: int = 0


def _values_needed(action: argparse.Action, token: str) -> int:
    """Count the values an option consumes after its own token.

    Args:
        action: Option action.
        token: The option token (``--x=1`` carries its value).

    Returns:
        Number of values, ``-1`` for "until the next option".
    """
    if action.nargs == 0 or "=" in token:
        return 0
    if action.nargs in ("*", "+", argparse.REMAINDER):
        return -1
    return action.nargs if isinstance(action.nargs, int) else 1


def _advance_option(state: _State, token: str) -> _State | str:
    """Consume an option token.

    Args:
        state: Current state.
        token: ``--name`` or ``--name=value``.

    Returns:
        The next state (with the values to skip), or a problem description.
    """
    action = _option(state.parser, token)
    if action is None:
        return f"unknown option {token!r} for '{' '.join(state.path) or 'pa'}'"
    return replace(state, values=_values_needed(action, token))


def _advance(state: _State, token: str) -> _State | str:
    """Consume one (non-placeholder) token.

    Args:
        state: Current state.
        token: Token.

    Returns:
        The next state, or a problem description.
    """
    if token.startswith("-") and len(token) > 1:
        return _advance_option(state, token)
    where = " ".join(state.path) or "pa"
    positionals = [a for a in state.parser._actions if not a.option_strings]
    if state.position >= len(positionals):
        return f"unexpected argument {token!r} for '{where}'"
    action = positionals[state.position]
    if isinstance(action, argparse._SubParsersAction):
        if token not in action.choices:
            choices = ", ".join(action.choices)
            return f"unknown sub-command {token!r} for '{where}' (choose from {choices})"
        return _State(action.choices[token], (*state.path, token))
    if action.choices is not None and token not in action.choices:
        return f"invalid value {token!r} for '{where}' {action.dest}"
    greedy = action.nargs in ("*", "+", argparse.REMAINDER)
    return replace(state, position=state.position + (0 if greedy else 1))


def check_invocation(parser: argparse.ArgumentParser, args: Sequence[str]) -> str | None:
    """Dry-parse an invocation against the real CLI without running it (no ``--help``).

    The command path must exist, options must be known to the selected sub-parser and
    positional choices must match; option values are skipped and verification stops at
    the first placeholder (``<file>``, ``$ARGUMENTS``, ``*`` ...).

    Args:
        parser: Root ``pa`` parser.
        args: Tokens after the launcher.

    Returns:
        A problem description, or ``None`` when the invocation is valid.

    Examples:
        >>> p = argparse.ArgumentParser()
        >>> s = p.add_subparsers()
        >>> s.add_parser("journey").set_defaults(func=print)
        >>> check_invocation(p, ["journey"]) is None, check_invocation(p, ["x"])
        (True, "unknown sub-command 'x' for 'pa' (choose from journey)")
    """
    state = _State(parser)
    for token in args:
        if state.values and not (state.values < 0 and token.startswith("-")):
            state = replace(state, values=max(state.values - 1, -1))
            continue
        if token in {"-h", "--help", "--version"}:
            return None
        if _is_placeholder(token):
            return None
        options = [alt for alt in _alternatives(token) if not _is_placeholder(alt)]
        outcomes = [_advance(replace(state, values=0), alt) for alt in options]
        problem = next((o for o in outcomes if isinstance(o, str)), None)
        if problem is not None:
            return problem
        state = next((o for o in outcomes if isinstance(o, _State)), state)
    sub = _subparsers(state.parser)
    handler = state.parser.get_default("func") or state.parser.get_default("handler")
    if sub is not None and handler is None:
        where = " ".join(state.path) or "pa"
        return f"'{where}' needs a sub-command (choose from {', '.join(sub.choices)})"
    return None


# --------------------------------------------------------------------------- plugin checks


@dataclass(frozen=True)
class PluginContext:
    """Inputs of the plugin checks.

    Attributes:
        root: Plugin root.
        marketplace_root: Directory holding ``.claude-plugin/marketplace.json``, if found.
        manifest: Decoded ``plugin.json`` (``None`` when missing or invalid).
        probes: Side-effect providers.
        parser: Real ``pa`` parser.
        load_warnings: Problems met while building the parser.
    """

    root: Path
    marketplace_root: Path | None
    manifest: Mapping[str, object] | None
    probes: Probes
    parser: argparse.ArgumentParser
    load_warnings: tuple[str, ...] = ()


def _read(path: Path) -> str | None:
    """Read a UTF-8 text file.

    Args:
        path: File.

    Returns:
        Text, or ``None`` when unreadable.
    """
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


def _json_file(path: Path) -> tuple[object, str | None]:
    """Read and decode a JSON file.

    Args:
        path: File.

    Returns:
        ``(data, error)``; ``error`` is ``"missing"`` when the file does not exist.
    """
    text = _read(path)
    if text is None:
        return None, "missing" if not path.exists() else "unreadable"
    try:
        return json.loads(text), None
    except ValueError as exc:
        return None, f"invalid JSON ({exc})"


def _rel(ctx: PluginContext, path: Path) -> str:
    """Express a path relative to the plugin root.

    Args:
        ctx: Context.
        path: Path below the root.

    Returns:
        POSIX relative path.
    """
    return path.relative_to(ctx.root).as_posix()


def _manifest_failure(data: object) -> str | None:
    """Find the first fatal problem of a decoded plugin.json.

    Args:
        data: Decoded JSON.

    Returns:
        The problem, or ``None``.
    """
    if not isinstance(data, dict):
        return "plugin.json is not a JSON object"
    name = data.get("name")
    if not isinstance(name, str) or not _NAME.match(name):
        return f"invalid plugin name {name!r}"
    if name.startswith(_RESERVED_PREFIXES) or name in _RESERVED_NAMES:
        return f"reserved plugin name {name!r}"
    return next(
        (
            f"component path {key!r} must start with './'"
            for key in ("commands", "agents", "skills", "hooks", "outputStyles")
            if isinstance(data.get(key), str) and not str(data[key]).startswith("./")
        ),
        None,
    )


def _check_manifest(ctx: PluginContext) -> Check:
    """``plugin.manifest``: plugin.json parses and has the required fields.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    data, error = _json_file(ctx.root / ".claude-plugin" / "plugin.json")
    fix = "Create .claude-plugin/plugin.json with name, version, description, author."
    failure = f"plugin.json {error}" if error is not None else _manifest_failure(data)
    if failure is not None or not isinstance(data, dict):
        return Check("plugin.manifest", FAIL, str(failure), fix)
    author = data.get("author")
    missing = [k for k in ("version", "description") if not isinstance(data.get(k), str)]
    if not (isinstance(author, dict) and isinstance(author.get("name"), str)):
        missing.append("author.name")
    if missing:
        return Check("plugin.manifest", WARN, f"plugin.json lacks {', '.join(missing)}", fix)
    return Check("plugin.manifest", PASS, f"{data['name']} {data['version']}")


def _find_marketplace(root: Path) -> Path | None:
    """Find the marketplace root at or above the plugin root (at most three levels up).

    Args:
        root: Plugin root.

    Returns:
        The directory containing ``.claude-plugin/marketplace.json``, or ``None``.
    """
    resolved = root.resolve()
    for candidate in (resolved, *resolved.parents[:3]):
        if (candidate / ".claude-plugin" / "marketplace.json").is_file():
            return candidate
    return None


def _marketplace_entry(data: object, name: object) -> tuple[dict[str, object] | None, str]:
    """Validate the catalog and find the plugin's entry.

    Args:
        data: Decoded marketplace.json.
        name: Plugin name.

    Returns:
        ``(entry or None, problem)``; the problem is empty when the entry is fine.
    """
    if not isinstance(data, dict):
        return None, "marketplace.json is not an object"
    owner, plugins = data.get("owner"), data.get("plugins")
    owner_ok = isinstance(owner, dict) and isinstance(owner.get("name"), str)
    if not isinstance(data.get("name"), str) or not owner_ok or not isinstance(plugins, list):
        return None, "marketplace.json lacks name, owner.name or plugins"
    entry = next((p for p in plugins if isinstance(p, dict) and p.get("name") == name), None)
    return entry, "" if entry is not None else f"no marketplace entry named {name!r}"


def _check_marketplace(ctx: PluginContext) -> Check:
    """``plugin.marketplace``: the catalog lists the plugin, without a version.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    base = ctx.marketplace_root
    if base is None:
        return Check(
            "plugin.marketplace",
            PASS,
            "no marketplace.json above the plugin (normal for an installed copy)",
        )
    data, error = _json_file(base / ".claude-plugin" / "marketplace.json")
    fix = "Fix .claude-plugin/marketplace.json (name, owner.name, plugins[] with name/source)."
    name = ctx.manifest.get("name") if ctx.manifest else ctx.root.name
    entry, problem = (
        (None, f"marketplace.json {error}") if error else _marketplace_entry(data, name)
    )
    if entry is None:
        return Check("plugin.marketplace", FAIL, problem, fix)
    if "version" in entry:
        return Check(
            "plugin.marketplace",
            FAIL,
            "marketplace entry carries a version; plugin.json is the only version source",
            "Remove `version` from the marketplace entry.",
        )
    source = entry.get("source")
    if isinstance(source, str) and (base / source).resolve() != ctx.root.resolve():
        message = f"entry source {source!r} does not point at this plugin"
        return Check("plugin.marketplace", WARN, message, fix)
    return Check("plugin.marketplace", PASS, f"listed as {name} (no entry version)")


def _versions(ctx: PluginContext) -> dict[str, str]:
    """Collect the version from every source that exists.

    Args:
        ctx: Context.

    Returns:
        Source label → version.
    """
    found: dict[str, str] = {}
    if ctx.manifest and isinstance(ctx.manifest.get("version"), str):
        found["plugin.json"] = str(ctx.manifest["version"])
    package = ctx.root / "scripts" / "pragmatic_arch"
    for candidate in (package / "core" / "version.py", package / "__init__.py"):
        match = _VERSION_PY.search(_read(candidate) or "")
        if match:
            found["__version__"] = match.group(1)
            break
    bases = [b for b in (ctx.marketplace_root, ctx.root) if b is not None]
    for base in bases:
        match = _PYPROJECT_VERSION.search(_project_section(_read(base / "pyproject.toml") or ""))
        if match:
            found["pyproject.toml"] = match.group(1)
            break
    for base in bases:
        match = _CHANGELOG_ENTRY.search(_read(base / "CHANGELOG.md") or "")
        if match:
            found["CHANGELOG.md"] = match.group(1)
            break
    return found


def _project_section(text: str) -> str:
    """Return the ``[project]`` table of a pyproject file (stdlib-only, no tomllib on 3.10).

    Args:
        text: pyproject.toml content.

    Returns:
        The table's lines (empty when absent).
    """
    match = re.search(r"^\[project\]\s*$(.*?)(?=^\[|\Z)", text, re.MULTILINE | re.DOTALL)
    return match.group(1) if match else ""


def _check_versions(ctx: PluginContext) -> Check:
    """``plugin.version``: plugin.json == pyproject == ``__version__`` == top CHANGELOG entry.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    found = _versions(ctx)
    details = tuple(f"{k}: {v}" for k, v in found.items())
    if len(set(found.values())) > 1:
        return Check(
            "plugin.version",
            FAIL,
            "version sources disagree",
            "Bump every source together (plugin.json is authoritative).",
            details,
        )
    if not found:
        return Check("plugin.version", WARN, "no version found", "Set version in plugin.json.")
    return Check(
        "plugin.version",
        PASS,
        f"{next(iter(found.values()))} in {', '.join(found)}",
        details=details,
    )


def _component(path: Path) -> tuple[dict[str, object] | None, str | None, int]:
    """Read a component file's frontmatter.

    Args:
        path: Markdown file.

    Returns:
        ``(data, error, line count)``.
    """
    text = _read(path)
    if text is None:
        return None, "unreadable", 0
    return parse_frontmatter(text)


def _skill_problems(ctx: PluginContext, directory: Path) -> list[tuple[str, str]]:
    """Check one skill directory.

    Args:
        ctx: Context.
        directory: ``skills/<name>``.

    Returns:
        ``(status, detail)`` problems.
    """
    skill = directory / "SKILL.md"
    where = _rel(ctx, skill)
    if not skill.is_file():
        return [(FAIL, f"{_rel(ctx, directory)}: SKILL.md missing")]
    data, error, lines = _component(skill)
    if data is None:
        return [(FAIL, f"{where}: {error}")]
    problems: list[tuple[str, str]] = []
    if data.get("name") != directory.name:
        problems.append(
            (FAIL, f"{where}: name {data.get('name')!r} != directory {directory.name!r}")
        )
    description = data.get("description")
    model_visible = not _truthy(data.get("disable-model-invocation", False))
    if not isinstance(description, str) or not description.strip():
        problems.append((FAIL, f"{where}: description missing"))
    elif len(description) > SKILL_DESCRIPTION_MAX:
        problems.append((FAIL, f"{where}: description over {SKILL_DESCRIPTION_MAX} chars"))
    elif model_visible and not description.startswith("Use when"):
        problems.append((WARN, f"{where}: description should start with 'Use when'"))
    if model_visible and _truthy(data.get("user-invocable", True)):
        problems.append((WARN, f"{where}: knowledge skill without 'user-invocable: false'"))
    if lines > SKILL_LINES_MAX:
        problems.append((WARN, f"{where}: {lines} lines (budget {SKILL_LINES_MAX})"))
    return problems


def _check_skills(ctx: PluginContext) -> Check:
    """``plugin.skills``: SKILL.md per directory, name == dir, trigger-first descriptions.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    base = ctx.root / "skills"
    dirs = sorted(d for d in base.iterdir() if d.is_dir()) if base.is_dir() else []
    if not dirs:
        return Check("plugin.skills", WARN, "no skills found", "Add skills/<name>/SKILL.md.")
    problems = [p for d in dirs for p in _skill_problems(ctx, d)]
    return _summary(
        "plugin.skills",
        problems,
        f"{len(dirs)} skills valid",
        "Fix the listed SKILL.md frontmatter.",
        len(dirs),
    )


def _markdown_files(directory: Path) -> list[Path]:
    """List ``*.md`` files directly inside a directory.

    Args:
        directory: Directory.

    Returns:
        Sorted files (empty when the directory is missing).
    """
    return sorted(directory.glob("*.md")) if directory.is_dir() else []


def _command_problems(ctx: PluginContext, path: Path) -> list[tuple[str, str]]:
    """Check one command file.

    Args:
        ctx: Context.
        path: ``commands/<name>.md``.

    Returns:
        ``(status, detail)`` problems.
    """
    where = _rel(ctx, path)
    data, error, _ = _component(path)
    if data is None:
        return [(FAIL, f"{where}: {error}")]
    problems: list[tuple[str, str]] = []
    if not isinstance(data.get("description"), str) or not str(data["description"]).strip():
        problems.append((FAIL, f"{where}: description missing"))
    if path.stem != "review" and not _truthy(data.get("disable-model-invocation", False)):
        problems.append((WARN, f"{where}: user verb without 'disable-model-invocation: true'"))
    if "Bash" in _tool_names(data.get("allowed-tools", "")):
        problems.append((WARN, f"{where}: allowed-tools pre-approves bare Bash"))
    return problems


def _check_commands(ctx: PluginContext) -> Check:
    """``plugin.commands``: frontmatter, description, model-invocation policy.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    files = _markdown_files(ctx.root / "commands")
    if not files:
        return Check("plugin.commands", WARN, "no commands found", "Add commands/<name>.md.")
    problems = [p for f in files for p in _command_problems(ctx, f)]
    return _summary(
        "plugin.commands",
        problems,
        f"{len(files)} commands valid",
        "Fix the listed command frontmatter.",
        len(files),
    )


def _agent_problems(ctx: PluginContext, path: Path) -> list[tuple[str, str]]:
    """Check one agent file.

    Args:
        ctx: Context.
        path: ``agents/<name>.md``.

    Returns:
        ``(status, detail)`` problems.
    """
    where = _rel(ctx, path)
    data, error, _ = _component(path)
    if data is None:
        return [(FAIL, f"{where}: {error}")]
    problems: list[tuple[str, str]] = []
    name = data.get("name")
    if not isinstance(name, str) or not name:
        problems.append((FAIL, f"{where}: name missing"))
    elif name != path.stem:
        problems.append((WARN, f"{where}: name {name!r} != file name {path.stem!r}"))
    description = data.get("description")
    if not isinstance(description, str) or not description.strip():
        problems.append((FAIL, f"{where}: description missing"))
    elif len(description) > AGENT_DESCRIPTION_MAX:
        problems.append((WARN, f"{where}: description over {AGENT_DESCRIPTION_MAX} chars"))
    tools = _tool_names(data.get("tools", ""))
    read_only = bool(_READ_ONLY_AGENT.search(path.stem))
    writes = sorted(_WRITE_TOOLS & {t.split("(")[0] for t in tools})
    if read_only and not tools:
        problems.append((FAIL, f"{where}: no 'tools' list, so it inherits Write and Edit"))
    elif writes:
        status = FAIL if read_only else WARN
        problems.append((status, f"{where}: reviewer has write tools {', '.join(writes)}"))
    problems += [
        (WARN, f"{where}: '{key}' is ignored in plugin agents")
        for key in _IGNORED_AGENT_KEYS
        if key in data
    ]
    color = data.get("color")
    if color is not None and color not in _COLORS:
        problems.append((WARN, f"{where}: unknown color {color!r}"))
    return problems


def _check_agents(ctx: PluginContext) -> Check:
    """``plugin.agents``: frontmatter, read-only reviewers, ignored keys.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    files = _markdown_files(ctx.root / "agents")
    if not files:
        return Check("plugin.agents", WARN, "no agents found", "Add agents/<name>.md.")
    problems = [p for f in files for p in _agent_problems(ctx, f)]
    return _summary(
        "plugin.agents",
        problems,
        f"{len(files)} agents valid",
        "Fix the listed agent frontmatter; reviewers get Read, Grep, Glob, Bash.",
        len(files),
    )


def _all_markdown(root: Path) -> list[Path]:
    """List every markdown file of the plugin (hidden directories skipped).

    Args:
        root: Plugin root.

    Returns:
        Sorted files.
    """
    return sorted(
        p
        for p in root.rglob("*.md")
        if not any(part.startswith(".") for part in p.relative_to(root).parts)
    )


def _check_cli_references(ctx: PluginContext) -> Check:
    """``plugin.cli-references``: every ``pa`` invocation in markdown names a real command.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    invocations = [
        inv
        for path in _all_markdown(ctx.root)
        for inv in extract_invocations(_read(path) or "", _rel(ctx, path))
    ]
    problems: list[tuple[str, str]] = []
    for inv in invocations:
        where = f"{inv.path}:{inv.line}"
        if inv.legacy:
            problems.append((WARN, f"{where}: legacy pa.py launcher; use sh .../scripts/pa"))
        if not inv.quoted:
            problems.append((WARN, f'{where}: quote "${{CLAUDE_PLUGIN_ROOT}}/scripts/pa"'))
        problem = check_invocation(ctx.parser, inv.args)
        if problem:
            problems.append((FAIL, f"{where}: pa {' '.join(inv.args)} → {problem}"))
    return _summary(
        "plugin.cli-references",
        problems,
        f"{len(invocations)} pa invocation(s) match the CLI",
        "Correct the invocation or register the missing sub-command.",
        len(invocations),
    )


def _check_cli_commands(ctx: PluginContext) -> Check:
    """``plugin.cli-commands``: every feature module loads and registers its commands.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    sub = _subparsers(ctx.parser)
    registered = set(sub.choices) if sub is not None else set()
    problems = [(FAIL, f"load: {sanitize_line(w, max_len=300)}") for w in ctx.load_warnings]
    problems += [
        (FAIL, f"missing sub-command: {c}") for c in EXPECTED_COMMANDS if c not in registered
    ]
    return _summary(
        "plugin.cli-commands",
        problems,
        f"{len(registered)} sub-commands registered",
        "Fix the feature module named in the warning (pa --help shows what loaded).",
        len(EXPECTED_COMMANDS),
    )


def _check_self_checks(ctx: PluginContext) -> Check:
    """``plugin.self-checks``: sample ``pa`` command lines parse; helpers match the book.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    problems = tuple(ctx.probes.self_checks(ctx.parser))
    if problems:
        return Check(
            "plugin.self-checks",
            FAIL,
            f"{len(problems)} self-check problem(s)",
            "Run the named command or helper directly; fix the module that drifted.",
            problems,
        )
    return Check("plugin.self-checks", PASS, "built-in self-checks pass")


def _hook_choices(ctx: PluginContext) -> frozenset[str]:
    """Return the events ``pa hook`` accepts (from the real parser).

    Args:
        ctx: Context.

    Returns:
        Event names; empty when the hook command is not registered.
    """
    sub = _subparsers(ctx.parser)
    hook = sub.choices.get("hook") if sub is not None else None
    if hook is None:
        return frozenset()
    actions = [a for a in hook._actions if not a.option_strings and a.choices is not None]
    return frozenset(str(c) for a in actions[:1] for c in a.choices or ())


def _handler_problems(
    event: str, handler: object, where: str, choices: frozenset[str]
) -> list[tuple[str, str]]:
    """Check one hook handler.

    Args:
        event: Claude Code event of the matcher group.
        handler: Handler object.
        where: Location text.
        choices: Events ``pa hook`` accepts.

    Returns:
        ``(status, detail)`` problems.
    """
    if not isinstance(handler, dict):
        return [(FAIL, f"{where}: handler is not an object")]
    problems: list[tuple[str, str]] = []
    if handler.get("onFailure") != "continue":
        problems.append(
            (
                FAIL,
                f'{where}: needs "onFailure": "continue" (a failing hook '
                "must not block edits, e.g. on Windows without Git Bash)",
            )
        )
    if "timeout" not in handler:
        problems.append((WARN, f"{where}: no timeout"))
    command = str(handler.get("command", ""))
    if "${CLAUDE_PLUGIN_ROOT}" in command and '"${CLAUDE_PLUGIN_ROOT}' not in command:
        problems.append((WARN, f'{where}: quote "${{CLAUDE_PLUGIN_ROOT}}"'))
    match = re.search(r"scripts/pa(?:\.py)?[\"']?\s+hook\s+(\S+)", command)
    if match:
        name = match.group(1).strip("\"'")
        if name not in choices:
            problems.append((FAIL, f"{where}: 'pa hook {name}' is not a hook handler"))
        elif event not in PA_EVENT_FOR.get(name, frozenset({event})):
            problems.append((WARN, f"{where}: 'pa hook {name}' wired to {event}"))
    return problems


def _hooks_problems(data: Mapping[str, object], choices: frozenset[str]) -> list[tuple[str, str]]:
    """Check the ``hooks`` object of hooks.json.

    Args:
        data: Decoded hooks.json.
        choices: Events ``pa hook`` accepts.

    Returns:
        ``(status, detail)`` problems.
    """
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return [(FAIL, 'missing the top-level "hooks" object')]
    problems: list[tuple[str, str]] = []
    for event, groups in hooks.items():
        if event not in HOOK_EVENTS:
            problems.append((FAIL, f"{event}: unknown hook event"))
            continue
        for g, group in enumerate(groups if isinstance(groups, list) else [None]):
            handlers = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(handlers, list):
                problems.append((FAIL, f'{event}[{g}]: matcher group needs a "hooks" list'))
                continue
            for h, handler in enumerate(handlers):
                problems += _handler_problems(event, handler, f"{event}[{g}].hooks[{h}]", choices)
    return problems


def _check_hooks(ctx: PluginContext) -> Check:
    """``plugin.hooks``: hooks.json shape, fail-open handlers, real ``pa hook`` events.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    data, error = _json_file(ctx.root / "hooks" / "hooks.json")
    if error == "missing":
        return Check(
            "plugin.hooks",
            WARN,
            "no hooks/hooks.json: guardrail hooks are off",
            "Ship hooks/hooks.json.",
        )
    if error is not None or not isinstance(data, dict):
        return Check(
            "plugin.hooks",
            FAIL,
            f"hooks.json {error or 'is not an object'}",
            "Fix hooks/hooks.json.",
        )
    problems = _hooks_problems(data, _hook_choices(ctx))
    events = data.get("hooks")
    total = len(events) if isinstance(events, dict) else 0
    return _summary(
        "plugin.hooks",
        problems,
        f"{total} hook event(s) wired, all fail-open",
        "Fix hooks/hooks.json as listed.",
        total,
    )


def _descriptions(ctx: PluginContext) -> list[tuple[str, int]]:
    """Measure every model-visible description (skills, commands, agents).

    Args:
        ctx: Context.

    Returns:
        ``(file, characters)`` pairs.
    """
    files = [
        *(d / "SKILL.md" for d in sorted((ctx.root / "skills").glob("*/"))),
        *_markdown_files(ctx.root / "commands"),
        *_markdown_files(ctx.root / "agents"),
    ]
    sizes: list[tuple[str, int]] = []
    for path in files:
        data, _, _ = _component(path) if path.is_file() else (None, None, 0)
        if data is None or _truthy(data.get("disable-model-invocation", False)):
            continue
        text = f"{data.get('description') or ''}{data.get('when_to_use') or ''}"
        sizes.append((_rel(ctx, path), len(text)))
    return sizes


def _check_description_budget(ctx: PluginContext) -> Check:
    """``plugin.descriptions``: total model-visible description size (R1: ≤ 6,000 chars).

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    sizes = _descriptions(ctx)
    total = sum(n for _, n in sizes)
    largest = sorted(sizes, key=lambda item: (-item[1], item[0]))[:3]
    details = tuple(f"{path}: {n} chars" for path, n in largest)
    message = f"{total} chars across {len(sizes)} model-visible descriptions"
    if total > DESCRIPTION_BUDGET:
        return Check(
            "plugin.descriptions",
            WARN,
            f"{message} (budget {DESCRIPTION_BUDGET})",
            "Shorten the largest descriptions or make user verbs disable-model-invocation.",
            details,
        )
    return Check("plugin.descriptions", PASS, message, details=details)


PLUGIN_CHECKS: tuple[Callable[[PluginContext], Check], ...] = (
    _check_manifest,
    _check_marketplace,
    _check_versions,
    _check_skills,
    _check_commands,
    _check_agents,
    _check_cli_commands,
    _check_self_checks,
    _check_cli_references,
    _check_hooks,
    _check_description_budget,
)
"""Plugin checks, in report order (Registry)."""


# --------------------------------------------------------------------------- environment


def _launcher_candidates(env: Mapping[str, str]) -> list[tuple[str, ...]]:
    """Return the interpreters ``scripts/pa`` tries, in order.

    Args:
        env: Environment (``PRAGMATIC_ARCH_PYTHON`` first when set).

    Returns:
        Commands.
    """
    explicit = env.get("PRAGMATIC_ARCH_PYTHON")
    return [*([(explicit,)] if explicit else []), ("python3",), ("python",), ("py", "-3")]


def _check_python(env: Mapping[str, str], probes: Probes) -> Check:
    """``environment.python``: which interpreter the launcher picks (R4: 3.9 trap).

    Args:
        env: Environment.
        probes: Side-effect providers.

    Returns:
        The check.
    """
    if probes.running_version < MIN_PYTHON:
        return Check(
            "environment.python",
            FAIL,
            f"doctor runs on Python {probes.running_version[0]}.{probes.running_version[1]}",
            "Install Python 3.10 or newer.",
        )
    seen: list[str] = []
    for command in _launcher_candidates(env):
        if probes.which(command[0]) is None:
            continue
        version = probes.python_version(command)
        label = " ".join(command)
        shown = f"{version[0]}.{version[1]}" if version else "unusable"
        if version is not None and version >= MIN_PYTHON:
            details = (*seen, f"{label}: {shown}")
            if seen:
                return Check(
                    "environment.python",
                    WARN,
                    f"launcher skips {seen[0]} and uses {label} ({shown})",
                    "Set PRAGMATIC_ARCH_PYTHON to a 3.10+ "
                    "interpreter, or upgrade the first one on PATH.",
                    details,
                )
            return Check(
                "environment.python", PASS, f"launcher uses {label} ({shown})", details=details
            )
        seen.append(f"{label}: {shown}")
    return Check(
        "environment.python",
        FAIL,
        "no Python 3.10+ for the launcher: hooks do nothing and commands print an install hint",
        "Install Python 3.10 or newer, or set PRAGMATIC_ARCH_PYTHON.",
        tuple(seen),
    )


def _check_shell(probes: Probes) -> Check:
    """``environment.shell``: ``sh`` exists for the shell-form hook commands.

    Args:
        probes: Side-effect providers.

    Returns:
        The check.
    """
    if probes.which("sh") or probes.which("bash"):
        return Check("environment.shell", PASS, "sh found for hook commands")
    hint = "Install Git for Windows (Git Bash)." if probes.is_windows else "Install a POSIX sh."
    return Check("environment.shell", WARN, "no sh on PATH: hooks fail open and stay silent", hint)


def _check_data_dir(env: Mapping[str, str]) -> Check:
    """``environment.plugin-data``: the plugin home (cache, state, policy) is writable.

    The plugin home is ``$PRAGMATIC_ARCH_HOME`` or the OS per-user data directory
    (:func:`pragmatic_arch.core.paths.plugin_home`); ``CLAUDE_PLUGIN_DATA`` is never used
    because the Bash tool running ``pa`` does not receive it.

    Args:
        env: Environment.

    Returns:
        The check.
    """
    directory = plugin_home(env)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".doctor-"):
            pass
    except OSError as exc:
        return Check(
            "environment.plugin-data",
            WARN,
            f"{directory} is not writable "
            f"({exc.strerror or exc}): no review cache, no hook session state",
            f"Make the directory writable or set {HOME_ENV}.",
        )
    source = HOME_ENV if env.get(HOME_ENV) else "OS default"
    return Check("environment.plugin-data", PASS, f"{directory} writable ({source})")


def _check_hook_dry_run(project: Path, env: Mapping[str, str], probes: Probes) -> Check:
    """``hooks.dry-run``: every handler runs on a harmless payload, fast, valid JSON.

    Args:
        project: Project directory.
        env: Environment.
        probes: Side-effect providers.

    Returns:
        The check.
    """
    runs = probes.hook_dry_run(project, env)
    problems = [(FAIL, f"{r.event}: {r.error}") for r in runs if r.error]
    problems += [
        (WARN, f"{r.event}: {r.seconds:.2f} s (budget {HOOK_BUDGET_S:g} s)")
        for r in runs
        if not r.error and r.seconds > HOOK_BUDGET_S
    ]
    return _summary(
        "hooks.dry-run",
        problems,
        f"{len(runs)} handler(s) answered in time",
        "Run with PRAGMATIC_ARCH_DEBUG=1 to see the traceback.",
        len(runs),
    )


# --------------------------------------------------------------------------- project checks


@dataclass(frozen=True)
class ProjectContext:
    """Inputs of the project checks.

    Attributes:
        root: Project directory.
        env: Environment.
        probes: Side-effect providers.
        config: Loaded configuration (``None`` when invalid).
    """

    root: Path
    env: Mapping[str, str]
    probes: Probes
    config: Config | None = None


def _check_config(ctx: ProjectContext) -> tuple[Check, Config | None]:
    """``project.config``: ``.pragmatic-arch.json`` and the organisation policy are valid.

    An unreadable or invalid config is a WARN, not a FAIL: it is a project problem, the
    plugin itself works, and the hooks fall back to defaults (``pa`` commands exit 2 until
    it is fixed). A catch-all ``ignore_paths`` entry is a WARN too: it silently hides every
    file from the analyzers (organisation policies drop such entries themselves).

    Args:
        ctx: Context.

    Returns:
        ``(check, config or None)``.
    """
    try:
        cfg = load_config(ctx.root, ctx.env)
    except ConfigError as exc:
        reason = sanitize_line(str(exc), max_len=300)
        return Check(
            "project.config",
            WARN,
            f"config unusable, hooks fall back to defaults and pa commands exit 2: {reason}",
            "Fix the file named in the message.",
        ), None
    policy = f"; policy {cfg.policy_source} applied" if cfg.policy_source else ""
    broad = tuple(glob for glob in cfg.ignore_paths if is_catch_all(glob))
    if broad:
        return Check(
            "project.config",
            WARN,
            f"catch-all ignore_paths entry hides every file from the analyzers{policy}",
            "Narrow or remove the entry: ignore only generated or vendored paths.",
            tuple(f"ignore_paths: {sanitize_line(glob)!r} matches every file" for glob in broad),
        ), cfg
    if cfg.warnings:
        return Check(
            "project.config",
            WARN,
            f"{len(cfg.warnings)} warning(s){policy}",
            "Remove unknown keys; policy adjustments are intentional.",
            tuple(cfg.warnings),
        ), cfg
    exists = (ctx.root / ".pragmatic-arch.json").is_file()
    return Check(
        "project.config", PASS, ("valid" if exists else "defaults (no file)") + policy
    ), cfg


def _check_opt_in(ctx: ProjectContext, cfg: Config) -> Check:
    """``project.opt-in``: architecture hooks only speak in opted-in projects.

    Args:
        ctx: Context.
        cfg: Configuration.

    Returns:
        The check.
    """
    if is_opted_in(ctx.root, cfg):
        return Check("project.opt-in", PASS, "opted in (config, decision log or docs present)")
    return Check(
        "project.opt-in",
        WARN,
        "not opted in: only the security hooks run here",
        "Run /pragmatic-arch:start to opt in.",
    )


def _check_decision_log(ctx: ProjectContext, cfg: Config) -> Check:
    """``project.decision-log``: the decision log exists (book: from day one).

    Args:
        ctx: Context.
        cfg: Configuration.

    Returns:
        The check.
    """
    directory = resolve_adr_dir(ctx.root, cfg)
    if not directory.is_dir():
        return Check(
            "project.decision-log",
            WARN,
            "no decision log",
            'Run sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr init.',
        )
    count = sum(1 for p in directory.iterdir() if ADR_FILE.match(p.name))
    return Check("project.decision-log", PASS, f"{directory.name}: {count} record(s)")


def _check_hook_profile(ctx: ProjectContext, cfg: Config) -> Check:
    """``project.hooks``: effective hook switch and profile (explains silence).

    Bash cannot see ``CLAUDE_PLUGIN_OPTION_*``, so ``--hook-profile`` may supply the
    profile; the environment is used otherwise.

    Args:
        ctx: Context.
        cfg: Configuration.

    Returns:
        The check.
    """
    raw = (ctx.probes.hook_profile or ctx.env.get(PROFILE_ENV, "")).strip().lower()
    enabled = ctx.env.get(ENABLED_ENV, "").strip().lower() not in _FALSE
    source = "--hook-profile" if ctx.probes.hook_profile else (PROFILE_ENV if raw else "default")
    profile = raw if raw in PROFILES else "standard"
    details = (
        f"profile: {profile} ({source})",
        f"security_block: {cfg.hooks.security_block}",
        f"boundary: {cfg.hooks.boundary}",
    )
    if raw and raw not in PROFILES:
        return Check(
            "project.hooks",
            WARN,
            f"unknown hook profile {raw!r}; standard is used",
            f"Choose one of {', '.join(PROFILES)}.",
            details,
        )
    if not enabled or not cfg.hooks.enabled:
        where = "plugin option hooks_enabled" if not enabled else ".pragmatic-arch.json hooks"
        return Check(
            "project.hooks",
            WARN,
            f"hooks disabled by {where}",
            "Re-enable them if the silence is unintended.",
            details,
        )
    if profile == "minimal":
        return Check(
            "project.hooks",
            WARN,
            "profile minimal: only the secret deny and the bash guard run",
            "Use standard for architecture reminders.",
            details,
        )
    return Check("project.hooks", PASS, f"hooks enabled, profile {profile}", details=details)


def _check_last_error(ctx: ProjectContext) -> Check:
    """``project.last-hook-error``: the most recent hook failure, if one was recorded.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    path = last_error_path(ctx.env)
    data, error = _json_file(path)
    if error == "missing":
        return Check("project.last-hook-error", PASS, "no hook error recorded")
    if not isinstance(data, dict):
        return Check(
            "project.last-hook-error", WARN, f"{path.name} is unreadable", f"Delete {path}."
        )
    text = _error_text(data) or "(empty record)"
    return Check(
        "project.last-hook-error",
        WARN,
        f"last hook error: {text}",
        "Re-run with PRAGMATIC_ARCH_DEBUG=1; report it if it persists.",
    )


def _check_history(ctx: ProjectContext) -> Check:
    """``project.history``: git history exists and is complete (history analyzers need it).

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    git = next(
        (d / ".git" for d in (ctx.root, *ctx.root.resolve().parents) if (d / ".git").exists()), None
    )
    if git is None:
        return Check(
            "project.history",
            WARN,
            "not a git repository: history, branch and DORA checks are skipped",
            "Run inside a git work tree.",
        )
    if git.is_dir() and (git / "shallow").exists():
        return Check(
            "project.history",
            WARN,
            "shallow clone: hotspots and cadence are incomplete",
            "git fetch --unshallow",
        )
    return Check("project.history", PASS, "git history available")


def _check_cache(ctx: ProjectContext) -> Check:
    """``project.cache``: the last review (read by SessionStart), its age and truncation.

    Args:
        ctx: Context.

    Returns:
        The check.
    """
    path = review_cache_path(ctx.root, ctx.env)
    data, error = _json_file(path)
    if error == "missing":
        return Check(
            "project.cache", PASS, "no cached review yet (/pragmatic-arch:review creates one)"
        )
    if not isinstance(data, dict):
        return Check(
            "project.cache", WARN, "cached review is unreadable", "Re-run /pragmatic-arch:review."
        )
    age = ""
    with contextlib.suppress(TypeError, ValueError):
        generated = datetime.fromisoformat(str(data.get("generated_at")))
        days = (ctx.probes.now() - generated).total_seconds() / 86400
        age = f", {days:.0f} day(s) old"
    results = data.get("results")
    truncated = any(
        isinstance(r, dict) and isinstance(r.get("metrics"), dict) and r["metrics"].get("truncated")
        for r in (results if isinstance(results, list) else [])
    )
    if truncated:
        return Check(
            "project.cache",
            WARN,
            f"last review hit the file limit{age}",
            "Add ignore_paths for generated or vendored code.",
        )
    return Check("project.cache", PASS, f"cached review present{age}")


def _project_checks(ctx: ProjectContext) -> list[Check]:
    """Run the project checks.

    Args:
        ctx: Context.

    Returns:
        Results in report order.
    """
    if not ctx.root.is_dir():
        return [
            Check(
                "project.config",
                FAIL,
                f"project directory {ctx.root} not found",
                "Pass --project with an existing directory.",
            )
        ]
    config_check, cfg = _check_config(ctx)
    checks = [config_check]
    usable = cfg or Config()
    checks += [
        _check_opt_in(ctx, usable),
        _check_decision_log(ctx, usable),
        _check_hook_profile(ctx, usable),
        _check_last_error(ctx),
        _check_history(ctx),
        _check_cache(ctx),
    ]
    return checks


# --------------------------------------------------------------------------- facade


def run(
    plugin_root: Path,
    project: Path,
    env: Mapping[str, str],
    *,
    probes: Probes | None = None,
) -> DoctorReport:
    """Run every plugin, environment and project check (Facade).

    Args:
        plugin_root: Plugin directory (contains ``.claude-plugin/plugin.json``).
        project: Project directory.
        env: Environment.
        probes: Side-effect providers (real ones by default).

    Returns:
        The report; never raises because of a malformed plugin or project.
    """
    tools = probes or Probes()
    root = Path(plugin_root)
    warnings: list[str] = []
    parser = tools.build_parser(warnings.append)
    data, _ = _json_file(root / ".claude-plugin" / "plugin.json")
    ctx = PluginContext(
        root=root,
        marketplace_root=_find_marketplace(root),
        manifest=data if isinstance(data, dict) else None,
        probes=tools,
        parser=parser,
        load_warnings=tuple(warnings),
    )
    checks = [check(ctx) for check in PLUGIN_CHECKS]
    checks += [_check_python(env, tools), _check_shell(tools), _check_data_dir(env)]
    checks.append(_check_hook_dry_run(Path(project), env, tools))
    checks += _project_checks(ProjectContext(Path(project), env, tools))
    return DoctorReport(
        root.resolve().as_posix(), Path(project).resolve().as_posix(), tuple(checks)
    )


def report_text(report: DoctorReport) -> str:
    """Render a doctor report as an aligned table with fixes and details.

    Args:
        report: Report.

    Returns:
        Text ending in a newline.
    """
    lines = [f"pragmatic-arch doctor — plugin: {report.plugin_root}; project: {report.project}"]
    width = max((len(c.id) for c in report.checks), default=0)
    for check in report.checks:
        lines.append(f"{check.status:<4}  {check.id:<{width}}  {check.message}")
        if check.status != PASS:
            lines += [f"{'':6}{'':<{width}}  - {d}" for d in check.details[:20]]
            hidden = len(check.details) - 20
            lines += [f"{'':6}{'':<{width}}  … {hidden} more"] if hidden > 0 else []
            lines += [f"{'':6}{'':<{width}}  fix: {check.fix}"] if check.fix else []
    counts = report.counts
    lines.append(f"Summary: {counts[PASS]} PASS, {counts[WARN]} WARN, {counts[FAIL]} FAIL")
    return "\n".join(lines) + "\n"


def _default_root(env: Mapping[str, str]) -> Path:
    """Return the plugin root: ``CLAUDE_PLUGIN_ROOT`` or the directory above ``scripts``.

    Args:
        env: Environment.

    Returns:
        Plugin root.
    """
    explicit = env.get("CLAUDE_PLUGIN_ROOT")
    return Path(explicit) if explicit else Path(__file__).resolve().parents[2]


def _run(args: argparse.Namespace, out: TextIO) -> int:
    """Handle ``pa doctor``.

    Args:
        args: Parsed arguments.
        out: Output stream.

    Returns:
        1 when any check fails, else 0.
    """
    env = os.environ
    root = Path(args.plugin_root) if args.plugin_root else _default_root(env)
    report = run(root, Path(args.project), env, probes=Probes(hook_profile=args.hook_profile))
    fmt = "json" if args.json else output_format(args, "text")
    plain = {**to_plain_dict(report), "counts": report.counts, "ok": report.ok}
    emit(out, command="doctor", fmt=fmt, result=plain, text=report_text(report))
    return EXIT_OK if report.ok else EXIT_FINDINGS


def to_plain_dict(report: DoctorReport) -> dict[str, object]:
    """Convert a report to plain JSON data.

    Args:
        report: Report.

    Returns:
        JSON-compatible mapping.
    """
    plain = to_plain(report)
    return plain if isinstance(plain, dict) else {}


def register_cli(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``pa doctor``.

    Args:
        sub: Root sub-parser action.
    """
    parser = sub.add_parser(
        "doctor",
        parents=[common_parent()],
        help="plugin and project health checks (PASS/WARN/FAIL; exit 1 on FAIL)",
        description="Check the plugin (manifests, versions, skills, commands, agents, hooks, "
        "pa invocations in markdown, self-checks, description budget, Python, plugin home, "
        "hook dry run) and "
        "explain the plugin's behaviour in this project (config and policy, opt-in, decision "
        "log, hook profile, last hook error, git history, review cache).",
    )
    parser.add_argument("--plugin-root", help="plugin directory (default: this plugin)")
    parser.add_argument("--project", default=".", help="project directory (default: .)")
    parser.add_argument(
        "--hook-profile",
        choices=PROFILES,
        help="hook profile to assume (Bash cannot see the plugin options)",
    )
    parser.add_argument("--json", action="store_true", help="same as --format json")
    parser.set_defaults(func=_run)
