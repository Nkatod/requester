"""ErrorReporter: sys / threading / asyncio hooks, log entry, signal, redaction."""

import asyncio
import logging
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from requester.app.errors import ErrorReport, ErrorReporter, build_report
from requester.app.logging_setup import setup_logging
from requester.core.errors import RequesterError, StorageError


@pytest.fixture
def reporter() -> Iterator[ErrorReporter]:
    rep = ErrorReporter()
    yield rep
    rep.uninstall()


def raise_and_capture(exc: BaseException) -> tuple[type[BaseException], BaseException, object]:
    try:
        raise exc
    except BaseException:
        info = sys.exc_info()
        assert info[0] is not None
        assert info[1] is not None
        return info[0], info[1], info[2]


def collect(reporter: ErrorReporter) -> list[ErrorReport]:
    reports: list[ErrorReport] = []
    reporter.unhandled_error.connect(reports.append)
    return reports


def test_excepthook_logs_and_emits_report(
    reporter: ErrorReporter, caplog: pytest.LogCaptureFixture
) -> None:
    reports = collect(reporter)
    reporter.install()
    exc_type, exc, tb = raise_and_capture(ValueError("something broke"))
    with caplog.at_level(logging.ERROR):
        sys.excepthook(exc_type, exc, tb)  # type: ignore[arg-type]
    (report,) = reports
    assert report.source == "main"
    assert report.exception_type == "ValueError"
    assert report.summary == "Unexpected error: ValueError: something broke"
    assert "Traceback" in report.details
    assert "Requester " in report.details  # environment header
    assert "Unhandled exception" in caplog.text


def test_requester_error_uses_user_message_and_details(reporter: ErrorReporter) -> None:
    reports = collect(reporter)
    reporter.install()
    err = StorageError("low level", user_message="Could not save the collection.", details="E123")
    sys.excepthook(*raise_and_capture(err))  # type: ignore[arg-type]
    (report,) = reports
    assert report.summary == "Could not save the collection."
    assert "E123" in report.details


def test_secrets_are_masked_in_summary_details_and_log(
    reporter: ErrorReporter, tmp_path: Path
) -> None:
    log_file = tmp_path / "e.log"
    handle = setup_logging(log_file)
    try:
        reports = collect(reporter)
        reporter.install()
        err = ValueError("failed with Authorization: Bearer LEAK-12345678")
        sys.excepthook(*raise_and_capture(err))  # type: ignore[arg-type]
        for h in handle.handlers:
            h.flush()
    finally:
        handle.shutdown()
    (report,) = reports
    assert "LEAK-12345678" not in report.summary
    assert "LEAK-12345678" not in report.details
    assert "LEAK-12345678" not in report.copy_text()
    assert "LEAK-12345678" not in log_file.read_text(encoding="utf-8")


def test_uninstall_restores_previous_hooks(reporter: ErrorReporter) -> None:
    before = (sys.excepthook, threading.excepthook)
    reporter.install()
    reporter.install()  # idempotent
    assert sys.excepthook is not before[0]
    assert threading.excepthook is not before[1]
    reporter.uninstall()
    reporter.uninstall()
    assert (sys.excepthook, threading.excepthook) == before


def test_exception_in_a_worker_thread_is_reported(reporter: ErrorReporter, qtbot: QtBot) -> None:
    reporter.install()

    def work() -> None:
        raise RuntimeError("thread failure")

    thread = threading.Thread(target=work, name="worker-42")
    with qtbot.waitSignal(reporter.unhandled_error, timeout=3000) as blocker:
        thread.start()
        thread.join()
    report: ErrorReport = blocker.args[0]
    assert report.source == "thread"
    assert "thread failure" in report.summary
    assert "worker-42" in report.details


def test_signal_from_a_thread_is_delivered_in_the_main_thread(
    reporter: ErrorReporter, qtbot: QtBot
) -> None:
    reporter.install()
    delivered_in: list[threading.Thread] = []
    reporter.unhandled_error.connect(lambda _r: delivered_in.append(threading.current_thread()))
    thread = threading.Thread(target=lambda: 1 / 0)
    with qtbot.waitSignal(reporter.unhandled_error, timeout=3000):
        thread.start()
        thread.join()
    qtbot.waitUntil(lambda: bool(delivered_in), timeout=3000)
    assert delivered_in == [threading.main_thread()]


def test_system_exit_in_a_thread_is_not_an_error(reporter: ErrorReporter, qtbot: QtBot) -> None:
    reports = collect(reporter)
    reporter.install()
    thread = threading.Thread(target=lambda: sys.exit(0))
    thread.start()
    thread.join()
    qtbot.wait(50)
    assert reports == []


def test_keyboard_interrupt_goes_to_the_previous_hook(
    reporter: ErrorReporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[type[BaseException]] = []
    monkeypatch.setattr(sys, "excepthook", lambda t, e, tb: seen.append(t))
    reports = collect(reporter)
    reporter.install()
    sys.excepthook(*raise_and_capture(KeyboardInterrupt()))  # type: ignore[arg-type]
    assert seen == [KeyboardInterrupt]
    assert reports == []


def test_asyncio_loop_exceptions_are_reported(reporter: ErrorReporter) -> None:
    reports = collect(reporter)
    loop = asyncio.new_event_loop()
    try:
        reporter.attach_loop(loop)

        def boom() -> None:
            raise KeyError("in callback")

        loop.call_soon(boom)
        loop.run_until_complete(asyncio.sleep(0.01))
    finally:
        loop.close()
    (report,) = reports
    assert report.source == "asyncio"
    assert "KeyError" in report.summary
    assert "boom" in report.details


def test_asyncio_message_without_exception_is_only_logged(
    reporter: ErrorReporter, caplog: pytest.LogCaptureFixture
) -> None:
    reports = collect(reporter)
    loop = asyncio.new_event_loop()
    try:
        reporter.attach_loop(loop)
        with caplog.at_level(logging.ERROR):
            loop.call_exception_handler({"message": "Task was destroyed but it is pending"})
    finally:
        loop.close()
    assert reports == []
    assert "Task was destroyed" in caplog.text


def test_report_method_reports_a_caught_exception(reporter: ErrorReporter) -> None:
    reports = collect(reporter)
    try:
        raise RuntimeError("handled elsewhere")
    except RuntimeError as exc:
        reporter.report(exc, source="asyncio", note="job 7")
    assert reports[0].source == "asyncio"
    assert "job 7" in reports[0].details


def test_failing_subscriber_does_not_cause_recursion(
    reporter: ErrorReporter, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[str] = []

    def bad(_report: object) -> None:
        calls.append("bad")
        raise RuntimeError("subscriber bug")

    reporter.unhandled_error.connect(bad)
    good = collect(reporter)
    reporter.install()
    with caplog.at_level(logging.ERROR):
        sys.excepthook(*raise_and_capture(ValueError("x")))  # type: ignore[arg-type]
    assert calls == ["bad"]  # the failure of the subscriber was not reported again
    assert len(good) == 1
    assert "Error while reporting an error" in caplog.text


def test_build_report_long_summary_is_truncated() -> None:
    exc = RequesterError(user_message="x" * 1000)
    report = build_report(RequesterError, exc, None, source="main")
    assert len(report.summary) == 300
