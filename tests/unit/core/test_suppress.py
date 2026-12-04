"""Unit tests for pragmatic_arch.core.suppress."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from pragmatic_arch.core.config import ConfigError, parse_config
from pragmatic_arch.core.fs import snapshot
from pragmatic_arch.core.model import Finding, Location, Severity
from pragmatic_arch.core.suppress import (
    BASELINE_PATH,
    apply,
    inline_suppressed,
    load_baseline,
    partition,
    suppression_reason,
    write_baseline,
)

MakeRepo = Callable[..., Path]


def _finding(
    path: str | None = "src/app.py",
    line: int | None = 2,
    rule: str = "SEC-SQLI",
    evidence: str = "cursor.execute(q)",
) -> Finding:
    return Finding(
        rule_id=rule,
        category="sql-injection",
        severity=Severity.HIGH,
        message="SQL built from input.",
        remedy="Use parameters.",
        step=8,
        location=None if path is None else Location(path, line),
        evidence=evidence,
    )


@pytest.mark.parametrize(
    ("text", "line", "rule", "expected"),
    [
        ("x\ncursor.execute(q)  # pa-ignore[SEC-SQLI]: trusted input\n", 2, "SEC-SQLI", True),
        ("# pa-ignore[SEC-SQLI]\ncursor.execute(q)\n", 2, "SEC-SQLI", True),
        ("# pa-ignore[*]: generated\ncursor.execute(q)\n", 2, "SEC-SQLI", True),
        ("// pa-ignore[ sec-sqli , SEC-XSS ]\nquery()\n", 2, "SEC-SQLI", True),
        ("# pa-ignore[SEC-XSS]\ncursor.execute(q)\n", 2, "SEC-SQLI", False),
        ("# pa-ignore[SEC-SQLI]\n\ncursor.execute(q)\n", 3, "SEC-SQLI", False),
        ("cursor.execute(q)\n", 1, "SEC-SQLI", False),
        ("cursor.execute(q)\n", 0, "SEC-SQLI", False),
        ("cursor.execute(q)\n", 99, "SEC-SQLI", False),
        ("# pa-ignore[SEC-SQLI]\n", 1, "SEC-SQLI", True),
    ],
)
def test_inline_suppressed(text: str, line: int, rule: str, expected: bool) -> None:
    assert inline_suppressed(text, line, rule) is expected


def test_baseline_round_trip(tmp_path: Path) -> None:
    findings = [_finding(), _finding(rule="SEC-XSS"), _finding()]
    path = write_baseline(tmp_path, findings)
    assert path == tmp_path / BASELINE_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, list)
    assert len(data) == 2
    assert {"fingerprint", "rule_id", "path", "message"} <= set(data[0])
    assert load_baseline(tmp_path) == frozenset(f.fingerprint() for f in findings)


def test_load_baseline_missing_file(tmp_path: Path) -> None:
    assert load_baseline(tmp_path) == frozenset()


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (["a", "b"], frozenset({"a", "b"})),
        ({"fingerprints": ["c"]}, frozenset({"c"})),
        ([{"fingerprint": "d"}, "e"], frozenset({"d", "e"})),
    ],
)
def test_load_baseline_accepts_tolerant_shapes(
    tmp_path: Path, content: object, expected: frozenset[str]
) -> None:
    target = tmp_path / BASELINE_PATH
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(content), encoding="utf-8")
    assert load_baseline(tmp_path) == expected


@pytest.mark.parametrize("content", ["{not json", "42", '[{"x": 1}]', '{"fingerprints": 3}', "[1]"])
def test_load_baseline_rejects_invalid_files(tmp_path: Path, content: str) -> None:
    target = tmp_path / BASELINE_PATH
    target.parent.mkdir(parents=True)
    target.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError, match="baseline"):
        load_baseline(tmp_path)


def test_load_baseline_unreadable(tmp_path: Path) -> None:
    (tmp_path / BASELINE_PATH).mkdir(parents=True)
    with pytest.raises(ConfigError, match="baseline"):
        load_baseline(tmp_path)


def test_apply_drops_disabled_suppressed_baselined_and_ignored(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "src/app.py": "x = 1\ncursor.execute(q)  # pa-ignore[SEC-SQLI]: reviewed\n",
            "src/other.py": "x = 1\ncursor.execute(q)\n",
            "legacy/old.py": "x\ncursor.execute(q)\n",
        }
    )
    snap = snapshot(root)
    cfg = parse_config({"disabled_rules": ["SEC-LOG-*"], "ignore_paths": ["legacy"]})
    kept_finding = _finding("src/other.py")
    baselined = _finding("src/other.py", evidence="cursor.execute(other)")
    findings = [
        _finding("src/app.py"),
        _finding("src/other.py", rule="SEC-LOG-002"),
        _finding("legacy/old.py"),
        baselined,
        kept_finding,
        _finding(None),
        _finding("src/other.py", line=None),
    ]
    result = apply(findings, snap, cfg, frozenset({baselined.fingerprint()}))
    assert result == (kept_finding, _finding(None), _finding("src/other.py", line=None))
    reasons = [
        suppression_reason(f, snap, cfg, frozenset({baselined.fingerprint()})) for f in findings
    ]
    assert reasons == ["inline", "disabled", "ignored-path", "baseline", None, None, None]


def test_partition_counts_reasons(make_repo: MakeRepo) -> None:
    root = make_repo({"a.py": "q  # pa-ignore[*]\n"})
    snap = snapshot(root)
    kept, dropped = partition(
        [_finding("a.py", 1), _finding("b.py", 1)], snap, parse_config({}), frozenset()
    )
    assert kept == (_finding("b.py", 1),)
    assert dropped == {"inline": 1}


def test_locked_rules_cannot_be_disabled(make_repo: MakeRepo) -> None:
    snap = snapshot(make_repo({"a.py": "x\n"}))
    cfg = replace(parse_config({"disabled_rules": ["SEC-*"]}), locked_rules=frozenset({"SEC-SQLI"}))
    assert suppression_reason(_finding("a.py", 1), snap, cfg, frozenset()) is None
    assert suppression_reason(_finding("a.py", 1, rule="SEC-XSS"), snap, cfg, frozenset()) == (
        "disabled"
    )


def test_locked_rules_ignore_inline_markers_ignored_paths_and_baselines(
    make_repo: MakeRepo,
) -> None:
    root = make_repo(
        {
            "src/a.py": "x\ncursor.execute(q)  # pa-ignore[*]: trust me\n",
            "legacy/b.py": "x\ncursor.execute(q)  # pa-ignore[SEC-SQLI]\n",
        }
    )
    snap = snapshot(root)
    cfg = replace(
        parse_config({"ignore_paths": ["legacy/**"], "disabled_rules": ["SEC-SQLI"]}),
        locked_rules=frozenset({"SEC-SQL*"}),
    )
    inline, ignored = _finding("src/a.py"), _finding("legacy/b.py")
    baseline = frozenset({inline.fingerprint(), ignored.fingerprint()})
    assert suppression_reason(inline, snap, cfg, baseline) is None
    assert suppression_reason(ignored, snap, cfg, baseline) is None
    unlocked = _finding("src/a.py", rule="SEC-XSS")
    assert suppression_reason(unlocked, snap, cfg, frozenset()) == "inline"


def test_write_baseline_refuses_symlinks_and_writes_shared_files(tmp_path: Path) -> None:
    import os
    import stat

    victim = tmp_path / "victim.json"
    victim.write_text("keep", encoding="utf-8")
    root = tmp_path / "repo"
    (root / ".pragmatic-arch").mkdir(parents=True)
    (root / BASELINE_PATH).symlink_to(victim)
    with pytest.raises(ConfigError, match="symlink"):
        write_baseline(root, [_finding()])
    assert victim.read_text(encoding="utf-8") == "keep"
    other = tmp_path / "other"
    other.mkdir()
    (other / ".pragmatic-arch").symlink_to(tmp_path)
    with pytest.raises(ConfigError, match="outside the repository"):
        write_baseline(other, [_finding()])
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    old = os.umask(0o022)
    try:
        written = write_baseline(fresh, [_finding()])
    finally:
        os.umask(old)
    assert stat.S_IMODE(written.stat().st_mode) == 0o644
    assert [p.name for p in written.parent.iterdir()] == ["baseline.json"]


@pytest.mark.skipif(not hasattr(__import__("os"), "mkfifo"), reason="needs FIFOs")
def test_load_baseline_never_blocks_on_fifos(tmp_path: Path) -> None:
    import os

    (tmp_path / ".pragmatic-arch").mkdir()
    os.mkfifo(tmp_path / BASELINE_PATH)
    with pytest.raises(ConfigError, match="baseline"):
        load_baseline(tmp_path)
