"""Unit tests for pragmatic_arch.cli (dispatch, module loading, formats, fail-open hooks)."""

from __future__ import annotations

import argparse
import io
import json
import os
import types
from collections.abc import Callable
from typing import TextIO
from unittest import mock

import pytest

from pragmatic_arch import __version__, cli
from pragmatic_arch.core.config import ConfigError

Handler = Callable[[argparse.Namespace, TextIO], "int | None"]


def _module(register: Callable[[argparse._SubParsersAction], None] | None) -> types.ModuleType:
    module = types.ModuleType("fake")
    if register is not None:
        module.register_cli = register  # type: ignore[attr-defined]
    return module


def _calc(sub: argparse._SubParsersAction) -> None:
    sla = sub.add_parser("sla", help="SLA maths")
    inner = sla.add_subparsers(dest="sla_command")
    down = inner.add_parser("downtime", aliases=["dt"])
    down.add_argument("--availability", type=float, required=True)

    def run(args: argparse.Namespace, out: TextIO) -> int:
        minutes = round((100 - args.availability) / 100 * 525_600, 1)
        cli.emit(args, out, {"minutes": minutes}, {"text": f"{minutes} min/year\n"})
        return 0

    down.set_defaults(func=run)


def _handler_module(name: str, handler: Handler, *, own_format: bool = False) -> types.ModuleType:
    def register(sub: argparse._SubParsersAction) -> None:
        parser = sub.add_parser(name)
        if own_format:
            parser.add_argument("--format", choices=["mermaid", "json"], default="mermaid")
        parser.set_defaults(handler=handler)

    return _module(register)


_TABLE = ("table",)


def _run(
    argv: list[str],
    table: dict[str, object],
    *,
    debug: bool = False,
    modules: tuple[str, ...] | None = _TABLE,
) -> tuple[int, str, str]:
    def import_module(name: str) -> types.ModuleType:
        value = table.get(name)
        if value is None:
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        if isinstance(value, BaseException):
            raise value
        assert isinstance(value, types.ModuleType)
        return value

    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"PRAGMATIC_ARCH_DEBUG": "1" if debug else "0"}):
        code = cli.main(
            argv,
            stdout=out,
            stderr=err,
            import_module=import_module,
            modules=tuple(table) if modules is _TABLE else modules,
        )
    return code, out.getvalue(), err.getvalue()


def test_cli_modules_match_spec() -> None:
    assert cli.CLI_MODULES == (
        "pragmatic_arch.calc.cli",
        "pragmatic_arch.adr.cli",
        "pragmatic_arch.decide.cli",
        "pragmatic_arch.domain.cli",
        "pragmatic_arch.review",
        "pragmatic_arch.stage",
        "pragmatic_arch.journey",
        "pragmatic_arch.doctor",
        "pragmatic_arch.hooks.runtime",
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["--format", "json", "sla", "downtime", "--availability", "99.9"],
        ["sla", "downtime", "--availability", "99.9", "--format", "json"],
        ["sla", "--format", "json", "dt", "--availability", "99.9"],
        ["--format=json", "sla", "downtime", "--availability=99.9"],
    ],
)
def test_format_flag_works_before_or_after_subcommands(argv: list[str]) -> None:
    code, out, err = _run(argv, {"calc": _module(_calc)})
    assert (code, err) == (0, "")
    assert json.loads(out) == {
        "tool": "pragmatic-arch",
        "version": __version__,
        "schema_version": 1,
        "command": "sla downtime",
        "result": {"minutes": 525.6},
    }


def test_default_text_output() -> None:
    code, out, _ = _run(["sla", "downtime", "--availability", "99.9"], {"calc": _module(_calc)})
    assert (code, out) == (0, "525.6 min/year\n")


def test_subparser_with_its_own_format_option_is_left_alone() -> None:
    seen: list[str] = []

    def handler(args: argparse.Namespace, out: TextIO) -> int:
        seen.append(args.format)
        return 0

    table = {"ctx": _handler_module("context-map", handler, own_format=True)}
    assert _run(["context-map"], table)[0] == 0
    assert _run(["context-map", "--format", "json"], table)[0] == 0
    assert seen == ["mermaid", "json"]


