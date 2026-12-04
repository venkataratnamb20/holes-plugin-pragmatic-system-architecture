"""Typed hook I/O: the parsed stdin payload, the handler environment and the outputs.

Claude Code silently ignores misplaced keys in a hook's JSON (``permissionDecision`` at
the top level does nothing), so every output is a frozen dataclass that serialises to
exactly one documented shape (research/plugin-format.md section 7.7):

* :class:`AdditionalContext` → ``hookSpecificOutput.additionalContext`` (SessionStart,
  UserPromptSubmit, PostToolUse);
* :class:`PermissionDecision` → ``hookSpecificOutput.permissionDecision`` (PreToolUse);
* :class:`BlockDecision` → top-level ``decision: "block"`` + ``reason`` (PostToolUse);
* :class:`SystemMessage` → top-level ``systemMessage`` (Stop; shown to the user).

Text fields are capped at Claude Code's 10,000-character limit and :func:`serialise`
emits one ASCII-only JSON line (``ensure_ascii=True``), so no console code page can
corrupt it.

Examples:
    >>> serialise(SystemMessage("hi"))
    '{"systemMessage":"hi"}'
"""

from __future__ import annotations

import importlib
import json
import types
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, TypeAlias

MAX_TEXT = 10_000
"""Claude Code's cap for ``additionalContext``, ``systemMessage`` and reasons."""

DEBUG_ENV = "PRAGMATIC_ARCH_DEBUG"
_TRUE = frozenset({"1", "true", "yes", "on"})
_ELLIPSIS = "…"

ImportModule = Callable[[str], types.ModuleType]


def clip(text: str, limit: int = MAX_TEXT) -> str:
    """Cap text at ``limit`` characters, marking a cut with an ellipsis.

    Args:
        text: Text to cap.
        limit: Maximum length.

    Returns:
        The text, or a prefix ending in ``…``.
    """
    if limit <= 0:
        return ""
    return text if len(text) <= limit else text[: limit - 1] + _ELLIPSIS


def text(value: object) -> str:
    r"""Return ``value`` as clean text when it is a string, else ``""``.

    JSON escapes can smuggle lone surrogates (``"\ud800"``) into Python strings; they
    would make any later UTF-8 encoding fail, so they become ``?`` here.

    Args:
        value: Raw JSON value.

    Returns:
        A string that always encodes as UTF-8.

    Examples:
        >>> text("a\ud800b"), text(3)
        ('a?b', '')
    """
    if not isinstance(value, str):
        return ""
    return value.encode("utf-8", "replace").decode("utf-8")


def _empty_mapping() -> Mapping[str, object]:
    """Return an empty mapping (dataclass default factory).

    Returns:
        ``{}``.
    """
    return types.MappingProxyType({})


@dataclass(frozen=True)
class HookInput:
    """The fields of a hook's stdin payload that pragmatic-arch uses.

    Unknown or wrongly typed fields fall back to empty values, so handlers never have
    to type-check raw JSON.

    Attributes:
        event: ``hook_event_name`` (``PreToolUse``, ``Stop`` ...).
        session_id: Claude Code session id.
        cwd: Working directory of the session.
        tool_name: Tool name for tool events (``Write``, ``Bash`` ...).
        tool_input: Tool arguments (``file_path``, ``content``, ``command`` ...).
        tool_response: Raw tool response (PostToolUse only).
        prompt: Submitted prompt (UserPromptSubmit only).
        source: SessionStart source (``startup``, ``clear``, ``compact`` ...).
        stop_hook_active: ``True`` when a Stop hook already kept Claude working.
    """

    event: str
    session_id: str = ""
    cwd: str = ""
    tool_name: str = ""
    tool_input: Mapping[str, object] = field(default_factory=_empty_mapping)
    tool_response: object = None
    prompt: str = ""
    source: str = ""
    stop_hook_active: bool = False

    @classmethod
    def from_payload(cls, data: Mapping[str, object]) -> HookInput:
        """Build an input from a decoded JSON object.

        Args:
            data: The decoded stdin object.

        Returns:
            The typed input.
        """
        tool_input = data.get("tool_input")
        return cls(
            event=text(data.get("hook_event_name")),
            session_id=text(data.get("session_id")),
            cwd=text(data.get("cwd")),
            tool_name=text(data.get("tool_name")),
            tool_input=tool_input if isinstance(tool_input, dict) else {},
            tool_response=data.get("tool_response"),
            prompt=text(data.get("prompt")),
            source=text(data.get("source")),
            stop_hook_active=data.get("stop_hook_active") is True,
        )

    def tool_str(self, key: str) -> str:
        """Read a string argument of the tool call.

        Args:
            key: Argument name such as ``file_path``.

        Returns:
            The string, or ``""`` when missing or not a string.
        """
        return text(self.tool_input.get(key))

    def tool_list(self, key: str) -> tuple[Mapping[str, object], ...]:
        """Read a list-of-objects argument (MultiEdit ``edits``).

        Args:
            key: Argument name.

        Returns:
            The object items; other items and non-lists are dropped.
        """
        value = self.tool_input.get(key)
        if not isinstance(value, list):
            return ()
        return tuple(item for item in value if isinstance(item, dict))


