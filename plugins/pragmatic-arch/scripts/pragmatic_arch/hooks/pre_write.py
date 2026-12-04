"""PreToolUse (Write|Edit|MultiEdit): deny secrets in the text about to be written.

Book Step 8 (exposure of passwords and keys): a secret that reaches the repository is
compromised, so the cheapest control is to stop it before the write. Only NEW text is
scanned -- ``content`` (Write), ``new_string`` (Edit) and ``edits[].new_string``
(MultiEdit) -- with high-precision rules only, because a deny on a heuristic would
train people to switch the guard off.

``security_block`` (profile + project config + org policy, see :mod:`.profiles`):

* ``secrets`` (default): deny only secret material;
* ``high`` (strict profile): also deny HIGH-severity findings of high-precision rules;
* ``off``: never deny.

Allowlisted files and placeholder values, ``ignore_paths`` and inline
``pa-ignore[RULE-ID]`` markers are respected -- except under an organisation policy,
where the repository can suppress neither secret findings nor locked rules (its
``ignore_paths``, ``disabled_rules`` and inline markers are not consulted for them, and
the deny reason no longer advertises ``pa-ignore``). Runs in every project (security hooks
are global) and fails open: inputs over :data:`MAX_SCAN_CHARS` are not scanned.
"""

from __future__ import annotations

from pragmatic_arch.core.model import Finding, Severity
from pragmatic_arch.core.textutil import redact, sanitize_line
from pragmatic_arch.hooks import findings as fx
from pragmatic_arch.hooks.io import HookEnv, HookInput, HookOutput, PermissionDecision, text
from pragmatic_arch.hooks.profiles import (
    SecurityContext,
    security_context,
    session_dir,
    start_dir,
)

EVENT = "PreToolUse"
MAX_SCAN_CHARS = fx.MAX_SCAN_CHARS
"""New text larger than this (200 KiB) is not scanned (fail-open, keeps the hook fast)."""
MAX_LISTED = 5
"""Findings listed in a deny reason; the rest are counted."""
_LINE_CHARS = 300
_REASON_CHARS = 2_500

Fragment = tuple[str, str]
"""``(label, new text)``: label is ``""`` or ``"edit N"`` for MultiEdit."""


def new_texts(inp: HookInput) -> tuple[Fragment, ...]:
    """Extract the text a file tool is about to write (never the replaced text).

    Args:
        inp: Hook input.

    Returns:
        Non-empty fragments with their labels.
    """
    if inp.tool_name == "MultiEdit":
        fragments = tuple(
            (f"edit {i}", text(edit.get("new_string")))
            for i, edit in enumerate(inp.tool_list("edits"), 1)
        )
    else:
        key = "content" if inp.tool_name == "Write" else "new_string"
        fragments = (("", inp.tool_str(key)),)
    return tuple(f for f in fragments if f[1])


def _denies(finding: Finding, mode: str, env: HookEnv) -> bool:
    """Tell whether a finding triggers a deny in the given mode.

    Args:
        finding: High-precision finding.
        mode: ``secrets`` or ``high``.
        env: Hook environment.

    Returns:
        ``True`` when the write must be denied.
    """
    if fx.is_secret(env, finding):
        return True
    return mode == "high" and finding.severity == Severity.HIGH


def _blocking(
    fragments: tuple[Fragment, ...], rel: str, ctx: SecurityContext, env: HookEnv
) -> list[tuple[str, Finding]]:
    """Scan every fragment and keep the findings that deny the write.

    Args:
        fragments: New text fragments.
        rel: Repository-relative path of the target file.
        ctx: Security context (config, policy).
        env: Hook environment.

    Returns:
        ``(label, finding)`` pairs in fragment order.
    """
    mode = ctx.policy.security_block
    governed = ctx.config.governed
    found: list[tuple[str, Finding]] = []
    for label, fragment in fragments:
        scanned = fx.call_findings(env, fx.SECURITY, "scan_text", rel, fragment, min_precision="H")
        kept = frozenset(fx.unsuppressed(scanned, rel, fragment, ctx.config))
        for finding in scanned:
            # Under a policy, secrets are unsuppressible: the repository is untrusted.
            enforced = finding in kept or (governed and fx.is_secret(env, finding))
            denied = enforced and _denies(finding, mode, env)
            if denied and not fx.exempt_secret(env, finding, rel, fragment):
                found.append((label, finding))
    return found


def deny_reason(rel: str, blocking: list[tuple[str, Finding]], *, governed: bool = False) -> str:
    """Write the deny message: what was found, the book remedy and how to suppress.

    Args:
        rel: Target path.
        blocking: Denying findings with their fragment labels (at least one).
        governed: An organisation policy applies; the repository cannot suppress the
            deny, so ``pa-ignore`` is not suggested.

    Returns:
        Redacted, length-capped reason text.
    """
    count = len(blocking)
    noun = "finding" if count == 1 else "findings"
    lines = [
        f"pragmatic-arch blocked writing {sanitize_line(rel, max_len=200)}: {count} "
        f"high-precision security {noun} in the new text (Book Step 8)."
    ]
    lines += [
        "- " + fx.describe(f, max_len=_LINE_CHARS, label=label)
        for label, f in blocking[:MAX_LISTED]
    ]
    if count > MAX_LISTED:
        lines.append(f"(+{count - MAX_LISTED} more)")
    first = blocking[0][1].rule_id
    lines.append(
        "This deny is enforced by your organisation policy; load the value from the "
        "environment or a secret manager instead."
        if governed
        else f"False positive? Add `pa-ignore[{first}]: <reason>` on that line or the line "
        "above; the deny level is hooks.security_block in .pragmatic-arch.json."
    )
    return redact("\n".join(lines))[:_REASON_CHARS]


def handle(inp: HookInput, env: HookEnv) -> HookOutput | None:
    """Deny a write whose new text contains secrets (or H findings in ``high`` mode).

    Args:
        inp: Hook input.
        env: Hook environment.

    Returns:
        A ``deny`` decision, or ``None`` to let the write proceed.
    """
    if inp.event != EVENT or inp.tool_name not in fx.FILE_TOOLS:
        return None
    file_path = inp.tool_str("file_path")
    fragments = new_texts(inp)
    if not file_path or not fragments or sum(len(t) for _, t in fragments) > MAX_SCAN_CHARS:
        return None
    ctx = security_context(
        start_dir(file_path, inp.cwd), env.environ, cwd=session_dir(inp.cwd, env.environ)
    )
    if not ctx.policy.security or ctx.policy.security_block == "off":
        return None
    rel = fx.relative_path(ctx.root, file_path)
    governed = ctx.config.governed
    if fx.ignored_path(rel, ctx.config) and not governed:
        return None
    blocking = _blocking(fragments, rel, ctx, env)
    if not blocking:
        return None
    return PermissionDecision("deny", deny_reason(rel, blocking, governed=governed))
