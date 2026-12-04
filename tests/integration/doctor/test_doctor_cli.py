"""Integration tests: ``pa doctor`` through ``cli.main`` on fixture plugin trees."""

from __future__ import annotations

import functools
import io
import json
from pathlib import Path

import pytest

from pragmatic_arch import cli, doctor

PLUGIN_JSON = (
    '{"name": "pragmatic-arch", "version": "0.1.0", "description": "d", "author": {"name": "a"}}'
)


def _run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(argv, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def _plugin(tmp_path: Path, manifest: str = PLUGIN_JSON) -> Path:
    root = tmp_path / "plugin"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(manifest, encoding="utf-8")
    return root


@pytest.fixture
def quick_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the in-process hook dry run so the CLI tests stay fast and isolated."""
    monkeypatch.setattr(
        doctor, "Probes", functools.partial(doctor.Probes, hook_dry_run=lambda _p, _e: ())
    )


@pytest.mark.usefixtures("quick_probes")
def test_given_partial_plugin_when_doctor_json_then_envelope_and_exit_code(
    tmp_path: Path,
) -> None:
    root = _plugin(tmp_path)
    code, out, _ = _run(
        ["doctor", "--plugin-root", str(root), "--project", str(tmp_path), "--json"]
    )
    doc = json.loads(out)
    assert doc["command"] == "doctor"
    result = doc["result"]
    assert result["ok"] is (code == 0)
    ids = [c["id"] for c in result["checks"]]
    assert ids[:3] == ["plugin.manifest", "plugin.marketplace", "plugin.version"]
    assert "project.cache" in ids
    assert set(result["counts"]) == {"PASS", "WARN", "FAIL"}


@pytest.mark.usefixtures("quick_probes")
def test_given_broken_manifest_when_doctor_text_then_exit_1(tmp_path: Path) -> None:
    root = _plugin(tmp_path, "{broken")
    code, out, _ = _run(
        [
            "doctor",
            "--plugin-root",
            str(root),
            "--project",
            str(tmp_path),
            "--hook-profile",
            "strict",
        ]
    )
    assert code == 1
    assert out.startswith("pragmatic-arch doctor — plugin: ")
    assert "FAIL  plugin.manifest" in out
    assert "profile: strict (--hook-profile)" not in out  # PASS details are not printed


@pytest.mark.usefixtures("quick_probes")
def test_given_env_plugin_root_when_doctor_then_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _plugin(tmp_path)
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(root))
    monkeypatch.chdir(tmp_path)
    _, out, _ = _run(["doctor", "--format", "json"])
    assert json.loads(out)["result"]["plugin_root"] == root.resolve().as_posix()


@pytest.mark.usefixtures("quick_probes")
def test_given_no_root_when_doctor_then_this_plugin_is_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    _, out, _ = _run(["doctor", "--project", str(tmp_path), "--json"])
    expected = Path(doctor.__file__).resolve().parents[2].as_posix()
    assert json.loads(out)["result"]["plugin_root"] == expected


def test_given_non_dict_plain_when_converted_then_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "to_plain", lambda _obj: [])
    assert doctor.to_plain_dict(doctor.DoctorReport("p", "q", ())) == {}


def test_given_default_probes_when_used_then_real_clock_and_parser() -> None:
    probes = doctor.Probes()
    assert probes.now().tzinfo is not None
    warnings: list[str] = []
    parser = probes.build_parser(warnings.append)
    assert "doctor" in doctor._subparsers(parser).choices  # type: ignore[union-attr]
