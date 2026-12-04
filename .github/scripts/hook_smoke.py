"""Smoke-test the real hook launcher the way Claude Code calls it, on any OS.

For every hook event this runs ``sh plugins/pragmatic-arch/scripts/pa hook <event>`` with a
realistic Claude Code payload on stdin and checks the contract from ``hooks/hooks.json``:
exit status 0, stdout empty or exactly one JSON object, and an answer well inside the 5 s
hook timeout. It also checks that staging a ``.env`` file is denied, proving the security
path works end to end through the launcher. Standard library only; used by CI
(``hooks-launcher`` job) and by ``make hooks-smoke``.

Examples:
    python .github/scripts/hook_smoke.py
    python .github/scripts/hook_smoke.py --max-seconds 3
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "plugins" / "pragmatic-arch"
LAUNCHER = PLUGIN / "scripts" / "pa"


def payloads(cwd: str) -> Mapping[str, dict[str, object]]:
    """Build one realistic payload per hook event.

    Args:
        cwd: Session directory reported to the hooks.

    Returns:
        Event name to payload.
    """
    common: dict[str, object] = {"session_id": "ci-hook-smoke", "cwd": cwd}
    readme = str(Path(cwd) / "README.md")
    return {
        "session-start": {**common, "hook_event_name": "SessionStart", "source": "startup"},
        "user-prompt": {
            **common,
            "hook_event_name": "UserPromptSubmit",
            "prompt": "should we adopt microservices for billing?",
        },
        "pre-write": {
            **common,
            "hook_event_name": "PreToolUse",
            "tool_name": "Write",
            "tool_input": {"file_path": readme, "content": "# Notes\n"},
        },
        "pre-bash": {
            **common,
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "git add .env"},
        },
        "post-write": {
            **common,
            "hook_event_name": "PostToolUse",
            "tool_name": "Write",
            "tool_input": {"file_path": readme, "content": "# Notes\n"},
            "tool_response": {"success": True},
        },
        "stop": {**common, "hook_event_name": "Stop", "stop_hook_active": False},
    }


def run_hook(
    event: str, payload: Mapping[str, object], env: Mapping[str, str]
) -> tuple[int, str, float]:
    """Run one hook through the POSIX launcher.

    Args:
        event: Hook event name (``pa hook <event>``).
        payload: JSON payload written to stdin.
        env: Process environment.

    Returns:
        Exit status, stdout and elapsed seconds.
    """
    started = time.monotonic()
    proc = subprocess.run(
        ["sh", str(LAUNCHER), "hook", event],
        input=json.dumps(payload).encode("utf-8"),
        capture_output=True,
        env=dict(env),
        timeout=30,
        check=False,
    )
    return proc.returncode, proc.stdout.decode("utf-8", "replace"), time.monotonic() - started


def problems_for(event: str, code: int, out: str, elapsed: float, limit: float) -> list[str]:
    """Check one hook answer against the contract.

    Args:
        event: Hook event name.
        code: Exit status.
        out: Captured stdout.
        elapsed: Seconds taken.
        limit: Maximum allowed seconds.

    Returns:
        Human-readable problems (empty when the answer is fine).
    """
    found: list[str] = []
    if code != 0:
        found.append(f"{event}: exit {code}, expected 0 (hooks always exit 0)")
    if elapsed > limit:
        found.append(f"{event}: took {elapsed:.2f}s, limit {limit:.1f}s")
    text = out.strip()
    if text:
        try:
            decoded = json.loads(text)
        except ValueError:
            found.append(f"{event}: stdout is not one JSON object: {text[:120]!r}")
        else:
            if not isinstance(decoded, dict):
                found.append(f"{event}: stdout JSON is not an object")
    if event == "pre-bash" and '"deny"' not in text:
        found.append("pre-bash: 'git add .env' was not denied")
    return found


def main(argv: Sequence[str] | None = None) -> int:
    """Run every hook once and report contract violations.

    Args:
        argv: Command-line arguments.

    Returns:
        0 when every hook honours the contract, else 1.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-seconds", type=float, default=4.0, help="per-hook time limit")
    args = parser.parse_args(argv)
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_PLUGIN_OPTION_")}
    problems: list[str] = []
    with tempfile.TemporaryDirectory() as data, tempfile.TemporaryDirectory() as project:
        env.update({"CLAUDE_PLUGIN_ROOT": str(PLUGIN), "PRAGMATIC_ARCH_HOME": data})
        env.update({"CLAUDE_PROJECT_DIR": project})
        for event, payload in payloads(project).items():
            code, out, elapsed = run_hook(event, payload, env)
            problems += problems_for(event, code, out, elapsed, args.max_seconds)
            print(f"{event:14} exit={code} {elapsed:.2f}s {out.strip()[:100]}")
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
