"""PreToolUse (Bash): deny or ask for risky shell commands (Book Step 8, supply chain).

The decision itself belongs to the security analyzer's ``bash_guard.check_command``
(deny staging secret files; ask for pipe-to-shell downloads, ``terraform apply
-auto-approve`` and ``pip install --trusted-host``). This handler only maps its verdict
onto Claude Code's permission JSON.

``hooks.json`` runs this handler for every Bash command: prefix ``if`` filters missed
``cd x && git add .env``, ``sudo git add``, ``bash -c``, ``python -m pip`` and friends.
To stay fast, commands that mention none of :data:`TRIGGERS` return before the project
configuration or the guard are even imported. Runs in every project (security hooks are
global); fails open.
"""

from __future__ import annotations

from typing import Literal, cast

from pragmatic_arch.hooks.io import HookEnv, HookInput, HookOutput, PermissionDecision

EVENT = "PreToolUse"
MAX_COMMAND_CHARS = 64 * 1024
"""Longer commands are not inspected (fail-open; regexes stay fast)."""
TRIGGERS: tuple[str, ...] = ("git", "curl", "wget", "terraform", "tofu", "terragrunt", "pip")
"""Words (case-insensitive substrings) of every command the guard can act on."""
_REASON_CHARS = 600
_DECISIONS = frozenset({"deny", "ask"})


def parse_verdict(verdict: object) -> tuple[Literal["deny", "ask"], str] | None:
    """Validate a ``check_command`` result.

    Args:
        verdict: ``(decision, reason)`` or ``None``.

    Returns:
        The validated pair, or ``None`` for no decision or a malformed result.
    """
    if not isinstance(verdict, tuple) or len(verdict) != 2:
        return None
    decision, reason = verdict
    if decision not in _DECISIONS or not isinstance(reason, str):
        return None
    return cast(Literal["deny", "ask"], decision), reason


def handle(inp: HookInput, env: HookEnv) -> HookOutput | None:
    """Turn a bash-guard verdict into a permission decision.

    Args:
        inp: Hook input.
        env: Hook environment.

    Returns:
        ``deny``/``ask`` decision, or ``None``.
    """
    if inp.event != EVENT or inp.tool_name != "Bash":
        return None
    command = inp.tool_str("command")
    if not command or len(command) > MAX_COMMAND_CHARS:
        return None
    lowered = command.lower()
    if not any(word in lowered for word in TRIGGERS):
        return None
    # Imported only now: most Bash commands never pay for config and analyzer imports.
    from pragmatic_arch.core.textutil import sanitize_line  # noqa: PLC0415
    from pragmatic_arch.hooks import findings as fx  # noqa: PLC0415
    from pragmatic_arch.hooks.profiles import security_context, session_dir  # noqa: PLC0415

    where = session_dir(inp.cwd, env.environ)
    if not security_context(where, env.environ, cwd=where).policy.security:
        return None
    verdict = parse_verdict(fx.invoke(env, fx.BASH_GUARD, "check_command", command))
    if verdict is None:
        return None
    decision, reason = verdict
    return PermissionDecision(
        decision, f"pragmatic-arch: {sanitize_line(reason, max_len=_REASON_CHARS)}"
    )
