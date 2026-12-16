"""Command-line entry point: parses arguments, then starts the GUI or a CLI subcommand.

PySide6 is imported lazily (only on the GUI path) so that ``--version`` and
``requester run`` work without Qt installed or a display available.
"""

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from requester import __version__
from requester.core.errors import RequesterError

if TYPE_CHECKING:
    from PySide6.QtWidgets import QMainWindow

    from requester.app.context import AppContext
    from requester.app.paths import AppPaths

APP_NAME = "Requester"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser."""
    parser = argparse.ArgumentParser(prog="requester", description="Local REST/HTTP client.")
    parser.add_argument("--version", action="version", version=f"requester {__version__}")
    parser.add_argument("--workspace", type=Path, metavar="PATH", help="workspace directory")
    parser.add_argument(
        "--portable", action="store_true", help="keep all data next to the application (./data)"
    )
    parser.add_argument(
        "--log-level",
        type=str.upper,
        choices=LOG_LEVELS,
        default="INFO",
        metavar="LEVEL",
        help="log level: " + ", ".join(LOG_LEVELS) + " (default: INFO)",
    )
    parser.add_argument(
        "--reset-ui", action="store_true", help="reset saved window geometry and layout"
    )
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("run", help="run a collection from the command line (not implemented)")
    return parser


def create_main_window() -> QMainWindow:
    """Create the (currently empty) main window. Imports Qt lazily."""
    from PySide6.QtWidgets import QMainWindow

    window = QMainWindow()
    window.setWindowTitle(APP_NAME)
    window.resize(1280, 800)
    return window


def create_app_context(args: argparse.Namespace, paths: AppPaths | None = None) -> AppContext:
    """Build the :class:`AppContext` from the command-line arguments. Imports Qt lazily.

    ``paths`` overrides the directories (tests); by default they come from ``--portable``,
    ``portable.flag`` and ``platformdirs``. Logs also go to the console unless the program
    is a frozen (packaged) build.
    """
    from requester.app.context import AppContext
    from requester.app.paths import resolve_paths

    return AppContext(
        resolve_paths(portable=args.portable) if paths is None else paths,
        workspace=args.workspace,
        log_level=args.log_level,
        console_log=not getattr(sys, "frozen", False),
        reset_ui=args.reset_ui,
    )


def run_gui(args: argparse.Namespace) -> int:
    """Start the Qt application and enter its event loop."""
    from PySide6.QtWidgets import QApplication

    from requester.ui.dialogs.error_dialog import ErrorDialogPresenter

    app = QApplication(sys.argv[:1])
    app.setOrganizationName(APP_NAME)
    app.setApplicationName(APP_NAME)
    try:
        context = create_app_context(args)
    except RequesterError as exc:
        print(f"requester: {exc.user_message} ({exc.details or exc})", file=sys.stderr)
        return 1
    app.aboutToQuit.connect(context.close)
    window = create_main_window()
    # owned by the window (Qt parent), so it lives as long as the window does
    ErrorDialogPresenter(context.error_reporter, window, parent=window)
    window.show()
    try:
        return app.exec()
    finally:
        context.close()


def _configure_cli_logging(level_name: str) -> None:
    """Console logging for ``requester run``; the handler redacts secrets like the GUI log."""
    from requester.app.logging_setup import get_redaction_filter

    logging.basicConfig(level=getattr(logging, level_name))
    redaction = get_redaction_filter()
    for handler in logging.getLogger().handlers:
        if redaction not in handler.filters:
            handler.addFilter(redaction)


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and dispatch. Returns the process exit code."""
    args = build_parser().parse_args(argv)
    match args.command:
        case "run":
            _configure_cli_logging(args.log_level)
            print("requester run: not implemented yet", file=sys.stderr)
            return 2
        case _:
            return run_gui(args)
