"""AsyncLoopThread, Job and ExecutorBridge (docs/ARCHITECTURE.md section 5).

Timings are deliberately loose: other processes may load the machine, so latency checks take
the best of several attempts and compare against a margin.
"""

import asyncio
import contextlib
import functools
import gc
import logging
import random
import threading
import time
import warnings
from collections.abc import Callable, Iterator
from typing import Any

import pytest
import shiboken6
from PySide6.QtCore import QCoreApplication, QThread
from pytestqt.qtbot import QtBot

from requester.app.executor import (
    AsyncLoopThread,
    ExecutorBridge,
    ExecutorStoppedError,
    Job,
)
from requester.core.errors import RequesterError, StorageError, TransportError, TransportErrorKind

WAIT_MS = 10_000
CANCEL_LATENCY = 0.1  # seconds; criterion of T-012, measured as the best of several attempts


class Recorder:
    """Collects the signals of a job together with the thread each slot ran in."""

    def __init__(self, job: Job) -> None:
        self.events: list[tuple[str, object]] = []
        self.threads: list[QThread] = []
        job.started.connect(lambda: self._add("started", None))
        job.progress.connect(lambda value: self._add("progress", value))
        job.finished.connect(lambda value: self._add("finished", value))
        job.failed.connect(lambda exc: self._add("failed", exc))
        job.cancelled.connect(lambda: self._add("cancelled", None))

    def _add(self, name: str, payload: object) -> None:
        self.events.append((name, payload))
        self.threads.append(QThread.currentThread())

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self.events]

    def has_started(self) -> bool:
        return "started" in self.names

    def has_ended(self) -> bool:
        return bool(self.terminal)

    @property
    def terminal(self) -> list[str]:
        return [n for n in self.names if n in ("finished", "failed", "cancelled")]

    def payload(self, name: str) -> Any:
        return next(p for n, p in self.events if n == name)


def wait_for(condition: Callable[[], bool], qtbot: QtBot, timeout_ms: int = WAIT_MS) -> None:
    qtbot.waitUntil(condition, timeout=timeout_ms)


def wait_done(job: Job, rec: Recorder, qtbot: QtBot) -> None:
    wait_for(lambda: bool(rec.terminal), qtbot)
    assert not job.is_running


async def nap(seconds: float, result: object = None) -> object:
    await asyncio.sleep(seconds)
    return result


@pytest.fixture
def bridge(qapp: QCoreApplication) -> Iterator[ExecutorBridge]:
    b = ExecutorBridge()
    yield b
    assert b.shutdown(), "the loop thread did not stop"


def own_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name.startswith("requester-")]


# -- delivery and results ----------------------------------------------------------------


