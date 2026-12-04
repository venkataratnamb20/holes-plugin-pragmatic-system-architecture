"""Integration tests: ``pa adr ...`` through ``cli.main`` on tmp repositories."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pragmatic_arch import cli

MakeRepo = Callable[..., Path]
NOW = "2026-01-15T12:00:00Z"
ADL = "architecture-decision-log"

FILLED = """\
# {n}. {title}

Date: 2026-01-{day:02d}

Drivers: QA-1

## Problem

A real force.

## Decision

We decided.

## Consequences

### Pros

- Simple.

### Cons

- Some cost.

## Considered alternatives

- Something else - rejected.
"""


def run(root: Path, *argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [*argv, "--path", str(root)] if argv and argv[0] == "adr" and len(argv) > 1 else list(argv),
        stdout=out,
        stderr=err,
        modules=("pragmatic_arch.adr.cli",),
    )
    return code, out.getvalue(), err.getvalue()


def payload(text: str) -> Any:
    data = json.loads(text)
    assert data["tool"] == "pragmatic-arch"
    assert data["schema_version"] == 1
    return data["result"]


def filled(n: int, title: str, day: int = 1) -> str:
    return FILLED.format(n=n, title=title, day=day)


# --- init / new / supersede -------------------------------------------------------------------


def test_init_is_idempotent(tmp_path: Path) -> None:
    code, out, _ = run(tmp_path, "adr", "init", "--now", NOW)
    assert code == 0
    assert out == f"Created {ADL}/0001-record-architecture-decisions.md\n"
    text = (tmp_path / ADL / "0001-record-architecture-decisions.md").read_text(encoding="utf-8")
    assert text.startswith("# 1. Record architecture decisions\n\nDate: 2026-01-15\n")
    code, out, _ = run(tmp_path, "adr", "init", "--now", NOW)
    assert (code, out) == (0, f"Decision log {ADL} already has 1 record(s); nothing to do.\n")
    code, out, _ = run(tmp_path, "adr", "init", "--format", "json")
    result = payload(out)
    assert result["created"] == []
    assert result["records"] == 1
    assert result["number"] is None
    assert run(tmp_path, "adr", "lint")[0] == 0


@pytest.mark.parametrize(
    ("args", "ext"),
    [(("--record-format", "adoc"), "adoc"), (("--format", "txt"), "txt"), ((), "md")],
)
def test_init_record_format(tmp_path: Path, args: tuple[str, ...], ext: str) -> None:
    assert run(tmp_path, "adr", "init", *args, "--now", NOW)[0] == 0
    assert (tmp_path / ADL / f"0001-record-architecture-decisions.{ext}").is_file()
    assert run(tmp_path, "adr", "lint")[0] == 0


def test_new_starts_the_log_and_numbers_records(tmp_path: Path) -> None:
    code, out, _ = run(tmp_path, "adr", "new", "Use Postgres", "--drivers", "qa-1,FR-2",
                       "--now", NOW)  # fmt: skip
    assert code == 0
    assert out.splitlines() == [
        f"Created {ADL}/0001-record-architecture-decisions.md",
        f"Created {ADL}/0002-use-postgres.md",
    ]
    text = (tmp_path / ADL / "0002-use-postgres.md").read_text(encoding="utf-8")
    assert "Drivers: QA-1, FR-2" in text
    assert "Date: 2026-01-15" in text
    code, out, _ = run(tmp_path, "adr", "new", "Use Redis cache", "--format", "json",
                       "--now", NOW)  # fmt: skip
    result = payload(out)
    assert result["created"] == [f"{ADL}/0003-use-redis-cache.md"]
    assert (result["number"], result["title"], result["records"]) == (3, "Use Redis cache", 3)


def test_new_follows_the_logs_dominant_format(make_repo: MakeRepo) -> None:
    root = make_repo({f"{ADL}/0001-a.adoc": filled(1, "A"), f"{ADL}/0002-b.adoc": filled(2, "B")})
    assert run(root, "adr", "new", "C", "--now", NOW)[0] == 0
    assert (root / ADL / "0003-c.adoc").read_text(encoding="utf-8").startswith("= 3. C\n")


def test_new_errors_are_usage_errors(tmp_path: Path) -> None:
    code, _, err = run(tmp_path, "adr", "new", "X", "--supersedes", "4", "--now", NOW)
    assert code == 2
    assert "ADR-0004" in err
    code, _, err = run(tmp_path, "adr", "new", "X", "--drivers", "perf", "--now", NOW)
    assert code == 2
    assert "--drivers" in err
    code, _, err = run(tmp_path, "adr", "new", " ", "--now", NOW)
    assert code == 2
    assert "title" in err
    assert not (tmp_path / ADL).exists()


def test_supersede_creates_a_linked_record_and_never_edits_the_old_one(tmp_path: Path) -> None:
    run(tmp_path, "adr", "new", "Use MySQL", "--now", NOW)
    old = (tmp_path / ADL / "0002-use-mysql.md").read_bytes()
    code, out, _ = run(tmp_path, "adr", "supersede", "ADR-0002", "Use Postgres", "--now", NOW)
    assert code == 0
    assert out == f"Created {ADL}/0003-use-postgres.md\n"
    new = (tmp_path / ADL / "0003-use-postgres.md").read_text(encoding="utf-8")
    assert "Supersedes: [ADR-0002](0002-use-mysql.md)" in new
    assert (tmp_path / ADL / "0002-use-mysql.md").read_bytes() == old
    code, out, _ = run(tmp_path, "adr", "list")
    assert "0002  2026-01-15  Use MySQL  (superseded by 0003)" in out


@pytest.mark.parametrize("number", ["2,3", "x", "9"])
def test_supersede_rejects_bad_numbers(tmp_path: Path, number: str) -> None:
    run(tmp_path, "adr", "new", "A", "--now", NOW)
    run(tmp_path, "adr", "new", "B", "--now", NOW)
    assert run(tmp_path, "adr", "supersede", number, "C", "--now", NOW)[0] == 2


def test_clock_from_environment_and_real_local_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRAGMATIC_ARCH_NOW", "2025-12-31T10:00:00Z")
    run(tmp_path, "adr", "init")
    assert "Date: 2025-12-31" in next((tmp_path / ADL).iterdir()).read_text(encoding="utf-8")
    monkeypatch.delenv("PRAGMATIC_ARCH_NOW")
    run(tmp_path, "adr", "new", "X")
    text = (tmp_path / ADL / "0002-x.md").read_text(encoding="utf-8")
    assert re.search(r"^Date: \d{4}-\d{2}-\d{2}$", text, re.M)


# --- directory resolution --------------------------------------------------------------------


def test_directory_resolution(make_repo: MakeRepo) -> None:
    root = make_repo({"docs/adr/0001-a.md": filled(1, "A"), ".pragmatic-arch.json": "{}"})
    assert payload(run(root, "adr", "list", "--format", "json")[1])["dir"] == "docs/adr"
    (root / ".pragmatic-arch.json").write_text('{"adr_dir": "decisions"}', encoding="utf-8")
    assert payload(run(root, "adr", "list", "--format", "json")[1])["dir"] == "decisions"
    result = payload(run(root, "adr", "list", "--dir", "docs/adr", "--format", "json")[1])
    assert result["dir"] == "docs/adr"
    assert result["exists"] is True


def test_bad_root_and_bad_config_exit_2(make_repo: MakeRepo, tmp_path: Path) -> None:
    assert run(tmp_path / "missing", "adr", "list")[0] == 2
    root = make_repo({".pragmatic-arch.json": "{not json"})
    assert run(root, "adr", "lint")[0] == 2


def test_adr_without_subcommand_prints_help(tmp_path: Path) -> None:
    code, _, err = run(tmp_path, "adr")
    assert code == 2
    assert "init" in err


def test_log_at_the_repository_root(make_repo: MakeRepo) -> None:
    root = make_repo({"0001-a.md": filled(1, "A")})
    code, out, _ = run(root, "adr", "lint", "--dir", ".")
    assert code == 0
    assert "in .:" in out


# --- lint --------------------------------------------------------------------------------------


def test_lint_missing_log_fails(tmp_path: Path) -> None:
    code, out, _ = run(tmp_path, "adr", "lint")
    assert code == 1
    assert "ADR-NO-LOG" in out


def test_lint_reports_errors_and_warnings_in_all_formats(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            f"{ADL}/0001-a.md": filled(1, "A"),
            f"{ADL}/0002-b.md": "# 2. B\n\n## Decision\n\nGo.\n",
            f"{ADL}/0004-d.md": filled(4, "D", day=3),
        }
    )
    code, out, _ = run(root, "adr", "lint")
    assert code == 1
    assert "ADR-DATE-MISSING" in out
    assert "ADR-NUMBER-GAP" in out
    assert out.splitlines()[-1].startswith(f"Checked 3 record(s) in {ADL}: ")
    code, md, _ = run(root, "adr", "lint", "--format", "md")
    assert code == 1
    assert md.startswith("## ADR lint\n")
    assert "`ADR-SECTION-MISSING`" in md
    code, js, _ = run(root, "adr", "lint", "--format", "json")
    result = payload(js)
    assert result["errors"] >= 3
    assert result["records"] == 3
    assert {f["rule_id"] for f in result["findings"]} >= {"ADR-NUMBER-GAP"}


def test_lint_clean_log_passes_and_strict_book_tightens_naming(make_repo: MakeRepo) -> None:
    root = make_repo(
        {f"{ADL}/0001-a.md": filled(1, "A"), f"{ADL}/0002-Use_B.md": filled(2, "B", day=2)}
    )
    code, out, _ = run(root, "adr", "lint")
    assert code == 0
    assert "ADR-FILENAME" in out
    assert "0 error(s), 1 warning(s)" in out
    code, out, _ = run(root, "adr", "lint", "--strict-book")
    assert code == 1
    assert "MEDIUM  ADR-FILENAME" in out


def test_lint_suppressions_inline_disabled_and_baseline(make_repo: MakeRepo) -> None:
    no_alternatives = filled(1, "A").split("## Considered alternatives")[0]
    root = make_repo(
        {
            f"{ADL}/0001-a.md": "<!-- pa-ignore[ADR-NO-ALTERNATIVES]: legacy -->\n"
            + no_alternatives,
            f"{ADL}/0002-b.md": filled(2, "B").replace("Drivers: QA-1", ""),
            ".pragmatic-arch.json": '{"disabled_rules": ["ADR-NO-DRIVER-REF"]}',
        }
    )
    code, out, _ = run(root, "adr", "lint", "--format", "json")
    result = payload(out)
    assert code == 0
    assert result["findings"] == []
    assert result["suppressed"] == {"disabled": 1, "inline": 1}
    code, out, _ = run(root, "adr", "lint")
    assert "2 suppressed" in out


def test_lint_unknown_drivers_from_the_register(make_repo: MakeRepo) -> None:
    register = '```pragmatic-arch drivers\n{"drivers": [{"id": "QA-1"}]}\n```\n'
    root = make_repo(
        {
            f"{ADL}/0001-a.md": filled(1, "A").replace("QA-1", "QA-1, FR-7"),
            "docs/architecture/drivers.md": register,
        }
    )
    code, out, _ = run(root, "adr", "lint")
    assert code == 0
    assert "ADR-UNKNOWN-DRIVER" in out
    assert "FR-7" in out
    assert "ADR-UNKNOWN-DRIVER" not in run(root, "adr", "lint", "--strict-book")[1]


def _git(root: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Ada",
        "GIT_AUTHOR_EMAIL": "ada@example.invalid",
        "GIT_COMMITTER_NAME": "Ada",
        "GIT_COMMITTER_EMAIL": "ada@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)


def test_lint_git_immutability_with_real_git(git_repo: Callable[..., Path]) -> None:
    root = git_repo(
        {
            f"{ADL}/0001-a.md": filled(1, "A"),
            f"{ADL}/0002-b.md": filled(2, "B"),
            f"{ADL}/0003-c.md": filled(3, "C"),
        }
    )
    assert run(root, "adr", "lint", "--git-immutability")[0] == 0
    a = root / ADL / "0001-a.md"
    a.write_text(a.read_text(encoding="utf-8").replace("We decided.", "We decidde."), "utf-8")
    b = root / ADL / "0002-b.md"
    b.write_text(
        b.read_text(encoding="utf-8").replace(
            "We decided.", "We decided to run everything on Kafka and Kubernetes."
        ),
        "utf-8",
    )
    _git(root, "mv", f"{ADL}/0003-c.md", f"{ADL}/0003-renamed.md")
    _git(root, "-c", "commit.gpgsign=false", "commit", "-q", "-am", "edit records")
    (root / ADL / "0004-d.md").write_text(filled(4, "D"), encoding="utf-8")
    code, out, _ = run(root, "adr", "lint", "--git-immutability", "--format", "json")
    result = payload(out)
    edited = [f["location"]["path"] for f in result["findings"] if f["rule_id"] == "ADR-EDITED"]
    assert code == 1
    assert edited == [f"{ADL}/0002-b.md"]
    assert result["notes"] == []
    assert run(root, "adr", "lint")[0] == 0


def test_lint_git_immutability_outside_git(make_repo: MakeRepo) -> None:
    root = make_repo({f"{ADL}/0001-a.md": filled(1, "A")})
    code, out, _ = run(root, "adr", "lint", "--git-immutability")
    assert code == 0
    assert "note: git immutability check skipped" in out
    assert "- git immutability" in run(root, "adr", "lint", "--git-immutability",
                                       "--format", "md")[1]  # fmt: skip
    assert run(root.parent / "empty-root", "adr", "lint")[0] == 2


# --- index / list --------------------------------------------------------------------------------


def test_index_requires_a_log(tmp_path: Path) -> None:
    code, _, err = run(tmp_path, "adr", "index")
    assert code == 2
    assert "pa adr init" in err


def test_index_writes_and_preserves_handwritten_text(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            f"{ADL}/0001-a.md": filled(1, "A"),
            f"{ADL}/README.md": "# Our decisions\n\nAsk Ada first.\n",
        }
    )
    code, out, _ = run(root, "adr", "index")
    assert (code, out) == (0, f"Updated {ADL}/README.md (1 record(s))\n")
    readme = (root / ADL / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# Our decisions\n\nAsk Ada first.\n")
    assert "[A](0001-a.md)" in readme
    code, out, _ = run(root, "adr", "index", "--format", "json")
    assert payload(out) == {"path": f"{ADL}/README.md", "records": 1, "changed": False}
    assert run(root, "adr", "index")[1].startswith("Index already up to date:")


def test_index_refuses_broken_markers(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            f"{ADL}/0001-a.md": filled(1, "A"),
            f"{ADL}/README.md": "<!-- pragmatic-arch:adr-index:begin -->\nold\n",
        }
    )
    assert run(root, "adr", "index")[0] == 2


def test_list_formats(make_repo: MakeRepo, tmp_path: Path) -> None:
    root = make_repo({f"{ADL}/0001-a.md": filled(1, "A")})
    assert run(root, "adr", "list")[1] == "0001  2026-01-01  A\n"
    assert run(root, "adr", "list", "--format", "md")[1].startswith("| # | Title |")
    result = payload(run(root, "adr", "list", "--format", "json")[1])
    assert result["records"][0]["file"] == "0001-a.md"
    empty = tmp_path / "empty"
    empty.mkdir()
    code, out, _ = run(empty, "adr", "list")
    assert (code, out) == (0, "No records.\n")


def test_help_texts_exist() -> None:
    for command in ("init", "new", "supersede", "lint", "index", "list"):
        out = io.StringIO()
        code = cli.main(["adr", command, "--help"], stdout=out, stderr=io.StringIO(),
                        modules=("pragmatic_arch.adr.cli",))  # fmt: skip
        assert code == 0
        assert "--dir" in out.getvalue()


def test_adr_new_never_writes_outside_the_repository(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".pragmatic-arch.json").write_text('{"adr_dir": "../escaped"}', encoding="utf-8")
    code, _, err = run(root, "adr", "new", "Use X", "--now", NOW)
    assert code == 2
    assert "adr_dir: must be a relative path inside the repository" in err
    assert not (tmp_path / "escaped").exists()
    (root / ".pragmatic-arch.json").unlink()
    code, _, err = run(root, "adr", "new", "Use X", "--dir", "../escaped", "--now", NOW)
    assert code == 2
    assert not (tmp_path / "escaped").exists()
