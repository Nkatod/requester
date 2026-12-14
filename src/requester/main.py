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

if TYPE_CHECKING:
    from PySide6.QtWidgets import QMainWindow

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


def run_gui(args: argparse.Namespace) -> int:
    """Start the Qt application and enter its event loop."""
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    app.setOrganizationName(APP_NAME)
    app.setApplicationName(APP_NAME)
    window = create_main_window()
    window.show()
    return app.exec()


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and dispatch. Returns the process exit code."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=getattr(logging, args.log_level))
    match args.command:
        case "run":
            print("requester run: not implemented yet", file=sys.stderr)
            return 2
        case _:
            return run_gui(args)
