"""Global handling of unhandled exceptions (docs/ARCHITECTURE.md section 8).

``ErrorReporter`` hooks ``sys.excepthook`` (also what PySide6 calls for an exception in a
slot), ``threading.excepthook`` and the exception handler of asyncio loops. Every unhandled
exception is written to the log and announced with the ``unhandled_error`` signal; the UI
(``requester.ui.dialogs.error_dialog``) subscribes to it. This module has no widgets.
"""

import asyncio
import contextlib
import logging
import platform
import sys
import threading
import traceback
from dataclasses import dataclass
from types import TracebackType
from typing import Any

from PySide6.QtCore import QObject, Signal

import requester
from requester.app.logging_setup import redact
from requester.core.errors import RequesterError

__all__ = ["ErrorReport", "ErrorReporter"]

_log = logging.getLogger(__name__)
_MAX_SUMMARY_LENGTH = 300


@dataclass(slots=True, frozen=True)
class ErrorReport:
    """One unhandled exception, ready to show and to copy (secrets already masked)."""

    summary: str  # short text for the dialog
    details: str  # technical text: environment header and traceback
    source: str  # "main", "thread" or "asyncio"
    exception_type: str

    def copy_text(self) -> str:
        """Text for the "Copy details" button."""
        return f"{self.summary}\n\n{self.details}"


def _environment_header() -> str:
    return (
        f"Requester {requester.__version__}, Python {platform.python_version()}, "
        f"{platform.platform()}"
    )


def build_report(
    exc_type: type[BaseException],
    exc: BaseException | None,
    tb: TracebackType | None,
    *,
    source: str,
    note: str = "",
) -> ErrorReport:
    """Build an :class:`ErrorReport` (all text passed through the redaction filter)."""
    if isinstance(exc, RequesterError):
        summary = exc.user_message
        extra = f"\n{exc.details}" if exc.details else ""
    else:
        text = str(exc).strip().splitlines()[0] if exc is not None and str(exc).strip() else ""
        summary = f"Unexpected error: {exc_type.__name__}" + (f": {text}" if text else "")
        extra = ""
    lines = traceback.format_exception(exc_type, exc, tb)
    parts = [_environment_header(), f"Source: {source}"]
    if note:
        parts.append(note)
    parts.append("".join(lines).rstrip() + extra)
    return ErrorReport(
        summary=redact(summary)[:_MAX_SUMMARY_LENGTH],
        details=redact("\n".join(parts)),
        source=source,
        exception_type=exc_type.__name__,
    )


class ErrorReporter(QObject):
    """Turns unhandled exceptions into a log entry and an ``unhandled_error`` signal.

    Create it in the main thread. ``install`` replaces ``sys.excepthook`` and
    ``threading.excepthook``; ``uninstall`` puts the previous hooks back. Event loops are
    hooked with :meth:`attach_loop`. The signal carries an :class:`ErrorReport`.
    """

    unhandled_error = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._installed = False
        self._prev_sys_hook = sys.excepthook
        self._prev_thread_hook = threading.excepthook
        self._sys_hook = self._on_sys_exception
        self._thread_hook = self._on_thread_exception
        self._busy = threading.local()  # re-entrancy guard of _handle

    def install(self) -> None:
        """Hook ``sys.excepthook`` and ``threading.excepthook`` (idempotent)."""
        if self._installed:
            return
        self._prev_sys_hook = sys.excepthook
        self._prev_thread_hook = threading.excepthook
        sys.excepthook = self._sys_hook
        threading.excepthook = self._thread_hook
        self._installed = True

    def uninstall(self) -> None:
        """Restore the hooks that were active before :meth:`install`."""
        if not self._installed:
            return
        if sys.excepthook is self._sys_hook:
            sys.excepthook = self._prev_sys_hook
        if threading.excepthook is self._thread_hook:
            threading.excepthook = self._prev_thread_hook
        self._installed = False

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Report exceptions of tasks and callbacks of ``loop`` nobody awaited.

        Call it from the loop's own thread (or before the loop starts).
        """
        loop.set_exception_handler(self._on_loop_exception)

    def report(
        self,
        exc: BaseException,
        *,
        source: str = "main",
        note: str = "",
    ) -> None:
        """Log ``exc`` and announce it, as if it had reached an excepthook."""
        self._handle(type(exc), exc, exc.__traceback__, source, note)

    # -- hooks ---------------------------------------------------------------------------

    def _on_sys_exception(
        self,
        exc_type: type[BaseException],
        exc: BaseException,
        tb: TracebackType | None,
    ) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            self._prev_sys_hook(exc_type, exc, tb)
            return
        self._handle(exc_type, exc, tb, "main", "")

    def _on_thread_exception(self, args: threading.ExceptHookArgs) -> None:
        if issubclass(args.exc_type, SystemExit):
            return  # silently ends the thread, as with the default hook
        name = args.thread.name if args.thread is not None else "unknown"
        self._handle(args.exc_type, args.exc_value, args.exc_traceback, "thread", f"Thread: {name}")

    def _on_loop_exception(self, loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        message = str(context.get("message", "Unhandled exception in event loop"))
        exc = context.get("exception")
        if isinstance(exc, BaseException):
            self._handle(type(exc), exc, exc.__traceback__, "asyncio", redact(message))
        else:
            _log.error("asyncio: %s", message)

    def _handle(
        self,
        exc_type: type[BaseException],
        exc: BaseException | None,
        tb: TracebackType | None,
        source: str,
        note: str,
    ) -> None:
        if getattr(self._busy, "active", False):
            # a subscriber of unhandled_error failed: log it, do not emit again (no recursion)
            _log.error("Error while reporting an error (%s)", exc_type.__name__)
            return
        self._busy.active = True
        try:
            report = build_report(exc_type, exc, tb, source=source, note=note)
            exc_info = (exc_type, exc, tb) if exc is not None else None
            _log.error("Unhandled exception (%s)", source, exc_info=exc_info)
            self.unhandled_error.emit(report)
        except Exception:  # a failing handler must never take the application down
            with contextlib.suppress(Exception):  # there may be no stderr in a windowed build
                sys.stderr.write("requester: error handler failed\n")
        finally:
            self._busy.active = False
