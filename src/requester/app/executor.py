"""Asynchronous work off the UI thread: ``AsyncLoopThread``, ``Job`` and ``ExecutorBridge``.

One ``AsyncLoopThread`` per application runs an asyncio loop (docs/ARCHITECTURE.md section 5,
ADR-006). ``ExecutorBridge.run`` starts a coroutine in that loop and returns a ``Job``: a
``QObject`` that lives in the main thread and reports through signals. Everything that
touches the UI is delivered by a queued connection, so slots of ``Job`` signals always run
in the main thread, whichever thread produced the event. Only ``PySide6.QtCore`` is used.

Results, progress values and exceptions cross the thread boundary as they are: the code that
produces them must hand over immutable objects or copies (``model_copy(deep=True)``).
Secrets are never logged here; only exception type names reach the log.
"""

import asyncio
import concurrent.futures
import enum
import functools
import inspect
import logging
import os
import threading
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, Qt, QThread, Signal, Slot

from requester.core.errors import RequesterError

__all__ = [
    "AsyncLoopThread",
    "CoroFactory",
    "ExecutorBridge",
    "ExecutorStoppedError",
    "Job",
    "ProgressCallback",
]

_log = logging.getLogger(__name__)

DEFAULT_STOP_TIMEOUT = 3.0
_START_TIMEOUT = 10.0

type ProgressCallback = Callable[[object], None]
"""Thread-safe ``report(value)``: the value is delivered to ``Job.progress`` in the main thread."""

type CoroFactory = Callable[..., Awaitable[Any]]
"""``factory(report)`` (or ``factory()``) called in the loop thread; returns an awaitable."""


class ExecutorStoppedError(RequesterError):
    """The executor is stopped (or was never started): no more work is accepted."""

    default_user_message = "The application is shutting down."


class _LoopState(enum.Enum):
    NEW = enum.auto()
    RUNNING = enum.auto()
    STOPPING = enum.auto()
    STOPPED = enum.auto()


