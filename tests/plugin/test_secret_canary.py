"""Secret canary (R4 §5 P0): planted secret values never leave the scanned files.

The answer keys record every planted value (``secret_value``). Reviewing the examples
(legacy with its git history, where the ``.env`` was committed and deleted) must not put
any of them into the review JSON on stdout, the ``--out`` report files, the review cache
under ``PRAGMATIC_ARCH_HOME`` or the pre-write hook's deny output.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

import pytest
from pa_plugin_helpers import EXAMPLES, NOW, PLUGIN, REPO, secret_values

PA = PLUGIN / "scripts" / "pa"
SECRETS = secret_values()
SECRET_FILES = {
    "legacy-bbom-py": ["config.py"],
    "distributed-monolith-ts": ["k8s/payments.yaml", "services/payments/src/gateway.ts"],
}


def leaks(texts: Iterable[str]) -> list[str]:
    blob = "\n".join(texts)
    return [s for s in SECRETS if s in blob]


def _env(data: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PRAGMATIC_ARCH_", "CLAUDE_"))}
    env.update(
        {
            "PRAGMATIC_ARCH_HOME": str(data),
            "PRAGMATIC_ARCH_NOW": NOW,
            "PRAGMATIC_ARCH_PYTHON": sys.executable,
        }
    )
    return env


def _materialize(project: str, dest: Path) -> Path:
    sys.path.insert(0, str(REPO))
    try:
        from evals.materialize import materialize
    finally:
        sys.path.remove(str(REPO))
    return materialize(project, dest)


def test_canaries_are_recorded() -> None:
    assert len(SECRETS) >= 5


@pytest.mark.parametrize("project", sorted(SECRET_FILES))
def test_review_outputs_and_cache_never_contain_a_secret(project: str, tmp_path: Path) -> None:
    root = _materialize(project, tmp_path / "work")
    data = tmp_path / "data"
    out_dir = tmp_path / "report"
    proc = subprocess.run(
        ["sh", str(PA), "review", "--format", "json", "--path", str(root), "--out", str(out_dir)],
        capture_output=True,
        text=True,
        env=_env(data),
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["command"] == "review"
    written = [p for d in (data, out_dir) for p in d.rglob("*") if p.is_file()]
    assert any(p.suffix == ".json" for p in data.rglob("*")), "review cache was not written"
    texts = [
        proc.stdout,
        proc.stderr,
        *(p.read_text(encoding="utf-8", errors="replace") for p in written),
    ]
    assert leaks(texts) == []


@pytest.mark.parametrize(
    ("project", "rel"), [(p, f) for p, files in sorted(SECRET_FILES.items()) for f in files]
)
def test_pre_write_hook_output_never_contains_a_secret(
    project: str, rel: str, tmp_path: Path
) -> None:
    root = EXAMPLES / project
    payload = {
        "session_id": "canary",
        "cwd": str(root),
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {
            "file_path": str(root / rel),
            "content": (root / rel).read_text(encoding="utf-8"),
        },
    }
    proc = subprocess.run(
        ["sh", str(PA), "hook", "pre-write"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=_env(tmp_path / "data"),
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0
    state = [
        p.read_text(encoding="utf-8", errors="replace")
        for p in (tmp_path / "data").rglob("*")
        if p.is_file()
    ]
    assert leaks([proc.stdout, proc.stderr, *state]) == []
