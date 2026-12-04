from dataclasses import dataclass

from toolshed.shared.events import EventBus


@dataclass(frozen=True)
class Ping:
    n: int


@dataclass(frozen=True)
class Pong:
    n: int


def test_handlers_receive_only_their_event_type():
    bus, seen = EventBus(), []
    bus.subscribe(Ping, lambda e: seen.append(("ping", e.n)))
    bus.subscribe(Pong, lambda e: seen.append(("pong", e.n)))
    bus.publish(Ping(1))
    assert seen == [("ping", 1)]


def test_failing_handler_is_isolated_and_dead_lettered():
    bus, seen = EventBus(), []

    def broken(event):
        raise RuntimeError("template missing")

    bus.subscribe(Ping, broken)
    bus.subscribe(Ping, lambda e: seen.append(e.n))
    bus.publish(Ping(2))
    assert seen == [2]
    assert len(bus.dead_letters) == 1
    assert "template missing" in bus.dead_letters[0].error


def test_redrive_retries_dead_letters():
    bus, attempts = EventBus(), []

    def flaky(event):
        attempts.append(event.n)
        if len(attempts) == 1:
            raise RuntimeError("smtp down")

    bus.subscribe(Ping, flaky)
    bus.publish(Ping(3))
    assert len(bus.dead_letters) == 1
    assert bus.redrive() == 1
    assert bus.dead_letters == []
    assert attempts == [3, 3]