class AsyncLoopThread:
    """An asyncio event loop in its own thread (one per application).

    ``start`` launches the thread and returns when the loop is running; ``stop`` cancels every
    task, waits for them and closes the loop. A stopped instance cannot be restarted.
    ``submit`` and ``stop`` may be called from any thread except the loop thread for ``stop``.

    Args:
        name: thread name.
        loop_setup: called in the loop thread before the loop runs (for example
            ``error_reporter.attach_loop``).
    """

    def __init__(
        self,
        *,
        name: str = "requester-async-loop",
        loop_setup: Callable[[asyncio.AbstractEventLoop], None] | None = None,
    ) -> None:
        self._name = name
        self._loop_setup = loop_setup
        self._lock = threading.Lock()
        self._state = _LoopState.NEW
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._ready = threading.Event()
        self._stop_event: asyncio.Event | None = None
        self._grace = DEFAULT_STOP_TIMEOUT
        self._startup_error: BaseException | None = None

    # -- state ---------------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """Whether the loop runs and accepts new work."""
        return self._state is _LoopState.RUNNING

    @property
    def loop(self) -> asyncio.AbstractEventLoop | None:
        """The event loop (``None`` before :meth:`start`); use only thread-safe calls on it."""
        return self._loop

    @property
    def thread(self) -> threading.Thread | None:
        """The loop thread (``None`` before :meth:`start`)."""
        return self._thread

    # -- lifecycle -----------------------------------------------------------------------

    def start(self) -> None:
        """Start the thread and wait until the loop is running (idempotent).

        Raises:
            ExecutorStoppedError: the instance was already stopped.
            RuntimeError: the loop thread failed to start.
        """
        with self._lock:
            if self._state is _LoopState.RUNNING:
                return
            if self._state is not _LoopState.NEW:
                raise ExecutorStoppedError("AsyncLoopThread cannot be restarted after stop()")
            self._state = _LoopState.RUNNING
            self._pool = concurrent.futures.ThreadPoolExecutor(
                max_workers=min(32, (os.cpu_count() or 1) + 4),
                thread_name_prefix="requester-blocking",
            )
            self._thread = threading.Thread(target=self._thread_main, name=self._name, daemon=True)
            self._thread.start()
        if not self._ready.wait(_START_TIMEOUT) or self._startup_error is not None:
            with self._lock:
                self._state = _LoopState.STOPPED
            raise RuntimeError("The asyncio loop thread did not start") from self._startup_error

    def stop(self, timeout: float = DEFAULT_STOP_TIMEOUT) -> bool:
        """Cancel all tasks, wait for the thread and close the loop (idempotent).

        New work is refused from the moment this is called. Returns ``True`` when the thread
        finished within ``timeout`` seconds; ``False`` means some task ignored its
        cancellation (logged; the daemon thread is left behind).

        Raises:
            RuntimeError: called from the loop thread itself.
        """
        thread = self._thread
        if thread is not None and threading.current_thread() is thread:
            raise RuntimeError("AsyncLoopThread.stop() cannot be called from the loop thread")
        with self._lock:
            state = self._state
            if state is _LoopState.NEW:
                self._state = _LoopState.STOPPED
                return True
            if state is _LoopState.RUNNING:
                self._state = _LoopState.STOPPING
                self._grace = max(timeout - 0.5, 0.1)
                loop, event = self._loop, self._stop_event
                if loop is not None and event is not None:
                    try:
                        loop.call_soon_threadsafe(event.set)
                    except RuntimeError:  # the loop is already closed
                        _log.debug("loop closed before stop was requested")
        if thread is None:
            return True
        thread.join(timeout)
        if thread.is_alive():
            _log.warning("Async loop thread did not stop within %.1f s", timeout)
            return False
        with self._lock:
            self._state = _LoopState.STOPPED
        return True

    # -- work ----------------------------------------------------------------------------

    def submit[T](self, coro: Coroutine[Any, Any, T]) -> concurrent.futures.Future[T]:
        """Run ``coro`` in the loop; the returned future completes with its outcome.

        Raises:
            ExecutorStoppedError: the loop is not running (the coroutine is closed unused).
        """
        with self._lock:
            loop = self._loop
            if self._state is not _LoopState.RUNNING or loop is None:
                coro.close()
                raise ExecutorStoppedError("The async executor is not running")
            return asyncio.run_coroutine_threadsafe(coro, loop)

    async def run_blocking[**P, T](
        self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs
    ) -> T:
        """Run the blocking ``fn(*args)`` in the thread pool; ``await`` it inside the loop.

        Cancelling the awaiting task abandons the result; ``fn`` itself cannot be interrupted.

        Raises:
            ExecutorStoppedError: the executor is stopped.
        """
        pool = self._pool
        if self._state is not _LoopState.RUNNING or pool is None:
            raise ExecutorStoppedError("The async executor is not running")
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(pool, functools.partial(fn, *args, **kwargs))

    def call_soon_threadsafe(self, callback: Callable[[], None]) -> bool:
        """Schedule ``callback`` in the loop; ``False`` if the loop is gone."""
        loop = self._loop
        if loop is None:
            return False
        try:
            loop.call_soon_threadsafe(callback)
        except RuntimeError:
            return False
        return True

    # -- loop thread ---------------------------------------------------------------------

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        try:
            if self._pool is not None:
                loop.set_default_executor(self._pool)  # DNS and run_blocking share one pool
            if self._loop_setup is not None:
                self._loop_setup(loop)
            self._loop = loop
            loop.run_until_complete(self._serve())
            loop.run_until_complete(loop.shutdown_asyncgens())
        except BaseException as exc:  # includes failures before the loop ran
            self._startup_error = exc
            _log.error("Async loop thread crashed: %s", type(exc).__name__, exc_info=True)
        finally:
            with self._lock:
                self._state = _LoopState.STOPPED
            if self._pool is not None:
                self._pool.shutdown(wait=False, cancel_futures=True)
            self._ready.set()  # no-op if already set; unblocks start() after an early failure
            loop.close()

    async def _serve(self) -> None:
        self._stop_event = asyncio.Event()
        self._ready.set()
        await self._stop_event.wait()
        await self._cancel_all_tasks()

    async def _cancel_all_tasks(self) -> None:
        me = asyncio.current_task()
        loop = asyncio.get_running_loop()
        deadline: float | None = loop.time() + self._grace
        while True:
            tasks = [t for t in asyncio.all_tasks() if t is not me and not t.done()]
            if not tasks:
                return
            for task in tasks:
                task.cancel()
            timeout = None if deadline is None else max(deadline - loop.time(), 0.0)
            _done, pending = await asyncio.wait(tasks, timeout=timeout)
            if pending and deadline is not None:
                # stop() has given up by now; keep the loop alive until they end rather than
                # closing it under pending tasks ("Task was destroyed but it is pending")
                _log.warning("%d task(s) ignored cancellation at shutdown", len(pending))
                deadline = None


