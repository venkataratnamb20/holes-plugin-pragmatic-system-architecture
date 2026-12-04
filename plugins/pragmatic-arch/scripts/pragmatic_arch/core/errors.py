"""Exceptions shared across core modules (kept separate to avoid import cycles)."""

from __future__ import annotations


class ConfigError(ValueError):
    """Invalid configuration, carrying the file path (when known) and the reason.

    Attributes:
        reason: What is wrong, including the offending key.
        path: Configuration file path, or ``None`` for in-memory data.
    """

    def __init__(self, reason: str, path: str | None = None) -> None:
        """Build the error.

        Args:
            reason: What is wrong, including the offending key.
            path: Configuration file path, if any.
        """
        super().__init__(f"{path}: {reason}" if path else reason)
        self.reason = reason
        self.path = path
