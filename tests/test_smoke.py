"""Smoke tests: package imports, version, lazy Qt, main window creation."""

import subprocess
import sys

import pytest
from pytestqt.qtbot import QtBot

import requester
from requester.main import create_main_window, main


def test_package_has_version() -> None:
    assert isinstance(requester.__version__, str)
    assert requester.__version__


def test_version_flag_does_not_import_pyside6() -> None:
    code = (
        "import sys; from requester.main import main\n"
        "try:\n"
        "    main(['--version'])\n"
        "except SystemExit as e:\n"
        "    assert e.code == 0\n"
        "assert not any(m == 'PySide6' or m.startswith('PySide6.') for m in sys.modules), "
        "'PySide6 was imported'\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert f"requester {requester.__version__}" in result.stdout


def test_run_subcommand_is_stub_without_qt(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run"]) != 0
    assert "not implemented yet" in capsys.readouterr().err


def test_main_window_can_be_created(qtbot: QtBot) -> None:
    window = create_main_window()
    qtbot.addWidget(window)
    assert window.windowTitle() == "Requester"