def _cancel_task(task: asyncio.Task[Any]) -> None:
    task.cancel()


class _JobState(enum.Enum):
    PENDING = enum.auto()
    RUNNING = enum.auto()
    DONE = enum.auto()


class Job(QObject):
    """One unit of asynchronous work; create it with :meth:`ExecutorBridge.run`.

    Signals (always delivered in the main thread, in this order per job):
        started(): the coroutine began running.
        progress(object): a value passed to the ``report`` callback.
        finished(object): the coroutine returned; the argument is its result.
        failed(object): the coroutine raised ``Exception``; the argument is the exception
            (``RequesterError`` carries ``user_message``).
        cancelled(): the job was cancelled (``cancel`` or shutdown), or the coroutine raised
            ``asyncio.CancelledError`` or a subclass.

    Exactly one of ``finished``, ``failed`` and ``cancelled`` is emitted per job, and nothing
    after it. A job cancelled before it started never emits ``started``.
    """

    started = Signal()
    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(object)
    cancelled = Signal()
    _posted = Signal(str, object)  # loop thread -> main thread (queued)

    def __init__(
        self,
        loop_thread: AsyncLoopThread,
        on_progress: ProgressCallback | None = None,
        on_settled: Callable[[Job], None] | None = None,
    ) -> None:
        super().__init__()
        self._loop_thread = loop_thread
        self._on_progress = on_progress
        self._on_settled = on_settled
        self._progress_failed = False
        self._lock = threading.Lock()
        self._state = _JobState.PENDING
        self._cancel_requested = False
        self._task: asyncio.Task[Any] | None = None
        self._future: concurrent.futures.Future[None] | None = None
        self._posted.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    @property
    def is_running(self) -> bool:
        """``True`` from submission until the job reached a final state (any thread)."""
        return self._state is not _JobState.DONE

    def cancel(self) -> None:
        """Ask the job to stop; ``cancelled`` follows once the coroutine has unwound.

        Safe from any thread, repeatable and harmless on a finished job.
        """
        with self._lock:
            if self._state is _JobState.DONE or self._cancel_requested:
                return
            self._cancel_requested = True
            task, future = self._task, self._future
        if task is not None:
            self._loop_thread.call_soon_threadsafe(functools.partial(_cancel_task, task))
        elif future is not None:
            future.cancel()  # not started yet: also cancels the pending task creation

    # -- loop thread ---------------------------------------------------------------------

    def _attach(self, future: concurrent.futures.Future[None]) -> None:
        with self._lock:
            self._future = future
        future.add_done_callback(self._on_future_done)

    def _on_future_done(self, future: concurrent.futures.Future[None]) -> None:
        # Backstop for outcomes the runner could not report (cancelled before its first step).
        if future.cancelled():
            self._settle("cancelled")
        elif (exc := future.exception()) is not None:
            if isinstance(exc, asyncio.CancelledError):
                self._settle("cancelled")
            else:
                self._settle("failed", exc)

    async def _execute(self, factory: CoroFactory) -> None:
        with self._lock:
            if self._state is not _JobState.PENDING or self._cancel_requested:
                self._settle_locked("cancelled", None)
                return
            self._state = _JobState.RUNNING
            self._task = asyncio.current_task()
            self._post("started", None)
        try:
            result = await self._call_factory(factory)
        except asyncio.CancelledError:
            self._settle("cancelled")
        except Exception as exc:
            _log.debug("Job failed: %s", type(exc).__name__)
            self._settle("failed", exc)
        else:
            self._settle("finished", result)

    def _call_factory(self, factory: CoroFactory) -> Awaitable[Any]:
        try:
            inspect.signature(factory).bind(self._report)
        except TypeError, ValueError:
            return factory()
        return factory(self._report)

    def _report(self, value: object) -> None:
        """The ``report`` callback: thread-safe, never raises, ignored once the job is done."""
        with self._lock:
            if self._state is _JobState.RUNNING:
                self._post("progress", value)

    def _settle(self, kind: str, payload: object = None) -> None:
        with self._lock:
            self._settle_locked(kind, payload)

    def _settle_locked(self, kind: str, payload: object) -> None:
        if self._state is _JobState.DONE:
            return
        self._state = _JobState.DONE
        self._post(kind, payload)

    def _post(self, kind: str, payload: object) -> None:
        try:
            self._posted.emit(kind, payload)
        except RuntimeError:  # the QObject was deleted: nobody listens any more
            _log.debug("Job %s dropped: object deleted", kind)

    # -- main thread ---------------------------------------------------------------------

    @Slot(str, object)
    def _deliver(self, kind: str, payload: object) -> None:
        match kind:
            case "started":
                self.started.emit()
            case "progress":
                self.progress.emit(payload)
                self._call_on_progress(payload)
            case "finished":
                self.finished.emit(payload)
            case "failed":
                self.failed.emit(payload)
            case "cancelled":
                self.cancelled.emit()
        if kind in ("finished", "failed", "cancelled") and self._on_settled is not None:
            self._on_settled(self)

    def _call_on_progress(self, value: object) -> None:
        if self._on_progress is None:
            return
        try:
            self._on_progress(value)
        except Exception as exc:  # a faulty callback must not break the job
            if not self._progress_failed:
                self._progress_failed = True
                _log.warning("on_progress callback failed: %s", type(exc).__name__, exc_info=True)


