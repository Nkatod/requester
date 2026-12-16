"""ConsoleBuffer: order, overflow, clear, filtering, thread safety, bus attachment."""

import threading

import pytest

from requester.core.errors import TransportError, TransportErrorKind
from requester.core.events import (
    ConsoleBuffer,
    ConsoleFilter,
    ConsoleLevelFilter,
    EventBus,
    RequestCompleted,
    RequestFailed,
    RequestStarted,
    RunnerProgress,
    ScriptErrorEvent,
    ScriptLogEvent,
    WarningEvent,
)
from requester.core.models import ResponseData, SentRequest


def log(text: str, level: str = "log", source: str = "") -> ScriptLogEvent:
    return ScriptLogEvent(text=text, script_level=level, source=source)  # type: ignore[arg-type]


def texts(buffer: ConsoleBuffer, flt: ConsoleFilter | None = None) -> list[str]:
    return [e.event.text for e in buffer.entries(flt)]  # type: ignore[attr-defined]


def test_entries_keep_order_and_have_growing_seq() -> None:
    buf = ConsoleBuffer(10)
    for i in range(5):
        entry = buf.append(log(str(i)))
        assert entry is not None
        assert entry.seq == i + 1
    assert texts(buf) == ["0", "1", "2", "3", "4"]
    assert len(buf) == 5
    assert buf.last_seq == 5


def test_overflow_drops_the_oldest() -> None:
    buf = ConsoleBuffer(3)
    for i in range(7):
        buf.append(log(str(i)))
    assert texts(buf) == ["4", "5", "6"]
    assert len(buf) == 3
    assert buf.dropped == 4
    assert [e.seq for e in buf.entries()] == [5, 6, 7]


def test_zero_capacity_stores_nothing() -> None:
    buf = ConsoleBuffer(0)
    assert buf.append(log("x")) is None
    assert len(buf) == 0
    assert buf.max_entries == 0


def test_negative_capacity_is_rejected() -> None:
    with pytest.raises(ValueError, match="max_entries"):
        ConsoleBuffer(-1)
    with pytest.raises(ValueError, match="max_entries"):
        ConsoleBuffer(1).resize(-1)


def test_clear_keeps_sequence_numbers_growing() -> None:
    buf = ConsoleBuffer(10)
    buf.append(log("a"))
    buf.append(log("b"))
    buf.clear()
    assert len(buf) == 0
    entry = buf.append(log("c"))
    assert entry is not None
    assert entry.seq == 3
    assert texts(buf) == ["c"]


def test_resize_shrinks_from_the_old_end_and_grows() -> None:
    buf = ConsoleBuffer(5)
    for i in range(5):
        buf.append(log(str(i)))
    buf.resize(2)
    assert texts(buf) == ["3", "4"]
    assert buf.max_entries == 2
    assert buf.dropped == 3
    buf.resize(4)
    buf.append(log("5"))
    buf.append(log("6"))
    assert texts(buf) == ["3", "4", "5", "6"]


def test_entries_since() -> None:
    buf = ConsoleBuffer(4)
    for i in range(6):  # seq 1..6, the buffer holds seq 3..6
        buf.append(log(str(i)))
    assert [e.seq for e in buf.entries_since(4)] == [5, 6]
    assert buf.entries_since(6) == []
    assert [e.seq for e in buf.entries_since(0)] == [3, 4, 5, 6]
    only_5 = buf.entries_since(4, ConsoleFilter(text="5"))
    assert [e.seq for e in only_5] == [6]


def test_events_not_meant_for_the_console_are_ignored() -> None:
    buf = ConsoleBuffer(10)
    assert buf.append(RunnerProgress(run_id="1", stage="started")) is None
    assert len(buf) == 0
    assert buf.last_seq == 0


def test_attach_receives_events_from_the_bus() -> None:
    bus = EventBus()
    buf = ConsoleBuffer(10)
    sub = buf.attach(bus)
    bus.publish(log("a"))
    bus.publish(RunnerProgress(run_id="1", stage="started"))
    bus.publish(log("b"))
    sub.unsubscribe()
    bus.publish(log("c"))
    assert texts(buf) == ["a", "b"]


# ------------------------------------------------------------------------------- filtering


def populated() -> ConsoleBuffer:
    sent = SentRequest(method="GET", url="http://Host/Pets?id=1")
    resp = ResponseData(status=404, reason="Not Found", request_sent=sent)
    buf = ConsoleBuffer(100)
    buf.append(RequestStarted(request_id="r1", method="GET", url="http://Host/Pets?id=1"))
    buf.append(RequestCompleted.from_response("r1", resp, request_name="Get pet"))
    buf.append(log("plain", "log", "Get pet / Pre-request:3"))
    buf.append(log("fyi", "info"))
    buf.append(log("careful", "warn"))
    buf.append(log("broken", "error"))
    buf.append(WarningEvent.unresolved_variables(["baseUrl"], source="Get pet"))
    buf.append(
        ScriptErrorEvent(
            source="Get pet / Tests", error_type="NameError", message="x is not defined"
        )
    )
    err = TransportError(TransportErrorKind.TIMEOUT, "t", user_message="Request timed out")
    buf.append(
        RequestFailed.from_error("r2", err, method="POST", url="http://other/", request_name="Slow")
    )
    return buf