def test_signals_arrive_in_main_thread(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    seen_in_coroutine: list[threading.Thread] = []

    async def work(report: Callable[[object], None]) -> str:
        seen_in_coroutine.append(threading.current_thread())
        report("half")
        await asyncio.sleep(0.01)
        return "result"

    job = bridge.run(work)
    rec = Recorder(job)
    wait_done(job, rec, qtbot)

    assert rec.names == ["started", "progress", "finished"]
    assert rec.payload("finished") == "result"
    assert rec.payload("progress") == "half"
    main = QCoreApplication.instance().thread()  # type: ignore[union-attr]
    assert all(t is main for t in rec.threads)
    assert seen_in_coroutine[0] is bridge.loop_thread.thread
    assert seen_in_coroutine[0] is not threading.main_thread()


def test_factory_without_argument_is_allowed(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    job = bridge.run(lambda: nap(0, 7))
    rec = Recorder(job)
    wait_done(job, rec, qtbot)
    assert rec.payload("finished") == 7


def test_is_running_until_final_signal(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    job = bridge.run(lambda: nap(0.05))
    assert job.is_running
    states: list[bool] = []
    job.finished.connect(lambda _r: states.append(job.is_running))
    with qtbot.waitSignal(job.finished, timeout=WAIT_MS):
        pass
    assert states == [False]
    assert bridge.active_jobs == 0


def test_job_is_kept_alive_without_reference(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    seen: list[object] = []

    async def work(report: Callable[[object], None]) -> None:
        report(1)
        report(2)
        await asyncio.sleep(0.02)
        report(3)

    bridge.run(work, on_progress=seen.append)  # the Job is not stored anywhere
    gc.collect()
    wait_for(lambda: seen == [1, 2, 3] and bridge.active_jobs == 0, qtbot)


# -- progress ----------------------------------------------------------------------------


def test_progress_from_coroutine_and_blocking_function(
    bridge: ExecutorBridge, qtbot: QtBot
) -> None:
    got: list[object] = []
    threads: list[QThread] = []

    def on_progress(value: object) -> None:
        got.append(value)
        threads.append(QThread.currentThread())

    def blocking(report: Callable[[object], None]) -> str:
        report("from pool")  # a third thread, neither main nor loop
        return "done"

    async def work(report: Callable[[object], None]) -> str:
        report({"step": 1})
        return await bridge.loop_thread.run_blocking(blocking, report)

    job = bridge.run(work, on_progress=on_progress)
    rec = Recorder(job)
    wait_done(job, rec, qtbot)

    assert got == [{"step": 1}, "from pool"]
    assert [p for n, p in rec.events if n == "progress"] == got
    assert rec.payload("finished") == "done"
    main = QCoreApplication.instance().thread()  # type: ignore[union-attr]
    assert all(t is main for t in threads)


def test_error_in_on_progress_does_not_break_job(
    bridge: ExecutorBridge, qtbot: QtBot, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[object] = []

    def faulty(value: object) -> None:
        calls.append(value)
        raise ValueError("secret-token-123")

    async def work(report: Callable[[object], None]) -> str:
        for i in range(3):
            report(i)
        return "ok"

    with caplog.at_level(logging.WARNING, logger="requester.app.executor"):
        job = bridge.run(work, on_progress=faulty)
        rec = Recorder(job)
        wait_done(job, rec, qtbot)

    assert rec.names == ["started", "progress", "progress", "progress", "finished"]
    assert calls == [0, 1, 2]
    warnings_logged = [r for r in caplog.records if "on_progress" in r.getMessage()]
    assert len(warnings_logged) == 1  # once per job, not per value
    assert "ValueError" in warnings_logged[0].getMessage()
    assert "secret-token-123" not in warnings_logged[0].getMessage()


def test_progress_after_final_state_is_dropped(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    reports: list[Callable[[object], None]] = []

    async def work(report: Callable[[object], None]) -> None:
        reports.append(report)

    job = bridge.run(work)
    rec = Recorder(job)
    wait_done(job, rec, qtbot)
    reports[0]("late")  # from any thread, after the job has ended
    threading.Thread(target=reports[0], args=("late too",)).start()
    qtbot.wait(50)
    assert rec.names == ["started", "finished"]


# -- failures ----------------------------------------------------------------------------


def test_exception_reaches_failed_with_user_message(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    async def work() -> None:
        raise StorageError("disk is gone", user_message="Could not save the file.")

    job = bridge.run(work)
    rec = Recorder(job)
    wait_done(job, rec, qtbot)

    assert rec.names == ["started", "failed"]
    exc = rec.payload("failed")
    assert isinstance(exc, StorageError)
    assert exc.user_message == "Could not save the file."


def test_plain_exception_reaches_failed(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    async def work() -> None:
        await asyncio.sleep(0)
        raise ZeroDivisionError("boom")

    job = bridge.run(work)
    rec = Recorder(job)
    wait_done(job, rec, qtbot)
    assert isinstance(rec.payload("failed"), ZeroDivisionError)


def test_factory_errors_reach_failed(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    def broken_factory(report: Callable[[object], None]) -> None:
        raise RuntimeError("factory failed")

    job = bridge.run(broken_factory)  # type: ignore[arg-type]
    rec = Recorder(job)
    wait_done(job, rec, qtbot)
    assert isinstance(rec.payload("failed"), RuntimeError)

    job2 = bridge.run(lambda: 42)  # not awaitable
    rec2 = Recorder(job2)
    wait_done(job2, rec2, qtbot)
    assert isinstance(rec2.payload("failed"), TypeError)


def test_blocking_exception_and_result(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    def boom() -> None:
        raise RequesterError("bad", user_message="Bad thing.")

    ok = bridge.run_blocking(lambda a, b=0: threading.current_thread().name + str(a + b), 1, b=2)
    rec_ok = Recorder(ok)
    bad = bridge.run_blocking(boom)
    rec_bad = Recorder(bad)
    wait_done(ok, rec_ok, qtbot)
    wait_done(bad, rec_bad, qtbot)

    assert rec_ok.payload("finished").startswith("requester-blocking")
    assert rec_ok.payload("finished").endswith("3")
    assert rec_bad.payload("failed").user_message == "Bad thing."


# -- cancellation ------------------------------------------------------------------------


def test_cancel_sleeping_coroutine_is_fast(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    latencies: list[float] = []
    for _ in range(7):
        job = bridge.run(lambda: nap(60))
        rec = Recorder(job)
        wait_for(rec.has_started, qtbot)
        t0 = time.perf_counter()
        job.cancel()
        wait_for(rec.has_ended, qtbot)
        latencies.append(time.perf_counter() - t0)
        assert rec.names == ["started", "cancelled"]
        assert not job.is_running
    assert min(latencies) <= CANCEL_LATENCY, latencies


def test_cancelled_error_subclass_means_cancelled(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    class RequestCancelledLikeError(TransportError, asyncio.CancelledError):
        """Same shape as core.http.RequestCancelled: an error that is also a CancelledError."""

    assert issubclass(
        RequestCancelledLikeError, Exception
    )  # a generic "except Exception" would match

    async def work() -> None:
        raise RequestCancelledLikeError(TransportErrorKind.CANCELLED, "stop")

    job = bridge.run(work)
    rec = Recorder(job)
    wait_done(job, rec, qtbot)
    assert rec.names == ["started", "cancelled"]


def test_cancel_before_start(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    gate = threading.Event()
    in_gate = threading.Event()
    created: list[bool] = []

    async def hold_loop() -> None:
        in_gate.set()
        gate.wait(10)  # blocks the whole loop thread: whatever is queued cannot start

    holder = bridge.run(hold_loop)
    holder_rec = Recorder(holder)
    assert in_gate.wait(WAIT_MS / 1000)

    def factory() -> Any:
        created.append(True)
        return nap(0)

    job = bridge.run(factory)
    rec = Recorder(job)
    job.cancel()
    job.cancel()  # a repeated cancel is harmless
    gate.set()

    wait_done(job, rec, qtbot)
    wait_done(holder, holder_rec, qtbot)
    qtbot.wait(50)
    assert rec.names == ["cancelled"]  # no "started"
    assert created == []  # the coroutine was never even created
    assert holder_rec.names == ["started", "finished"]


def test_repeated_cancel_and_cancel_after_finish(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    job = bridge.run(lambda: nap(60))
    rec = Recorder(job)
    wait_for(lambda: "started" in rec.names, qtbot)
    for _ in range(5):
        job.cancel()
    wait_done(job, rec, qtbot)
    job.cancel()
    qtbot.wait(50)
    assert rec.terminal == ["cancelled"]

    done = bridge.run(lambda: nap(0, "x"))
    rec_done = Recorder(done)
    wait_done(done, rec_done, qtbot)
    done.cancel()
    qtbot.wait(50)
    assert rec_done.terminal == ["finished"]


def test_cancel_from_another_thread(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    job = bridge.run(lambda: nap(60))
    rec = Recorder(job)
    wait_for(lambda: "started" in rec.names, qtbot)
    t = threading.Thread(target=job.cancel)
    t.start()
    t.join()
    wait_done(job, rec, qtbot)
    assert rec.names == ["started", "cancelled"]


def test_cancel_finish_race_gives_exactly_one_final_signal(
    bridge: ExecutorBridge, qtbot: QtBot
) -> None:
    rng = random.Random(1)

    async def short() -> str:
        for _ in range(5):
            await asyncio.sleep(0)
        return "done"

    jobs: list[tuple[Job, Recorder]] = []
    for _ in range(150):
        job = bridge.run(short)
        jobs.append((job, Recorder(job)))
        for _ in range(rng.randrange(0, 4000)):  # let the job get a random head start
            pass
        job.cancel()
    wait_for(lambda: all(rec.terminal for _, rec in jobs), qtbot)
    qtbot.wait(50)
    for job, rec in jobs:
        assert len(rec.terminal) == 1, rec.names
        assert rec.terminal[0] in ("finished", "cancelled")
        assert rec.names[-1] == rec.terminal[0]  # nothing after the final signal
        assert not job.is_running
    assert bridge.active_jobs == 0


def test_coroutine_cleanup_runs_before_cancelled(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    cleaned = threading.Event()

    async def work() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.05)  # async cleanup (closing a connection, say)
            cleaned.set()

    job = bridge.run(work)
    rec = Recorder(job)
    wait_for(lambda: "started" in rec.names, qtbot)
    job.cancel()
    wait_for(lambda: bool(rec.terminal), qtbot)
    assert cleaned.is_set()  # "cancelled" means the coroutine really ended
    assert rec.terminal == ["cancelled"]


# -- parallelism -------------------------------------------------------------------------


def test_fifty_parallel_jobs(qapp: QCoreApplication, qtbot: QtBot) -> None:
    before = set(own_threads())
    bridge = ExecutorBridge()
    results: dict[int, object] = {}
    started = time.perf_counter()
    jobs = []
    for i in range(50):
        job = bridge.run(functools.partial(nap, 0.2, i))
        job.finished.connect(lambda value, i=i: results.__setitem__(i, value))
        jobs.append(job)
    wait_for(lambda: len(results) == 50, qtbot)
    elapsed = time.perf_counter() - started

    assert results == {i: i for i in range(50)}
    assert elapsed < 5.0  # sequential execution would take 10 s
    assert bridge.shutdown()
    wait_for(lambda: set(own_threads()) <= before, qtbot)


# -- shutdown ----------------------------------------------------------------------------


def test_shutdown_cancels_running_jobs_and_leaves_no_threads(
    qapp: QCoreApplication, qtbot: QtBot
) -> None:
    before = set(own_threads())
    bridge = ExecutorBridge()
    recs = []
    for _ in range(10):
        job = bridge.run(lambda: nap(60))
        recs.append(Recorder(job))
    wait_for(lambda: all("started" in r.names for r in recs), qtbot)

    t0 = time.perf_counter()
    assert bridge.shutdown() is True
    assert time.perf_counter() - t0 < 3.0

    wait_for(lambda: all(r.terminal for r in recs), qtbot)
    assert all(r.names == ["started", "cancelled"] for r in recs)
    assert bridge.active_jobs == 0
    wait_for(lambda: set(own_threads()) <= before, qtbot)
    assert bridge.shutdown() is True  # idempotent


def test_shutdown_with_job_not_started_yet(qapp: QCoreApplication, qtbot: QtBot) -> None:
    bridge = ExecutorBridge()
    gate = threading.Event()
    in_gate = threading.Event()

    async def hold_loop() -> None:
        in_gate.set()
        gate.wait(10)  # blocks the loop thread, so the next job cannot start

    holder = Recorder(bridge.run(hold_loop))
    assert in_gate.wait(WAIT_MS / 1000)
    waiting = Recorder(bridge.run(lambda: nap(60)))
    threading.Timer(0.2, gate.set).start()
    assert bridge.shutdown()
    wait_for(lambda: bool(waiting.terminal) and bool(holder.terminal), qtbot)
    assert waiting.terminal == ["cancelled"]
    assert holder.terminal[0] in ("finished", "cancelled")


def test_use_after_stop_is_a_clear_error(qapp: QCoreApplication) -> None:
    bridge = ExecutorBridge()
    assert bridge.shutdown()

    with pytest.raises(ExecutorStoppedError) as info:
        bridge.run(lambda: nap(0))
    assert info.value.user_message

    with pytest.raises(ExecutorStoppedError):
        bridge.run_blocking(lambda: 1)

    loop_thread = bridge.loop_thread
    coro = nap(0)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # "coroutine ... was never awaited" must not appear
        with pytest.raises(ExecutorStoppedError):
            loop_thread.submit(coro)
        del coro
        gc.collect()
    with pytest.raises(ExecutorStoppedError):
        loop_thread.start()
    assert not loop_thread.is_running


def test_loop_thread_standalone(qapp: QCoreApplication) -> None:
    lt = AsyncLoopThread(name="requester-test-loop")
    assert not lt.is_running
    with pytest.raises(ExecutorStoppedError):
        lt.submit(nap(0))
    lt.start()
    lt.start()  # idempotent
    assert lt.is_running

    async def where() -> tuple[str, int]:
        return threading.current_thread().name, await lt.run_blocking(lambda x: x * 2, 21)

    name, doubled = lt.submit(where()).result(timeout=5)
    assert name == "requester-test-loop"
    assert doubled == 42
    assert lt.stop() is True
    assert lt.stop() is True
    assert lt.thread is not None and not lt.thread.is_alive()


def test_loop_thread_stop_before_start_and_from_loop_thread(qapp: QCoreApplication) -> None:
    never_started = AsyncLoopThread()
    assert never_started.stop() is True
    with pytest.raises(ExecutorStoppedError):
        never_started.start()

    lt = AsyncLoopThread()
    lt.start()

    async def stop_myself() -> None:
        lt.stop()

    with pytest.raises(RuntimeError, match="loop thread"):
        lt.submit(stop_myself()).result(timeout=5)
    assert lt.stop()


def test_loop_setup_hook_runs_in_loop_thread(qapp: QCoreApplication) -> None:
    seen: list[threading.Thread] = []
    lt = AsyncLoopThread(loop_setup=lambda loop: seen.append(threading.current_thread()))
    lt.start()
    try:
        assert seen == [lt.thread]
    finally:
        assert lt.stop()


def test_stubborn_task_is_reported_not_abandoned(
    qapp: QCoreApplication, caplog: pytest.LogCaptureFixture
) -> None:
    lt = AsyncLoopThread()
    lt.start()
    release = threading.Event()
    running = threading.Event()

    async def stubborn() -> None:
        running.set()
        while not release.is_set():
            with contextlib.suppress(asyncio.CancelledError):  # ignores the cancellation
                await asyncio.sleep(0.01)

    lt.submit(stubborn())
    assert running.wait(5)
    with caplog.at_level(logging.WARNING, logger="requester.app.executor"):
        assert lt.stop(timeout=1.0) is False
    assert any("ignored cancellation" in r.getMessage() for r in caplog.records)

    release.set()  # the task ends at last: the loop closes cleanly
    assert lt.thread is not None
    lt.thread.join(5)
    assert not lt.thread.is_alive()


def test_run_requires_main_thread(bridge: ExecutorBridge) -> None:
    errors: list[BaseException] = []

    def attempt() -> None:
        try:
            bridge.run(lambda: nap(0))
        except BaseException as exc:
            errors.append(exc)

    t = threading.Thread(target=attempt)
    t.start()
    t.join()
    assert len(errors) == 1
    assert isinstance(errors[0], RuntimeError)
    assert "main thread" in str(errors[0])


def test_deleted_job_does_not_break_the_loop(bridge: ExecutorBridge, qtbot: QtBot) -> None:
    gate = threading.Event()

    async def work() -> str:
        await asyncio.get_running_loop().run_in_executor(None, gate.wait, 10)
        return "late"

    job = bridge.run(work)
    rec = Recorder(job)
    wait_for(lambda: "started" in rec.names, qtbot)
    shiboken6.delete(job)  # the UI is gone while the job still runs
    gate.set()
    # the loop thread tries to post to the deleted object; it must neither crash nor hang
    after = bridge.run(lambda: nap(0, "alive"))
    rec_after = Recorder(after)
    wait_done(after, rec_after, qtbot)
    assert rec_after.payload("finished") == "alive"


# -- no leaks or noise -------------------------------------------------------------------


@pytest.mark.filterwarnings("error")
def test_no_pending_task_or_resource_warnings(
    qapp: QCoreApplication, qtbot: QtBot, caplog: pytest.LogCaptureFixture
) -> None:
    handler_calls: list[dict[str, Any]] = []

    def setup(loop: asyncio.AbstractEventLoop) -> None:
        loop.set_exception_handler(lambda _loop, context: handler_calls.append(context))

    before = set(own_threads())
    loop_thread = AsyncLoopThread(loop_setup=setup)
    bridge = ExecutorBridge(loop_thread)
    recs = []

    async def failing() -> None:
        raise ValueError("x")

    for i in range(30):
        job = bridge.run(functools.partial(nap, 0.01 * (i % 3), i))
        recs.append(Recorder(job))
    for _ in range(10):
        recs.append(Recorder(bridge.run(failing)))
    for _ in range(10):
        recs.append(Recorder(bridge.run(lambda: nap(60))))
    for _ in range(5):
        recs.append(Recorder(bridge.run_blocking(time.sleep, 0.01)))
    qtbot.wait(100)

    with caplog.at_level(logging.WARNING):
        assert bridge.shutdown()
        assert loop_thread.is_running  # a loop thread passed in is not owned by the bridge
        assert loop_thread.stop()
    wait_for(lambda: all(r.terminal for r in recs), qtbot)
    wait_for(lambda: set(own_threads()) <= before, qtbot)
    recs.clear()
    gc.collect()
    gc.collect()

    assert handler_calls == []
    assert not [r for r in caplog.records if "destroyed" in r.getMessage()]
    assert not [r for r in caplog.records if r.name == "asyncio" and r.levelno >= logging.ERROR]