class ExecutorBridge:
    """Starts coroutines and blocking functions off the UI thread and returns ``Job`` objects.

    Create and use it in the main thread (it needs a ``QCoreApplication``). The bridge keeps
    every unfinished job alive, so callers may drop their reference and still get the signals.

    Args:
        loop_thread: an ``AsyncLoopThread``; by default a new one is created and started
            (and stopped by :meth:`shutdown`). A passed one is started if needed but left
            running by :meth:`shutdown`.
    """

    def __init__(self, loop_thread: AsyncLoopThread | None = None) -> None:
        self._owns_loop = loop_thread is None
        self._loop_thread = loop_thread if loop_thread is not None else AsyncLoopThread()
        self._loop_thread.start()
        self._jobs: set[Job] = set()
        self._closed = False

    @property
    def loop_thread(self) -> AsyncLoopThread:
        """The underlying loop thread."""
        return self._loop_thread

    @property
    def active_jobs(self) -> int:
        """Number of jobs that have not delivered their final signal yet."""
        return len(self._jobs)

    def run(self, coro_factory: CoroFactory, *, on_progress: ProgressCallback | None = None) -> Job:
        """Run ``coro_factory(report)`` in the loop and return its ``Job``.

        The factory is called in the loop thread, so a job cancelled before it started never
        creates a coroutine. ``report(value)`` is thread-safe and may be called from the
        coroutine or from functions it hands to ``run_blocking``; each value arrives in the
        main thread as ``Job.progress`` and, if given, as ``on_progress(value)`` (errors in
        ``on_progress`` are logged and ignored). A factory taking no argument is allowed.

        Raises:
            ExecutorStoppedError: after :meth:`shutdown`.
            RuntimeError: not called from the main (GUI) thread.
        """
        self._check_main_thread()
        if self._closed:
            raise ExecutorStoppedError("The executor has been shut down")
        job = Job(self._loop_thread, on_progress, self._job_settled)
        self._jobs.add(job)
        try:
            job._attach(self._loop_thread.submit(job._execute(coro_factory)))
        except BaseException:
            self._jobs.discard(job)
            raise
        return job

    def run_blocking[**P, T](
        self,
        fn: Callable[P, T],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Job:
        """Run the blocking ``fn(*args, **kwargs)`` in the thread pool; the result arrives
        in ``Job.finished`` (an exception in ``Job.failed``)."""
        loop_thread = self._loop_thread

        def factory() -> Awaitable[T]:
            return loop_thread.run_blocking(fn, *args, **kwargs)

        return self.run(factory)

    def shutdown(self, timeout: float = DEFAULT_STOP_TIMEOUT) -> bool:
        """Cancel every job, stop the loop thread (if owned) and refuse new work (idempotent).

        Jobs that were running end with ``cancelled`` (delivered when the main event loop runs).
        Returns ``False`` if the loop thread did not stop within ``timeout``.
        """
        self._closed = True
        jobs = list(self._jobs)
        for job in jobs:
            job.cancel()
        stopped = self._loop_thread.stop(timeout) if self._owns_loop else True
        for job in jobs:  # whatever a stubborn coroutine left unreported
            job._settle("cancelled")
        return stopped

    def _job_settled(self, job: Job) -> None:
        self._jobs.discard(job)

    @staticmethod
    def _check_main_thread() -> None:
        app = QCoreApplication.instance()
        if app is None:
            raise RuntimeError("ExecutorBridge needs a QCoreApplication")
        if QThread.currentThread() is not app.thread():
            raise RuntimeError("ExecutorBridge.run must be called from the main thread")