def test_version_and_help() -> None:
    code, out, _ = _run(["--version"], {})
    assert (code, out.strip()) == (0, f"pragmatic-arch {__version__}")
    code, out, _ = _run(["--help"], {"calc": _module(_calc)})
    assert code == 0
    assert "sla" in out
    assert "Master Software Architecture" in out


def test_missing_command_prints_help_and_exits_2() -> None:
    code, out, err = _run([], {"calc": _module(_calc)})
    assert code == 2
    assert out == ""
    assert "usage:" in err


def test_intermediate_command_without_handler_prints_its_help() -> None:
    code, _, err = _run(["sla"], {"calc": _module(_calc)})
    assert code == 2
    assert "downtime" in err


def test_usage_error_exits_2() -> None:
    code, _, err = _run(["nope"], {"calc": _module(_calc)})
    assert code == 2
    assert "invalid choice" in err


def test_missing_modules_are_skipped_silently_unless_debug() -> None:
    table: dict[str, object] = {"calc": _module(_calc)}
    code, _, err = _run(
        ["sla", "downtime", "--availability", "99"], table, modules=("missing.mod", "calc")
    )
    assert (code, err) == (0, "")
    code, _, err = _run(
        ["sla", "downtime", "--availability", "99"],
        table,
        debug=True,
        modules=("missing.mod", "calc"),
    )
    assert code == 0
    assert "skipping missing.mod" in err


def test_missing_package_of_a_feature_module_is_skipped_silently() -> None:
    package_gone = ModuleNotFoundError("No module named 'feat'", name="feat")
    table: dict[str, object] = {"calc": _module(_calc), "feat.cli": package_gone}
    code, _, err = _run(["sla", "downtime", "--availability", "99"], table)
    assert (code, err) == (0, "")


def test_missing_dependency_of_a_present_module_is_reported() -> None:
    # The feature module exists but imports a sibling that does not (yet): its commands
    # would vanish without a trace, which is how `context-map`/`board` went missing.
    dependency_gone = ModuleNotFoundError(
        "No module named 'pragmatic_arch.domain.coverage'", name="pragmatic_arch.domain.coverage"
    )
    table: dict[str, object] = {
        "calc": _module(_calc),
        "pragmatic_arch.domain.cli": dependency_gone,
    }
    code, _, err = _run(["sla", "downtime", "--availability", "99"], table)
    assert code == 0
    assert (
        "pa: warning: could not load pragmatic_arch.domain.cli (ModuleNotFoundError: "
        "No module named 'pragmatic_arch.domain.coverage')"
    ) in err
    assert "Traceback" not in err
    _, _, err = _run(["sla", "downtime", "--availability", "99"], table, debug=True)
    assert "Traceback" in err
    assert "skipping" not in err


def test_is_absent_module_only_for_the_target_or_its_packages() -> None:
    def gone(name: str | None) -> ModuleNotFoundError:
        return ModuleNotFoundError("gone", name=name)

    assert cli.is_absent_module("a.b.cli", gone("a.b.cli"))
    assert cli.is_absent_module("a.b.cli", gone("a.b"))
    assert cli.is_absent_module("a.b.cli", gone("a"))
    assert not cli.is_absent_module("a.b.cli", gone("a.b.other"))
    assert not cli.is_absent_module("a.b.cli", gone("a.bc"))
    assert not cli.is_absent_module("a.b.cli", gone(None))


