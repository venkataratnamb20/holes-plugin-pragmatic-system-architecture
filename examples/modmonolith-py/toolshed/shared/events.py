"""In-process, synchronous event bus (ADR-0002).

Modules publish immutable event objects after they have committed their own transaction. Handlers
run synchronously in subscription order. A failing handler never breaks the publisher: the failure is
logged and kept in ``dead_letters`` so that an operator can inspect and re-drive it.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

Handler = Callable[[Any], None]


@dataclass(frozen=True)
class DeadLetter:
    event: Any
    handler: str
    error: str


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[type, list[Handler]] = defaultdict(list)
        self.dead_letters: list[DeadLetter] = []

    def subscribe(self, event_type: type, handler: Handler) -> None:
        self._subscribers[event_type].append(handler)

    def publish(self, event: Any) -> None:
        for handler in list(self._subscribers[type(event)]):
            try:
                handler(event)
            except Exception as exc:  # noqa: BLE001 - isolation is the point of the bus
                name = getattr(handler, "__qualname__", repr(handler))
                log.exception("handler %s failed for %s", name, type(event).__name__)
                self.dead_letters.append(DeadLetter(event=event, handler=name, error=repr(exc)))

    def redrive(self) -> int:
        """Retry every dead letter once; return how many succeeded."""
        pending, self.dead_letters = self.dead_letters, []
        succeeded = 0
        for letter in pending:
            before = len(self.dead_letters)
            for handler in self._subscribers[type(letter.event)]:
                if getattr(handler, "__qualname__", repr(handler)) == letter.handler:
                    try:
                        handler(letter.event)
                    except Exception as exc:  # noqa: BLE001
                        self.dead_letters.append(
                            DeadLetter(event=letter.event, handler=letter.handler, error=repr(exc))
                        )
            if len(self.dead_letters) == before:
                succeeded += 1
        return succeeded
