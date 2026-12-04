"""Unit tests for pragmatic_arch.core.fs."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.core import fs
from pragmatic_arch.core.fs import (
    DEFAULT_IGNORED_DIRS,
    LANGUAGES,
    MAX_FILE_BYTES,
    DiskSource,
    MemorySource,
    RepoSnapshot,
    SourceFile,
    detect_language,
    rel_posix,
    snapshot,
    snapshot_from_texts,
)

MakeRepo = Callable[..., Path]


@pytest.mark.parametrize(
    ("path", "language"),
    [
        ("a.py", "python"),
        ("stubs/x.pyi", "python"),
        ("web/App.tsx", "typescript"),
        ("lib/x.mts", "typescript"),
        ("x.js", "javascript"),
        ("x.cjs", "javascript"),
        ("Main.java", "java"),
        ("build.gradle.kts", "kotlin"),
        ("Program.cs", "csharp"),
        ("main.go", "go"),
        ("Gemfile", "ruby"),
        ("app.rb", "ruby"),
        ("index.php", "php"),
        ("db/V1__init.SQL", "sql"),
        (".github/workflows/ci.yml", "yaml"),
        ("compose.yaml", "yaml"),
        ("package.json", "json"),
        ("pyproject.toml", "toml"),
        ("pom.xml", "xml"),
        ("Api.csproj", "xml"),
        ("main.tf", "hcl"),
        ("Dockerfile", "dockerfile"),
        ("services/api/Dockerfile.prod", "dockerfile"),
        ("dockerfile-dev", "dockerfile"),
        ("api.Dockerfile", "dockerfile"),
        ("Containerfile", "dockerfile"),
        ("Dockerfile.md", "markdown"),
        ("README.md", "markdown"),
        ("deploy.sh", "shell"),
        ("C:\\repo\\src\\app.py", "python"),
        ("Makefile", "other"),
        (".env", "other"),
        ("noext", "other"),
        ("", "other"),
    ],
)
def test_detect_language(path: str, language: str) -> None:
    assert detect_language(path) == language
    assert language in LANGUAGES


def test_default_ignored_dirs_include_spec_entries() -> None:
    spec = {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        "dist",
        "build",
        "out",
        "target",
        "bin",
        "obj",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        "coverage",
        "vendor",
        ".gradle",
        ".idea",
        ".next",
    }
    assert spec <= DEFAULT_IGNORED_DIRS


def test_snapshot_lists_sorted_posix_files_with_languages(make_repo: MakeRepo) -> None:
    root = make_repo({"src/b.py": "x = 1\n", "src/a.ts": "let a;\n", "README.md": "# hi\n"})
    snap = snapshot(root)
    assert [f.path for f in snap.files] == ["README.md", "src/a.ts", "src/b.py"]
    assert snap.files[2] == SourceFile("src/b.py", "python", 6)
    assert snap.truncated is False
    assert snap.errors == ()


def test_snapshot_prunes_default_and_configured_ignores(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "node_modules/x/index.js": "x",
            "deep/a/.git/config": "x",
            "legacy/old.py": "x",
            "src/app.min.js": "x",
            "src/app.py": "x",
        }
    )
    snap = snapshot(root, ignore_globs=["legacy/**", "*.min.js"])
    assert [f.path for f in snap.files] == ["src/app.py"]


def test_snapshot_skips_binaries_large_files_and_symlinks(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "logo.png": b"\x89PNG\r\n",
            "data.bin": b"abc\x00def",
            "notes.txt": "plain",
            "big.txt": "a" * (MAX_FILE_BYTES + 1),
            "utf16.txt": "hi".encode("utf-16"),
            "src/app.py": "x",
        }
    )
    (root / "link-dir").symlink_to(root / "src")
    (root / "link.txt").symlink_to(root / "notes.txt")
    snap = snapshot(root)
    assert [f.path for f in snap.files] == ["notes.txt", "src/app.py", "utf16.txt"]


def test_snapshot_truncates_deterministically(make_repo: MakeRepo) -> None:
    root = make_repo({f"d{i}/f{j}.py": "x" for i in range(3) for j in range(3)})
    first = snapshot(root, max_files=4)
    second = snapshot(root, max_files=4)
    assert first.truncated is True
    assert len(first.files) == 4
    assert first.files == second.files
    exact = snapshot(root, max_files=9)
    assert exact.truncated is False
    assert len(exact.files) == 9


def test_snapshot_of_missing_root_records_error(tmp_path: Path) -> None:
    snap = snapshot(tmp_path / "missing")
    assert snap.files == ()
    assert len(snap.errors) == 1


def test_read_is_lazy_cached_and_safe(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "a.py": "\ufeffx = 1\r\n",
            "bin.dat": b"\x00\x01",
            "w.txt": "caf\u00e9".encode("utf-16"),
            "bad.txt": b"ok \xff\n",
        }
    )
    snap = snapshot(root)
    assert snap.read("a.py") == "x = 1\r\n"
    (root / "a.py").write_text("changed", encoding="utf-8")
    assert snap.read("./a.py") == "x = 1\r\n"
    assert snap.read("bin.dat") == ""
    assert snap.read("w.txt") == "caf\u00e9"
    assert snap.read("bad.txt") == "ok \ufffd\n"
    assert snap.read("missing.py") == ""
    assert snap.read("../outside.py") == ""
    assert snap.read("/etc/passwd") == ""


def test_read_rejects_oversized_unlisted_files(make_repo: MakeRepo) -> None:
    root = make_repo({"big.txt": "a" * (MAX_FILE_BYTES + 1)})
    assert snapshot(root).read("big.txt") == ""


def test_read_cache_evicts_least_recently_used(make_repo: MakeRepo) -> None:
    root = make_repo({"a.txt": "aaaaaa", "b.txt": "bbbbbb"})
    snap = snapshot(root, cache_bytes=10, git=None)
    assert snap.read("a.txt") == "aaaaaa"
    assert snap.read("b.txt") == "bbbbbb"
    (root / "a.txt").write_text("AAAAAA", encoding="utf-8")
    assert snap.read("a.txt") == "AAAAAA"


def test_by_language_glob_and_lookup(make_repo: MakeRepo) -> None:
    root = make_repo({"src/a.py": "", "src/b.ts": "", "tests/test_a.py": "", "Dockerfile": ""})
    snap = snapshot(root)
    assert [f.path for f in snap.by_language("python")] == ["src/a.py", "tests/test_a.py"]
    assert [f.path for f in snap.by_language("python", "typescript")] == [
        "src/a.py",
        "src/b.ts",
        "tests/test_a.py",
    ]
    assert [f.path for f in snap.glob("src/**")] == ["src/a.py", "src/b.ts"]
    assert [f.path for f in snap.glob("Dockerfile")] == ["Dockerfile"]
    assert snap.has("src/a.py")
    assert not snap.has("nope")
    assert snap.file("src/b.ts") == SourceFile("src/b.ts", "typescript", 0)
    assert snap.file("nope") is None
    assert snap.language_counts == {"dockerfile": 1, "python": 2, "typescript": 1}


def test_repo_snapshot_can_be_built_directly(tmp_path: Path) -> None:
    (tmp_path / "x.py").write_text("x = 1\n", encoding="utf-8")
    snap = RepoSnapshot(tmp_path, (SourceFile("x.py", "python", 1),))
    assert snap.paths == frozenset({"x.py"})
    assert isinstance(snap.source, DiskSource)
    assert snap.read("x.py") == "x = 1\n"
    assert snap == RepoSnapshot(tmp_path, (SourceFile("x.py", "python", 1),))


class _Entry:
    def __init__(self, error: OSError) -> None:
        self.name = "x"
        self.error = error

    def is_symlink(self) -> bool:
        raise self.error

    def stat(self, **_: object) -> os.stat_result:
        raise self.error


def test_entry_errors_are_skipped() -> None:
    entry = _Entry(PermissionError("denied"))
    assert fs._kind(entry) == "skip"  # type: ignore[arg-type]
    assert fs._size(entry) is None  # type: ignore[arg-type]


def test_looks_binary_treats_unreadable_files_as_binary(tmp_path: Path) -> None:
    assert fs._looks_binary(tmp_path / "missing") is True


def test_snapshot_from_texts_is_in_memory() -> None:
    snap = snapshot_from_texts({"./src\\b.py": "x\n", "README.md": "# é\n"})
    assert [f.path for f in snap.files] == ["README.md", "src/b.py"]
    assert snap.files[0].size == len("# é\n".encode())
    assert snap.read("src/b.py") == "x\n"
    assert snap.read("missing") == ""
    assert isinstance(snap.source, MemorySource)
    assert snap.root == Path("/in-memory")


def test_disk_source_never_leaves_the_root(tmp_path: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("top secret", encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()
    (root / "inside.txt").write_text("ok", encoding="utf-8")
    (root / "escape.txt").symlink_to(outside)
    (root / "alias.txt").symlink_to(root / "inside.txt")
    source = DiskSource(root)
    assert source.read("escape.txt") == ""
    assert source.read("alias.txt") == "ok"
    assert source.read("../secret.txt") == ""
    assert source.read("") == ""


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs need POSIX")
def test_fifos_are_never_listed_or_opened(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    os.mkfifo(root / "pipe")
    (root / "a.py").write_text("x", encoding="utf-8")
    started = time.perf_counter()
    snap = snapshot(root, git=None)
    assert [f.path for f in snap.files] == ["a.py"]
    assert snap.read("pipe") == ""
    assert time.perf_counter() - started < 1.0


def test_snapshot_uses_git_listing_when_available(make_repo: MakeRepo, fake_git) -> None:
    root = make_repo(
        {
            "src/a.py": "x",
            "build/out.py": "x",
            "vendor/lib.py": "x",
            "legacy/old.py": "x",
            "logo.png": b"\x89PNG",
            "notes.txt": "n",
        }
    )
    (root / "link.py").symlink_to(root / "src/a.py")
    listed = "\0".join(
        [
            "src/a.py",
            "notes.txt",
            "build/out.py",
            "vendor/lib.py",
            "legacy/old.py",
            "logo.png",
            "gone.py",
            "link.py",
            "../x.py",
        ]
    )
    run = fake_git({"ls-files": listed + "\0"})
    snap = snapshot(root, ignore_globs=["legacy/**"], git=run)
    assert [f.path for f in snap.files] == ["notes.txt", "src/a.py"]
    capped = snapshot(root, git=run, max_files=1)
    assert ([f.path for f in capped.files], capped.truncated) == (["legacy/old.py"], True)


def test_snapshot_falls_back_to_walking_when_git_fails(make_repo: MakeRepo, fake_git) -> None:
    root = make_repo({"a.py": "x"})
    snap = snapshot(root, git=fake_git({}))
    assert [f.path for f in snap.files] == ["a.py"]


def test_snapshot_auto_detects_real_git_and_honours_gitignore(
    git_repo: Callable[..., Path],
) -> None:
    root = git_repo({".gitignore": "*.log\n", "a.py": "x = 1\n"})
    (root / "debug.log").write_text("noise", encoding="utf-8")
    (root / "untracked.py").write_text("y = 2\n", encoding="utf-8")
    assert [f.path for f in snapshot(root).files] == [".gitignore", "a.py", "untracked.py"]
    assert "debug.log" in [f.path for f in snapshot(root, git=None).files]


def test_has_git_marker(tmp_path: Path, git_repo: Callable[..., Path]) -> None:
    root = git_repo({"pkg/a.py": "x"})
    assert fs._has_git_marker(root / "pkg")
    plain = tmp_path / "plain"
    plain.mkdir()
    assert not fs._has_git_marker(plain)


def test_read_regular_rejects_directories_and_missing(tmp_path: Path) -> None:
    assert fs._read_regular(str(tmp_path)) is None
    assert fs._read_regular(str(tmp_path / "missing")) is None
    assert fs._regular_size(tmp_path / "missing") is None


@pytest.mark.parametrize(
    ("root", "path", "windows", "expected"),
    [
        ("/repo", "/repo/src/a.py", False, "src/a.py"),
        ("/repo/", "src/./b.py", False, "src/b.py"),
        ("/repo", "/repo", False, None),
        ("/repo", "/repository/a.py", False, None),
        ("/repo", "../outside.py", False, None),
        ("C:\\repo", "C:\\repo\\src\\a.py", True, "src/a.py"),
        ("C:\\repo", "c:/REPO/src/a.py", True, "src/a.py"),
        ("C:\\repo", "D:\\repo\\a.py", True, None),
    ],
)
def test_rel_posix(root: str, path: str, windows: bool, expected: str | None) -> None:
    assert rel_posix(root, path, is_windows=windows) == expected


def test_rel_posix_resolves_symlinked_roots(tmp_path: Path) -> None:
    real = tmp_path / "real"
    (real / "src").mkdir(parents=True)
    (real / "src" / "a.py").write_text("x", encoding="utf-8")
    alias = tmp_path / "alias"
    alias.symlink_to(real)
    assert rel_posix(alias, str(real / "src" / "a.py")) == "src/a.py"


def test_read_regular_survives_errors_after_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "a.txt"
    target.write_text("x", encoding="utf-8")

    class BrokenOs:
        def __getattr__(self, name: str) -> object:
            return getattr(os, name)

        @staticmethod
        def fstat(_fd: int) -> os.stat_result:
            raise OSError("I/O error")

    monkeypatch.setattr(fs, "os", BrokenOs())
    assert fs._read_regular(str(target)) is None


# --------------------------------------------------------------- read_small_file (FIX-A)


def test_read_small_file_reads_regular_files_and_in_root_symlinks(tmp_path: Path) -> None:
    target = tmp_path / "real.json"
    target.write_bytes(b"{}")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    assert fs.read_small_file(target, max_bytes=10) == b"{}"
    assert fs.read_small_file(link, max_bytes=10, root=tmp_path) == b"{}"


def test_read_small_file_rejects_missing_with_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        fs.read_small_file(tmp_path / "missing", max_bytes=10)
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "nowhere")
    with pytest.raises(FileNotFoundError):
        fs.read_small_file(dangling, max_bytes=10, root=tmp_path)


def test_read_small_file_rejects_oversized_files(tmp_path: Path) -> None:
    big = tmp_path / "big"
    big.write_bytes(b"x" * 11)
    with pytest.raises(fs.UnsafeFileError, match="larger than 10 bytes"):
        fs.read_small_file(big, max_bytes=10)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_read_small_file_never_blocks_on_fifos_or_devices(tmp_path: Path) -> None:
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    zero = tmp_path / "zero"
    zero.symlink_to("/dev/zero")
    started = time.monotonic()
    with pytest.raises(fs.UnsafeFileError, match="not a regular file"):
        fs.read_small_file(fifo, max_bytes=10, root=tmp_path)
    with pytest.raises(fs.UnsafeFileError, match="not a regular file"):
        fs.read_small_file(zero, max_bytes=10)
    with pytest.raises(fs.UnsafeFileError, match="not a regular file"):
        fs.read_small_file(tmp_path, max_bytes=10)
    assert time.monotonic() - started < 1


def test_read_small_file_rejects_symlinks_escaping_the_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside.json"
    outside.write_bytes(b"{}")
    root = tmp_path / "repo"
    root.mkdir()
    (root / "cfg.json").symlink_to(outside)
    with pytest.raises(fs.UnsafeFileError, match="outside"):
        fs.read_small_file(root / "cfg.json", max_bytes=10, root=root)
    assert fs.read_small_file(root / "cfg.json", max_bytes=10) == b"{}"


def test_read_small_file_detects_growth_after_stat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "grows"
    target.write_bytes(b"x" * 20)
    real_fstat = os.fstat

    class ShrunkOs:
        def __getattr__(self, name: str) -> object:
            return getattr(os, name)

        @staticmethod
        def fstat(fd: int) -> object:
            info = real_fstat(fd)
            return type("S", (), {"st_mode": info.st_mode, "st_size": 1})()

    monkeypatch.setattr(fs, "os", ShrunkOs())
    with pytest.raises(fs.UnsafeFileError, match="larger than 10 bytes"):
        fs.read_small_file(target, max_bytes=10)


def test_read_small_file_rejects_files_swapped_for_fifos_after_lstat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "a"
    target.write_bytes(b"x")
    real_fstat = os.fstat

    class SwappedOs:
        def __getattr__(self, name: str) -> object:
            return getattr(os, name)

        @staticmethod
        def fstat(fd: int) -> object:
            info = real_fstat(fd)
            return type("S", (), {"st_mode": 0o010644, "st_size": info.st_size})()

    monkeypatch.setattr(fs, "os", SwappedOs())
    with pytest.raises(fs.UnsafeFileError, match="not a regular file"):
        fs.read_small_file(target, max_bytes=10)


def test_inside_root_resolves_symlinks(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "out").symlink_to(tmp_path)
    assert fs.inside_root(root, root / "docs" / "new")
    assert fs.inside_root(root, root)
    assert not fs.inside_root(root, root / "out" / "x")
    assert not fs.inside_root(root, root / ".." / "x")