def test_real_cli_registers_every_command_without_warnings() -> None:
    warnings: list[str] = []
    parser = cli.build_parser(warn=warnings.append)
    (sub,) = (a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert warnings == []
    assert {
        "sla",
        "capacity",
        "economics",
        "adr",
        "decide",
        "drivers",
        "context-map",
        "board",
        "scan",
        "review",
        "stage",
        "journey",
        "doctor",
        "hook",
    } <= set(sub.choices)


@pytest.mark.parametrize(
    "argv",
    [
        ["context-map", "--help"],
        ["context-map", "validate", "--help"],
        ["board", "--help"],
        ["board", "lint", "--help"],
        ["drivers", "--help"],
        ["adr", "--help"],
        ["capacity", "--help"],
        ["economics", "--help"],
        ["doctor", "--help"],
    ],
)
def test_real_subcommand_help_exits_zero(argv: list[str]) -> None:
    out, err = io.StringIO(), io.StringIO()
    assert cli.main(argv, stdout=out, stderr=err) == 0
    assert out.getvalue().startswith("usage: pa.py " + argv[0])
    assert "warning" not in err.getvalue()


def test_broken_modules_warn_and_show_traceback_in_debug() -> None:
    table: dict[str, object] = {"calc": _module(_calc), "broken": RuntimeError("kaboom")}
    code, _, err = _run(["sla", "downtime", "--availability", "99"], table)
    assert code == 0
    assert "could not load broken (RuntimeError: kaboom)" in err
    assert "Traceback" not in err
    _, _, err = _run(["sla", "downtime", "--availability", "99"], table, debug=True)
    assert "Traceback" in err


def test_api_mismatch_import_errors_are_surfaced() -> None:
    table: dict[str, object] = {
        "mismatch": ImportError("cannot import name 'gone' from 'pragmatic_arch.core.fs'")
    }
    code, _, err = _run(["--version"], table)
    assert code == 0
    assert "could not load mismatch (ImportError: cannot import name 'gone'" in err


def test_module_without_register_cli_or_failing_register_warns() -> None:
    def bad(sub: argparse._SubParsersAction) -> None:
        raise ValueError("bad register")

    table: dict[str, object] = {"plain": _module(None), "bad": _module(bad)}
    code, _, err = _run(["--version"], table)
    assert code == 0
    assert "plain has no register_cli()" in err
    assert "register_cli of bad failed (ValueError: bad register)" in err
    assert "Traceback" not in err
    _, _, err = _run(["--version"], table, debug=True)
    assert "Traceback" in err


def test_handler_errors_map_to_exit_codes() -> None:
    def config_error(args: argparse.Namespace, out: TextIO) -> int:
        raise ConfigError("hooks.boundary: expected one of off, warn, block", "/r/.cfg.json")

    def crash(args: argparse.Namespace, out: TextIO) -> int:
        raise RuntimeError("boom")

    def interrupted(args: argparse.Namespace, out: TextIO) -> int:
        raise KeyboardInterrupt

    def silent(args: argparse.Namespace, out: TextIO) -> None:
        return None

    table: dict[str, object] = {
        "a": _handler_module("cfg", config_error),
        "b": _handler_module("crash", crash),
        "c": _handler_module("stop", interrupted),
        "d": _handler_module("silent", silent),
    }

    code, _, err = _run(["cfg"], table)
    assert code == 2
    assert "pa: error: /r/.cfg.json: hooks.boundary" in err
    code, _, err = _run(["crash"], table)
    assert code == 2
    assert "pa: error: RuntimeError: boom" in err
    assert "Traceback" not in err
    _, _, err = _run(["crash"], table, debug=True)
    assert "Traceback" in err
    assert _run(["stop"], table)[0] == 130
    assert _run(["silent"], table)[0] == 0


@pytest.mark.parametrize(("payload", "expected"), [(3, 3), (None, 0), ("bye", 2)])
def test_handler_system_exit_is_converted(payload: object, expected: int) -> None:
    def exits(args: argparse.Namespace, out: TextIO) -> int:
        raise SystemExit(payload)

    assert _run(["exit"], {"e": _handler_module("exit", exits)})[0] == expected


def _hook_module(behaviour: str) -> types.ModuleType:
    def register(sub: argparse._SubParsersAction) -> None:
        hook = sub.add_parser("hook")
        hook.add_argument("event", choices=["pre-write", "stop"])

        def run(args: argparse.Namespace, out: TextIO) -> int:
            if behaviour == "crash":
                raise RuntimeError("hook bug")
            out.write('{"decision": "block"}\n')
            return 2

        hook.set_defaults(func=run)

    return _module(register)


def test_hook_invocations_fail_open() -> None:
    crash = {cli.HOOK_MODULE: _hook_module("crash")}
    assert _run(["hook", "pre-write"], crash, modules=None)[0:2] == (0, "")
    assert _run(["hook", "bogus-event"], crash, modules=None) == (0, "", "")
    assert _run(["hook", "pre-write"], {}, modules=None) == (0, "", "")
    code, _, err = _run(["hook", "pre-write"], crash, modules=None, debug=True)
    assert code == 0
    assert "hook bug" in err


def test_hook_intentional_block_passes_through() -> None:
    table = {cli.HOOK_MODULE: _hook_module("block")}
    code, out, _ = _run(["--format", "json", "hook", "stop"], table, modules=None)
    assert (code, out) == (2, '{"decision": "block"}\n')


def test_only_hook_module_is_imported_for_hooks() -> None:
    table: dict[str, object] = {
        cli.HOOK_MODULE: _hook_module("block"),
        "pragmatic_arch.review": RuntimeError("must not import"),
    }
    code, _, err = _run(["hook", "stop"], table, modules=None)
    assert code == 2
    assert err == ""


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["hook", "stop"], True),
        (["--format", "json", "hook"], True),
        (["--format=json", "hook"], True),
        (["review", "hook"], False),
        ([], False),
        (["--format"], False),
    ],
)
def test_is_hook_invocation(argv: list[str], expected: bool) -> None:
    assert cli.is_hook_invocation(argv) is expected