def kinds(buf: ConsoleBuffer, flt: ConsoleFilter) -> list[str]:
    return [type(e.event).__name__ + ":" + e.event.level.value for e in buf.entries(flt)]


def test_default_filter_shows_everything() -> None:
    buf = populated()
    assert len(buf.entries(ConsoleFilter())) == 9
    assert len(buf.entries()) == 9


def test_level_filters() -> None:
    buf = populated()
    assert kinds(buf, ConsoleFilter(ConsoleLevelFilter.LOG)) == ["ScriptLogEvent:log"]
    assert kinds(buf, ConsoleFilter(ConsoleLevelFilter.INFO)) == ["ScriptLogEvent:info"]
    assert kinds(buf, ConsoleFilter(ConsoleLevelFilter.WARNING)) == [
        "ScriptLogEvent:warning",
        "WarningEvent:warning",
    ]
    assert kinds(buf, ConsoleFilter(ConsoleLevelFilter.ERROR)) == [
        "ScriptLogEvent:error",
        "ScriptErrorEvent:error",
        "RequestFailed:error",
    ]
    assert kinds(buf, ConsoleFilter(ConsoleLevelFilter.NETWORK)) == [
        "RequestStarted:info",
        "RequestCompleted:info",
        "RequestFailed:error",
    ]


def test_hide_network() -> None:
    buf = populated()
    shown = buf.entries(ConsoleFilter(hide_network=True))
    assert len(shown) == 6
    assert not any(e.event.is_network for e in shown)
    assert buf.entries(ConsoleFilter(ConsoleLevelFilter.NETWORK, hide_network=True)) == []


@pytest.mark.parametrize(
    ("needle", "count"),
    [
        ("pets", 2),  # case-insensitive, URL of started + completed
        ("HOST/pets", 2),
        ("404", 1),
        ("not found", 1),
        ("careful", 1),
        ("pre-request", 1),  # script source
        ("baseurl", 1),
        ("nameerror", 1),
        ("timed out", 1),
        ("  slow  ", 1),  # trimmed; request name
        ("no such text", 0),
    ],
)
def test_text_filter(needle: str, count: int) -> None:
    assert len(populated().entries(ConsoleFilter(text=needle))) == count


def test_filters_combine() -> None:
    buf = populated()
    flt = ConsoleFilter(ConsoleLevelFilter.ERROR, text="get pet")
    assert kinds(buf, flt) == ["ScriptErrorEvent:error"]


# ------------------------------------------------------------------------- thread safety


def test_append_from_ten_threads() -> None:
    buf = ConsoleBuffer(100_000)
    threads_count, per_thread = 10, 1000
    start = threading.Barrier(threads_count)

    def work(worker: int) -> None:
        start.wait()
        for number in range(per_thread):
            buf.append(log(f"{worker}:{number}"))

    threads = [threading.Thread(target=work, args=(i,)) for i in range(threads_count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads)

    entries = buf.entries()
    assert len(entries) == threads_count * per_thread
    assert [e.seq for e in entries] == list(range(1, len(entries) + 1))  # unique, gap-free, ordered
    for worker in range(threads_count):  # per-thread order is kept
        numbers = [
            int(e.event.text.split(":")[1])
            for e in entries
            if e.event.text.startswith(f"{worker}:")
        ]  # type: ignore[attr-defined]
        assert numbers == list(range(per_thread))


def test_overflow_under_concurrent_appends_and_reads() -> None:
    buf = ConsoleBuffer(50)
    stop = threading.Event()
    errors: list[BaseException] = []

    def reader() -> None:
        try:
            last = 0
            while not stop.is_set():
                flt = ConsoleFilter(text="1")
                buf.entries(flt)
                new = buf.entries_since(last)
                if new:
                    assert [e.seq for e in new] == sorted(e.seq for e in new)
                    last = new[-1].seq
                assert len(buf) <= 50
        except BaseException as exc:
            errors.append(exc)

    def writer(worker: int) -> None:
        for number in range(2000):
            buf.append(log(f"{worker}:{number}"))

    readers = [threading.Thread(target=reader) for _ in range(2)]
    writers = [threading.Thread(target=writer, args=(i,)) for i in range(5)]
    for t in (*readers, *writers):
        t.start()
    for t in writers:
        t.join(timeout=60)
    stop.set()
    for t in readers:
        t.join(timeout=30)
    assert errors == []
    assert len(buf) == 50
    assert buf.last_seq == 10_000
    assert buf.dropped == 10_000 - 50
