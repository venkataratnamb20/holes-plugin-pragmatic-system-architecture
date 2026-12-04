"""Unit tests for pragmatic_arch.core.gitio (parsing through injected runners)."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from pragmatic_arch.core import gitio
from pragmatic_arch.core.gitio import (
    FIELD_SEP,
    RECORD_SEP,
    Commit,
    FileChange,
    GitError,
    Ref,
    branches,
    format_log,
    format_refs,
    is_repo,
    log,
    ls_files,
    make_runner,
    merge_commits,
    parse_log,
    parse_numstat_path,
    parse_refs,
    tags,
)

R, F = RECORD_SEP, FIELD_SEP


def _header(sha: str, parents: str = "", subject: str = "feat: x", ts: str = "1700000000") -> str:
    return f"{R}{sha}{F}Ada Lovelace{F}ada@example.invalid{F}{ts}{F}{parents}{F}{subject}\n"


def test_parse_log_reads_commits_numstat_binary_and_renames() -> None:
    out = (
        _header("a" * 40, "b" * 40, "feat: add | pipes, tabs\tand => arrows")
        + "\n3\t1\tsrc/app.py\n-\t-\tassets/logo.png\n2\t0\tsrc/{old => new}/mod.py\n"
        + _header("b" * 40, "", "chore: init")
        + "\n10\t0\tREADME.md\n"
    )
    first, second = parse_log(out)
    assert first.sha == "a" * 40
    assert first.author == "Ada Lovelace"
    assert first.email == "ada@example.invalid"
    assert first.timestamp == 1700000000
    assert first.parents == ("b" * 40,)
    assert first.subject == "feat: add | pipes, tabs\tand => arrows"
    assert first.files == (
        FileChange("src/app.py", 3, 1),
        FileChange("assets/logo.png", None, None),
        FileChange("src/new/mod.py", 2, 0, old_path="src/old/mod.py"),
    )
    assert second.parents == ()
    assert second.files == (FileChange("README.md", 10, 0),)


def test_parse_log_handles_merge_commit_without_numstat() -> None:
    (commit,) = parse_log(_header("c" * 40, "a" * 40 + " " + "b" * 40, "Merge branch 'x'"))
    assert commit.parents == ("a" * 40, "b" * 40)
    assert commit.files == ()


def test_parse_log_skips_malformed_records_and_lines() -> None:
    out = (
        f"{R}garbage-without-fields\n"
        + _header("d" * 40, ts="not-a-number")
        + _header("e" * 40)
        + "\nnot a numstat line\nx\ty\tbad.py\n1\t2\tok.py\n"
    )
    (commit,) = parse_log(out)
    assert commit.sha == "e" * 40
    assert commit.files == (FileChange("ok.py", 1, 2),)


def test_parse_log_keeps_subject_containing_field_separator() -> None:
    (commit,) = parse_log(_header("f" * 40, subject=f"weird{F}subject"))
    assert commit.subject == f"weird{F}subject"


def test_parse_log_empty_output() -> None:
    assert parse_log("") == ()
    assert parse_log("\n") == ()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("src/app.py", ("src/app.py", None)),
        ("src/{old => new}/mod.py", ("src/new/mod.py", "src/old/mod.py")),
        ("src/{ => sub}/a.py", ("src/sub/a.py", "src/a.py")),
        ("src/{sub => }/a.py", ("src/a.py", "src/sub/a.py")),
        ("{a => b}/x.py", ("b/x.py", "a/x.py")),
        ("old.py => new.py", ("new.py", "old.py")),
        ('"src/sp ace\\tx.py"', ("src/sp ace\tx.py", None)),
        ('"caf\\303\\251.py"', ("café.py", None)),
        ('"a\\"b\\\\c.py"', ('a"b\\c.py', None)),
        ('"unterminated', ('"unterminated', None)),
    ],
)
def test_parse_numstat_path(raw: str, expected: tuple[str, str | None]) -> None:
    assert parse_numstat_path(raw) == expected


def test_format_log_round_trips() -> None:
    commits = (
        Commit(
            "a" * 40,
            "Ada",
            "ada@x",
            1,
            "s1",
            ("b" * 40,),
            (FileChange("x.py", 1, 2), FileChange("y.bin", None, None)),
        ),
        Commit("b" * 40, "Bob", "bob@x", 2, "s2", (), ()),
    )
    assert parse_log(format_log(commits)) == commits


def test_format_log_round_trips_renames() -> None:
    commit = Commit("a" * 40, "Ada", "a@x", 1, "s", (), (FileChange("n/x.py", 1, 1, "o/x.py"),))
    assert parse_log(format_log([commit])) == (commit,)


def test_log_builds_safe_arguments(fake_git) -> None:
    run = fake_git({"log": ""})
    assert log(run, max_commits=10, since_epoch=1700000000, paths=["src", "lib"]) == ()
    (args,) = run.calls
    assert args[0] == "log"
    assert "--max-count=10" in args
    assert "--numstat" in args
    assert "--since=2023-11-14 22:13:20 +0000" in args
    assert args[-3:] == ("--", "src", "lib")


def test_log_without_optional_arguments(fake_git) -> None:
    run = fake_git({"log": _header("a" * 40) + "\n1\t1\ta.py\n"})
    (commit,) = log(run)
    assert commit.files == (FileChange("a.py", 1, 1),)
    (args,) = run.calls
    assert "--" not in args
    assert not any(a.startswith("--since") for a in args)


def test_log_propagates_git_errors(fake_git) -> None:
    with pytest.raises(GitError):
        log(fake_git({}))


def test_is_repo(fake_git) -> None:
    assert is_repo(fake_git({"rev-parse": "true\n"}))
    assert not is_repo(fake_git({"rev-parse": "false\n"}))
    assert not is_repo(fake_git({}))


def test_parse_refs_peels_annotated_tags_and_skips_symrefs() -> None:
    out = (
        f"v1.0{F}{'1' * 40}{F}{'2' * 40}{F}1700000000{F}\n"
        f"v0.9{F}{'3' * 40}{F}{F}1600000000{F}\n"
        f"origin{F}{'4' * 40}{F}{F}1600000000{F}refs/remotes/origin/main\n"
        f"broken line\n"
        f"bad-ts{F}{'5' * 40}{F}{F}soon{F}\n"
        "\n"
    )
    assert parse_refs(out) == (
        Ref("v1.0", "2" * 40, 1700000000),
        Ref("v0.9", "3" * 40, 1600000000),
    )


def test_format_refs_round_trips() -> None:
    refs = (Ref("main", "a" * 40, 5), Ref("feature/x", "b" * 40, 6))
    assert parse_refs(format_refs(refs)) == refs


def test_tags_and_branches_query_the_right_namespaces(fake_git) -> None:
    line = f"main{F}{'a' * 40}{F}{F}7{F}\n"
    run = fake_git({"for-each-ref": line})
    assert tags(run) == (Ref("main", "a" * 40, 7),)
    assert branches(run) == (Ref("main", "a" * 40, 7),)
    assert branches(run, remote=True) == (Ref("main", "a" * 40, 7),)
    assert [c[-1] for c in run.calls] == ["refs/tags", "refs/heads", "refs/remotes"]


def test_merge_commits_filters_by_parent_count() -> None:
    plain = Commit("a", "A", "a@x", 1, "s", ("p",), ())
    merge = Commit("b", "B", "b@x", 2, "m", ("p", "q"), ())
    assert merge_commits([plain, merge]) == (merge,)


class _Completed:
    def __init__(self, returncode: int, stdout: bytes, stderr: bytes = b"") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_make_runner_invokes_git_without_shell(tmp_path: Path) -> None:
    seen: dict[str, object] = {}

    def spawn(argv: Sequence[str], **kwargs: object) -> _Completed:
        seen["argv"] = list(argv)
        seen.update(kwargs)
        return _Completed(0, "ok é\n".encode())

    run = make_runner(tmp_path, timeout_s=3.0, spawn=spawn, git="/usr/bin/git")
    assert run(["git", "status"]) == "ok é\n"
    argv = seen["argv"]
    assert isinstance(argv, list)
    assert argv[:3] == ["/usr/bin/git", "-C", str(tmp_path)]
    assert argv[-1] == "status"
    assert argv.count("status") == 1
    assert "git" not in argv[1:]
    assert seen["timeout"] == 3.0
    assert seen.get("shell") is None
    env = seen["env"]
    assert isinstance(env, dict)
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_OPTIONAL_LOCKS"] == "0"
    for setting in ("core.fsmonitor=", "core.hooksPath=/dev/null", "core.quotepath=off"):
        assert argv[argv.index(setting) - 1] == "-c"
    assert seen["stdin"] == subprocess.DEVNULL
    assert "creationflags" not in seen


def test_make_runner_hides_console_windows_on_windows(tmp_path: Path) -> None:
    seen: dict[str, object] = {}

    def spawn(argv: Sequence[str], **kwargs: object) -> _Completed:
        seen.update(kwargs)
        return _Completed(0, b"")

    make_runner(tmp_path, spawn=spawn, is_windows=True, git="C:/Git/cmd/git.exe")(["status"])
    assert seen["creationflags"] == 0x08000000


def test_ls_files_splits_nul_separated_output(fake_git) -> None:
    run = fake_git({"ls-files": "a.py\0dir/with space.py\0a.py\0new\nline.txt\0"})
    assert ls_files(run) == ("a.py", "dir/with space.py", "new\nline.txt")
    assert run.calls == [("ls-files", "-z", "-co", "--exclude-standard")]


@pytest.mark.parametrize(
    ("behaviour", "fragment"),
    [
        (FileNotFoundError("git"), "not installed"),
        (subprocess.TimeoutExpired("git", 1.0), "timed out"),
        (PermissionError("denied"), "could not run"),
        (_Completed(128, b"", b"fatal: not a git repository"), "not a git repository"),
    ],
)
def test_make_runner_raises_git_error(tmp_path: Path, behaviour: object, fragment: str) -> None:
    def spawn(argv: Sequence[str], **kwargs: object) -> object:
        if isinstance(behaviour, BaseException):
            raise behaviour
        return behaviour

    run = make_runner(tmp_path, spawn=spawn, git="/usr/bin/git")
    with pytest.raises(GitError, match=fragment):
        run(["log"])


def test_module_exports_runner_alias() -> None:
    assert gitio.GitRunner is not None


def test_make_runner_scrubs_repository_redirecting_git_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hostile = {
        "GIT_DIR": "/elsewhere/.git",
        "GIT_WORK_TREE": "/elsewhere",
        "GIT_INDEX_FILE": "/elsewhere/index",
        "GIT_COMMON_DIR": "/elsewhere/.git",
        "GIT_OBJECT_DIRECTORY": "/elsewhere/objects",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": "/elsewhere/alt",
    }
    for key, value in hostile.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "kept")
    seen: dict[str, object] = {}

    def spawn(argv: Sequence[str], **kwargs: object) -> _Completed:
        seen.update(kwargs)
        return _Completed(0, b"")

    make_runner(tmp_path, spawn=spawn, git="/usr/bin/git")(["status"])
    env = seen["env"]
    assert isinstance(env, dict)
    assert not set(hostile) & set(env)
    assert env["GIT_AUTHOR_NAME"] == "kept"


def test_find_git_ignores_relative_and_working_directory_path_entries(tmp_path: Path) -> None:
    import os

    planted = tmp_path / "repo"
    real = tmp_path / "bin"
    checked: list[str] = []

    def which(candidate: str) -> str | None:
        checked.append(candidate)
        return candidate if candidate.startswith(str(real)) else None

    path_env = os.pathsep.join([".", "", "relative/bin", str(planted), str(real)])
    found = gitio.find_git(path_env, avoid=(str(planted),), which=which)
    assert found == str(real / "git")
    assert all(c.startswith(str(real)) for c in checked)
    assert gitio.find_git(".", which=which) is None
    windows = gitio.find_git(str(real), which=which, is_windows=True)
    assert windows == str(real / "git.exe")


def test_make_runner_without_git_on_path_raises_git_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "")
    run = make_runner(tmp_path, spawn=lambda *_a, **_k: _Completed(0, b""))
    with pytest.raises(GitError, match="not installed"):
        run(["status"])


def test_make_runner_survives_a_deleted_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def gone() -> Path:
        raise FileNotFoundError("cwd removed")

    monkeypatch.setattr(gitio.Path, "cwd", staticmethod(gone))
    seen: dict[str, object] = {}

    def spawn(argv: Sequence[str], **kwargs: object) -> _Completed:
        seen["argv"] = list(argv)
        return _Completed(0, b"")

    make_runner(tmp_path, spawn=spawn)(["status"])
    argv = seen["argv"]
    assert isinstance(argv, list)
    assert gitio.os.path.isabs(argv[0])


def test_log_asks_for_nul_separated_numstat(fake_git) -> None:
    run = fake_git({"log": ""})
    log(run)
    assert "-z" in run.calls[0]


def test_parse_log_z_never_reads_arrows_in_file_names_as_renames() -> None:
    out = (
        f"{R}{'a' * 40}{F}Ada{F}a@x{F}1{F}{F}second\0\n"
        "0\t0\t\0src/x => y.py\0src/z.py\0"
        f"{R}{'b' * 40}{F}Ada{F}a@x{F}1{F}{F}first: a => b\0\n"
        "1\t0\tsrc/x => y.py\0" + "2\t0\ttab\tname.py\0-\t-\tlogo.png\0bad\0x\ty\tz.py\0"
        f"{R}{'c' * 40}{F}Ada{F}a@x{F}1{F}{'a' * 40} {'b' * 40}{F}merge\0"
        f"{R}{'d' * 40}{F}Ada{F}a@x{F}1{F}{F}cut\0\n3\t1\t\0only-old.py\0"
    )
    second, first, merge, cut = parse_log(out)
    assert second.files == (FileChange("src/z.py", 0, 0, "src/x => y.py"),)
    assert first.subject == "first: a => b"
    assert first.files == (
        FileChange("src/x => y.py", 1, 0),
        FileChange("tab\tname.py", 2, 0),
        FileChange("logo.png", None, None),
    )
    assert merge.parents == ("a" * 40, "b" * 40)
    assert merge.files == ()
    assert cut.files == ()


def test_format_log_renders_the_nul_separated_form() -> None:
    commit = Commit("a" * 40, "Ada", "a@x", 1, "s", (), (FileChange("x => y.py", 1, 1),))
    assert "\0" in format_log([commit])
    assert parse_log(format_log([commit])) == (commit,)


def test_real_git_log_with_arrow_file_names(git_repo) -> None:
    root = git_repo({"src/x => y.py": "a\n"})
    (commit,) = log(make_runner(root))
    assert commit.files == (FileChange("src/x => y.py", 1, 0),)