@dataclass(frozen=True)
class HookEnv:
    """Everything a handler may need from the outside world, injected for purity.

    Attributes:
        environ: Process environment (plugin options, data dir, debug flag).
        now: Wall-clock time in epoch seconds (``PRAGMATIC_ARCH_NOW`` honoured).
        clock: Monotonic clock used for the budget.
        deadline: Monotonic time after which optional work is skipped.
        import_module: Importer used for lazily loaded analyzer helpers (fakes in tests).
    """

    environ: Mapping[str, str]
    now: float
    clock: Callable[[], float]
    deadline: float
    import_module: ImportModule = importlib.import_module

    def expired(self) -> bool:
        """Tell whether the soft budget is used up.

        Returns:
            ``True`` once the clock has passed :attr:`deadline`.
        """
        return self.clock() > self.deadline

    @property
    def debug(self) -> bool:
        """Tell whether ``PRAGMATIC_ARCH_DEBUG`` asks for diagnostics.

        Returns:
            ``True`` for ``1``, ``true``, ``yes`` or ``on``.
        """
        return self.environ.get(DEBUG_ENV, "").strip().lower() in _TRUE

    def helper(self, module: str, name: str) -> Callable[..., Any] | None:
        """Import an analyzer helper lazily; any import problem means "skip this check".

        Analyzer modules are built and evolve independently, so a missing module, a
        half-written one or a renamed function must never break a hook (fail-open).

        Args:
            module: Dotted module name.
            name: Attribute name.

        Returns:
            The callable, or ``None`` when it cannot be loaded.
        """
        try:
            loaded = self.import_module(module)
        except Exception:  # missing, broken or mid-edit analyzer: skip the check
            return None
        found = getattr(loaded, name, None)
        return found if callable(found) else None


Decision = Literal["deny", "ask"]


@dataclass(frozen=True)
class AdditionalContext:
    """Context injected into the conversation (written as facts, not instructions).

    Attributes:
        event: ``hookEventName`` (must equal the event that ran).
        text: The context.
    """

    event: str
    text: str

    def to_payload(self) -> dict[str, object]:
        """Return the JSON object for stdout.

        Returns:
            ``{"hookSpecificOutput": {"hookEventName", "additionalContext"}}``.
        """
        return {
            "hookSpecificOutput": {
                "hookEventName": self.event,
                "additionalContext": clip(self.text),
            }
        }


@dataclass(frozen=True)
class PermissionDecision:
    """A PreToolUse permission decision (``deny`` holds even in bypass mode).

    Attributes:
        decision: ``deny`` or ``ask``.
        reason: Why, with the remedy; shown to Claude (deny) or the user (ask).
    """

    decision: Decision
    reason: str

    def to_payload(self) -> dict[str, object]:
        """Return the JSON object for stdout.

        Returns:
            ``{"hookSpecificOutput": {"hookEventName": "PreToolUse", ...}}``.
        """
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": self.decision,
                "permissionDecisionReason": clip(self.reason),
            }
        }


@dataclass(frozen=True)
class BlockDecision:
    """A top-level ``decision: block`` (PostToolUse feedback Claude must address).

    Attributes:
        reason: What is wrong and how to fix it.
    """

    reason: str

    def to_payload(self) -> dict[str, object]:
        """Return the JSON object for stdout.

        Returns:
            ``{"decision": "block", "reason": ...}``.
        """
        return {"decision": "block", "reason": clip(self.reason)}


@dataclass(frozen=True)
class SystemMessage:
    """A message shown to the user (never blocks).

    Attributes:
        text: The message.
    """

    text: str

    def to_payload(self) -> dict[str, object]:
        """Return the JSON object for stdout.

        Returns:
            ``{"systemMessage": ...}``.
        """
        return {"systemMessage": clip(self.text)}


HookOutput: TypeAlias = AdditionalContext | PermissionDecision | BlockDecision | SystemMessage
"""Every output a handler may return."""

HookHandler: TypeAlias = Callable[[HookInput, HookEnv], HookOutput | None]
"""A pure hook handler: typed input and environment in, optional typed output out."""


def serialise(output: HookOutput) -> str:
    """Serialise an output as one compact, ASCII-only JSON line.

    Args:
        output: Handler output.

    Returns:
        JSON text without a trailing newline.
    """
    return json.dumps(output.to_payload(), ensure_ascii=True, separators=(",", ":"))
