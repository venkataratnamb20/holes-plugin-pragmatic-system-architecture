"""Hook replay (R4 §1 P1): example files fed to the real hooks as tool payloads.

* ``pre-write``: every example file is replayed as a ``Write`` payload. The hook must deny
  exactly the files that contain seeded secrets and nothing else (blocking precision 1.0).
  Each seeded secret line must also be denied on its own, and each secret true negative
  (placeholders, env lookups, CI secrets, Kubernetes Secret refs) must be allowed on its own.
* ``post-write``: replaying modmonolith-py (the healthy project) in one session may inject
  at most three messages.

Runs the shipped launcher (``sh scripts/pa hook ...``) with a private data directory.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from evals.match import REPO_ROOT, load_category_map
from evals.materialize import copy_tree
from evals.run import NOW, PA, sample_keys

CMAP = load_category_map()
KEYS = sample_keys(CMAP)
CODE_PROJECTS = ("modmonolith-py", "legacy-bbom-py", "distributed-monolith-ts")
SECRET_CATEGORY = "exposed-secret"  # noqa: S105 - a category name, not a secret


def _secret_truths(project: str) -> list[Mapping[str, object]]:
    raw = KEYS[project].raw.get("findings", [])
    return [
        t
        for t in raw  # type: ignore[attr-defined]
        if t.get("category") == SECRET_CATEGORY and t.get("file") and t.get("line")
    ]


def _secret_negatives(project: str) -> list[Mapping[str, object]]:
    raw = KEYS[project].raw.get("true_negatives", [])
    return [
        t
        for t in raw  # type: ignore[attr-defined]
        if t.get("category") == SECRET_CATEGORY and t.get("file") and t.get("line")
    ]


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("replay")
    for project in CODE_PROJECTS:
        copy_tree(REPO_ROOT / "examples" / project, root / project)
    return root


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


def run_hook(event: str, payload: Mapping[str, object], data: Path) -> dict[str, object]:
    proc = subprocess.run(
        ["sh", str(PA), "hook", event],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=_env(data),
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout.strip()
    return json.loads(out) if out else {}


def write_payload(root: Path, rel: str, content: str, session: str = "replay") -> dict[str, object]:
    return {
        "session_id": session,
        "transcript_path": "",
        "cwd": str(root),
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": str(root / rel), "content": content},
    }


def denied(output: Mapping[str, object]) -> bool:
    spec = output.get("hookSpecificOutput", {})
    return isinstance(spec, Mapping) and spec.get("permissionDecision") == "deny"


def _files(root: Path) -> Iterator[str]:
    for path in sorted(root.rglob("*")):
        if path.is_file() and ".git" not in path.parts:
            yield path.relative_to(root).as_posix()


@pytest.mark.parametrize("project", CODE_PROJECTS)
def test_pre_write_denies_exactly_the_files_with_seeded_secrets(
    project: str, workspace: Path, tmp_path: Path
) -> None:
    root = workspace / project
    expected = {str(t["file"]) for t in _secret_truths(project)}
    got = set()
    for rel in _files(root):
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        if denied(run_hook("pre-write", write_payload(root, rel, text), tmp_path)):
            got.add(rel)
    assert got == expected, f"unexpected denies {got - expected}, missed {expected - got}"


def _secret_lines() -> list[tuple[str, str, int, bool]]:
    cases = []
    for project in CODE_PROJECTS:
        cases += [
            (project, str(t["file"]), int(str(t["line"])), True) for t in _secret_truths(project)
        ]
        cases += [
            (project, str(t["file"]), int(str(t["line"])), False)
            for t in _secret_negatives(project)
        ]
    return cases


@pytest.mark.parametrize(
    ("project", "rel", "line", "deny"),
    _secret_lines(),
    ids=[f"{p}:{r}:{n}:{'deny' if d else 'allow'}" for p, r, n, d in _secret_lines()],
)
def test_pre_write_line_by_line(  # noqa: PLR0917 - parametrised case + fixtures
    project: str, rel: str, line: int, deny: bool, workspace: Path, tmp_path: Path
) -> None:
    root = workspace / project
    text = (root / rel).read_text(encoding="utf-8").splitlines()[line - 1] + "\n"
    output = run_hook("pre-write", write_payload(root, rel, text), tmp_path)
    assert denied(output) is deny, output


def test_pre_write_deny_reasons_never_echo_the_secret(workspace: Path, tmp_path: Path) -> None:
    secrets = [
        str(t["secret_value"])
        for p in CODE_PROJECTS
        for t in KEYS[p].raw.get("findings", [])  # type: ignore[attr-defined]
        if t.get("secret_value")
    ]
    for project in CODE_PROJECTS:
        root = workspace / project
        for t in _secret_truths(project):
            rel = str(t["file"])
            text = (root / rel).read_text(encoding="utf-8")
            dumped = json.dumps(run_hook("pre-write", write_payload(root, rel, text), tmp_path))
            assert not [s for s in secrets if s in dumped], rel


def test_post_write_on_the_healthy_project_stays_quiet(workspace: Path, tmp_path: Path) -> None:
    root = workspace / "modmonolith-py"
    messages = []
    for rel in _files(root):
        payload = write_payload(root, rel, (root / rel).read_text(encoding="utf-8"), "quiet")
        payload["hook_event_name"] = "PostToolUse"
        payload["tool_response"] = {"filePath": str(root / rel), "success": True}
        output = run_hook("post-write", payload, tmp_path)
        if output:
            messages.append((rel, output))
    assert len(messages) <= 3, json.dumps(messages, indent=1)[:3000]