def test_output_format_and_command_name_helpers() -> None:
    args = argparse.Namespace(format=None)
    assert cli.output_format(args, "md") == "md"
    assert cli.command_name(args) == ""
    args = argparse.Namespace(format="json", _pa_command="adr new")
    assert cli.output_format(args, "md") == "json"
    assert cli.command_name(args) == "adr new"


@pytest.mark.parametrize(
    ("fmt", "views", "expected"),
    [
        ("text", {"text": "plain\n", "md": "# md\n"}, "plain\n"),
        ("md", {"text": "plain\n", "md": "# md\n"}, "# md\n"),
        (None, {"text": "plain\n", "md": "# md\n"}, "plain\n"),
        (None, {"md": "# md\n", "text": "plain\n"}, "# md\n"),
        ("md", {"text": "plain\n"}, "plain\n"),
        ("text", {"md": "# md\n"}, "# md\n"),
    ],
)
def test_emit_selects_rendering(fmt: str | None, views: dict[str, str], expected: str) -> None:
    out = io.StringIO()
    cli.emit(argparse.Namespace(format=fmt), out, {"x": 1}, views)
    assert out.getvalue() == expected


@pytest.mark.parametrize("fmt", [None, "text", "json"])
def test_emit_without_views_writes_the_json_envelope(fmt: str | None) -> None:
    out = io.StringIO()
    cli.emit(argparse.Namespace(format=fmt, _pa_command="x y"), out, {"x": 1})
    data = json.loads(out.getvalue())
    assert (data["command"], data["result"]) == ("x y", {"x": 1})


def test_main_with_real_modules_reports_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--version"]) == 0
    assert __version__ in capsys.readouterr().out


@pytest.mark.parametrize(
    ("value", "expected"), [("1", True), ("true", True), ("0", False), ("", False)]
)
def test_debug_flag_parsing(value: str, expected: bool) -> None:
    assert cli.debug_enabled({"PRAGMATIC_ARCH_DEBUG": value}) is expected


def test_hidden_now_flag_is_accepted_anywhere_and_not_shown() -> None:
    seen: list[object] = []

    def handler(args: argparse.Namespace, out: TextIO) -> int:
        seen.append(args.now)
        return 0

    table = {"x": _handler_module("when", handler)}
    assert _run(["--now", "2026-01-01T00:00:00Z", "when"], table)[0] == 0
    assert _run(["when", "--now", "1767225600"], table)[0] == 0
    assert _run(["when"], table)[0] == 0
    assert seen == ["2026-01-01T00:00:00Z", "1767225600", None]
    _, out, _ = _run(["--help"], table)
    assert "--now" not in out


def test_main_reconfigures_real_streams_to_utf8() -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")

    def handler(args: argparse.Namespace, out: TextIO) -> int:
        out.write("arrow \u2192 ok\n")
        return 0

    code = cli.main(
        ["arrow"],
        stdout=stream,
        stderr=io.StringIO(),
        import_module=lambda _name: _handler_module("arrow", handler),
        modules=("m",),
    )
    stream.flush()
    assert code == 0
    assert raw.getvalue().decode("utf-8") == "arrow \u2192 ok\n"
