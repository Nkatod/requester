"""EventBus: ordering, filtering, errors, thread safety (docs/ARCHITECTURE.md section 3)."""

import logging
import threading

import pytest

from requester.core.events import (
    Event,
    EventBus,
    RequestStarted,
    ScriptLogEvent,
    WarningEvent,
)


def log(text: str) -> ScriptLogEvent:
    return ScriptLogEvent(text=text)


def test_events_are_delivered_in_publish_order() -> None:
    bus = EventBus()
    seen: list[str] = []
    bus.subscribe(lambda e: seen.append(e.text), ScriptLogEvent)
    for i in range(50):
        bus.publish(log(str(i)))
    assert seen == [str(i) for i in range(50)]


def test_subscribers_are_called_in_subscription_order() -> None:
    bus = EventBus()
    calls: list[str] = []
    bus.subscribe(lambda e: calls.append("a"))
    bus.subscribe(lambda e: calls.append("b"))
    bus.publish(log("x"))
    assert calls == ["a", "b"]


def test_callback_runs_in_the_publishing_thread() -> None:
    bus = EventBus()
    threads: list[int] = []
    bus.subscribe(lambda e: threads.append(threading.get_ident()))
    worker = threading.Thread(target=lambda: bus.publish(log("x")))
    worker.start()
    worker.join()
    bus.publish(log("y"))
    assert threads == [worker.ident, threading.get_ident()]


def test_type_filter() -> None:
    bus = EventBus()
    only_logs: list[Event] = []
    logs_and_warnings: list[Event] = []
    everything: list[Event] = []
    bus.subscribe(only_logs.append, ScriptLogEvent)
    bus.subscribe(logs_and_warnings.append, ScriptLogEvent, WarningEvent)
    bus.subscribe(everything.append)
    started = RequestStarted(request_id="r", method="GET", url="u")
    bus.publish(started)
    bus.publish(log("x"))
    bus.publish(WarningEvent(message="w"))
    assert len(only_logs) == 1
    assert len(logs_and_warnings) == 2
    assert len(everything) == 3


def test_unsubscribe_is_idempotent_and_stops_delivery() -> None:
    bus = EventBus()
    seen: list[Event] = []
    sub = bus.subscribe(seen.append)
    assert sub.active
    assert bus.subscriber_count == 1
    bus.publish(log("1"))
    sub.unsubscribe()
    sub.unsubscribe()
    bus.publish(log("2"))
    assert len(seen) == 1
    assert not sub.active
    assert bus.subscriber_count == 0


def test_same_callback_can_be_subscribed_twice() -> None:
    bus = EventBus()
    seen: list[Event] = []
    first = bus.subscribe(seen.append)
    bus.subscribe(seen.append)
    first.unsubscribe()
    bus.publish(log("x"))
    assert len(seen) == 1


def test_subscriber_may_unsubscribe_and_subscribe_while_handling() -> None:
    bus = EventBus()
    seen: list[str] = []

    def once(event: Event) -> None:
        seen.append("once")
        sub.unsubscribe()
        bus.subscribe(lambda e: seen.append("late"))

    sub = bus.subscribe(once)
    bus.publish(log("1"))  # the subscriber added during delivery does not see this event
    bus.publish(log("2"))
    assert seen == ["once", "late"]


def test_subscriber_may_publish_reentrantly() -> None:
    bus = EventBus()
    seen: list[str] = []

    def relay(event: ScriptLogEvent) -> None:
        seen.append(event.text)
        if event.text == "a":
            bus.publish(log("b"))

    bus.subscribe(relay, ScriptLogEvent)
    bus.publish(log("a"))
    assert seen == ["a", "b"]


def test_failing_subscriber_is_logged_and_does_not_break_others(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bus = EventBus()
    seen: list[Event] = []

    def boom(event: Event) -> None:
        raise RuntimeError("boom")

    bus.subscribe(boom)
    bus.subscribe(seen.append)
    with caplog.at_level(logging.ERROR, logger="requester.core.events.bus"):
        bus.publish(log("SECRET-TEXT"))
    assert len(seen) == 1
    assert "ScriptLogEvent" in caplog.text
    assert "SECRET-TEXT" not in caplog.text


def test_publish_rejects_non_events() -> None:
    bus = EventBus()
    with pytest.raises(TypeError):
        bus.publish("not an event")  # type: ignore[arg-type]


def test_publish_from_ten_threads() -> None:
    bus = EventBus()
    threads_count, per_thread = 10, 500
    received: list[tuple[int, int]] = []
    lock = threading.Lock()  # only protects the test list; the bus must not need it

    def handler(event: ScriptLogEvent) -> None:
        worker, number = event.text.split(":")
        with lock:
            received.append((int(worker), int(number)))

    bus.subscribe(handler, ScriptLogEvent)
    start = threading.Barrier(threads_count)

    def work(worker: int) -> None:
        start.wait()
        for number in range(per_thread):
            bus.publish(log(f"{worker}:{number}"))

    threads = [threading.Thread(target=work, args=(i,)) for i in range(threads_count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads)

    assert len(received) == threads_count * per_thread
    assert len(set(received)) == len(received)  # nothing lost, nothing duplicated
    for worker in range(threads_count):  # per-thread order is kept
        numbers = [n for w, n in received if w == worker]
        assert numbers == list(range(per_thread))


def test_subscribe_and_unsubscribe_while_publishing_from_threads() -> None:
    bus = EventBus()
    stop = threading.Event()
    errors: list[BaseException] = []

    def publisher() -> None:
        try:
            while not stop.is_set():
                bus.publish(log("x"))
        except BaseException as exc:
            errors.append(exc)

    def churn() -> None:
        try:
            for _ in range(500):
                bus.subscribe(lambda e: None).unsubscribe()
        except BaseException as exc:
            errors.append(exc)

    pubs = [threading.Thread(target=publisher) for _ in range(4)]
    churners = [threading.Thread(target=churn) for _ in range(4)]
    for t in (*pubs, *churners):
        t.start()
    for t in churners:
        t.join(timeout=30)
    stop.set()
    for t in pubs:
        t.join(timeout=30)
    assert errors == []
    assert bus.subscriber_count == 0
