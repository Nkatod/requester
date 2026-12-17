"""The "Something went wrong" dialog (acceptance: a slot exception shows it, the app goes on)."""

from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QPushButton, QWidget
from pytestqt.qtbot import QtBot

from requester.app.errors import ErrorReport, ErrorReporter
from requester.ui.dialogs.error_dialog import MAX_KEPT_REPORTS, ErrorDialog, ErrorDialogPresenter


@pytest.fixture
def reporter() -> Iterator[ErrorReporter]:
    rep = ErrorReporter()
    yield rep
    rep.uninstall()


@pytest.fixture
def presenter(reporter: ErrorReporter) -> Iterator[ErrorDialogPresenter]:
    pres = ErrorDialogPresenter(reporter)
    yield pres
    if pres.dialog is not None:
        pres.dialog.close()


def make_report(n: int = 1) -> ErrorReport:
    return ErrorReport(
        summary=f"Unexpected error {n}",
        details=f"details {n}\nTraceback ...",
        source="main",
        exception_type="ValueError",
    )


def test_exception_in_button_slot_shows_dialog_and_app_continues(
    qtbot: QtBot, reporter: ErrorReporter, presenter: ErrorDialogPresenter
) -> None:
    window = QWidget()
    qtbot.addWidget(window)
    button = QPushButton("Send", window)
    after: list[str] = []

    def broken_slot() -> None:
        raise RuntimeError("kaboom Authorization: Bearer LEAK-TOKEN-1")

    button.clicked.connect(broken_slot)
    button.clicked.connect(lambda: after.append("second slot ran"))
    # pytest-qt hooks sys.excepthook for the duration of the test; the application's own hook
    # must be installed inside the test to take over, as it does in the real application.
    reporter.install()

    with qtbot.waitSignal(reporter.unhandled_error, timeout=3000):
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

    dialog = presenter.dialog
    assert dialog is not None
    assert dialog.isVisible()
    assert not dialog.isModal()
    assert dialog.windowTitle() == "Something went wrong"
    assert "kaboom" in dialog.details_text()
    assert "LEAK-TOKEN-1" not in dialog.details_text()
    # the application keeps working: the button still reacts, other slots ran
    assert after == ["second slot ran"]
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert after == ["second slot ran", "second slot ran"]
    assert window.isEnabled()


def test_only_one_dialog_is_open_at_a_time(presenter: ErrorDialogPresenter) -> None:
    presenter.show_report(make_report(1))
    first = presenter.dialog
    assert first is not None
    presenter.show_report(make_report(2))
    presenter.show_report(make_report(3))
    assert presenter.dialog is first
    assert first.report_count == 3
    text = first.details_text()
    assert all(f"details {n}" in text for n in (1, 2, 3))
    assert text.index("details 1") < text.index("details 3")
    assert first.findChild(type(first._summary), "errorMore").isVisible()  # type: ignore[union-attr]


def test_a_new_dialog_opens_after_the_previous_was_closed(
    qtbot: QtBot, presenter: ErrorDialogPresenter
) -> None:
    presenter.show_report(make_report(1))
    first = presenter.dialog
    assert first is not None
    first.close()
    assert presenter.dialog is None
    presenter.show_report(make_report(2))
    second = presenter.dialog
    assert second is not None
    assert second is not first
    assert second.report_count == 1
    assert "details 1" not in second.details_text()


def test_copy_details_puts_details_on_the_clipboard(
    qtbot: QtBot, presenter: ErrorDialogPresenter
) -> None:
    presenter.show_report(make_report(1))
    dialog = presenter.dialog
    assert dialog is not None
    button = dialog.findChild(QPushButton, "errorCopyDetails")
    assert button is not None
    assert button.text() == "Copy details"
    QGuiApplication.clipboard().setText("")
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    clip = QGuiApplication.clipboard().text()
    assert "Unexpected error 1" in clip
    assert "details 1" in clip


def test_details_are_collapsed_until_requested(
    qtbot: QtBot, presenter: ErrorDialogPresenter
) -> None:
    presenter.show_report(make_report(1))
    dialog = presenter.dialog
    assert dialog is not None
    toggle = dialog.findChild(QPushButton, "errorToggleDetails")
    assert toggle is not None
    details = dialog.findChild(type(dialog._details), "errorDetails")
    assert details is not None
    assert not details.isVisible()
    qtbot.mouseClick(toggle, Qt.MouseButton.LeftButton)
    assert details.isVisible()
    assert toggle.text() == "Hide details"
    assert "details 1" in details.toPlainText()


def test_close_button_closes_the_dialog(qtbot: QtBot, presenter: ErrorDialogPresenter) -> None:
    presenter.show_report(make_report(1))
    dialog = presenter.dialog
    assert dialog is not None
    close = dialog.findChild(QPushButton, "errorClose")
    assert close is not None
    qtbot.mouseClick(close, Qt.MouseButton.LeftButton)
    assert presenter.dialog is None


def test_only_recent_reports_are_kept(presenter: ErrorDialogPresenter) -> None:
    for n in range(MAX_KEPT_REPORTS + 5):
        presenter.show_report(make_report(n))
    dialog = presenter.dialog
    assert dialog is not None
    assert dialog.report_count == MAX_KEPT_REPORTS + 5
    assert "details 0\n" not in dialog.details_text()
    assert f"details {MAX_KEPT_REPORTS + 4}\n" in dialog.details_text()


def test_dialog_is_attached_to_the_parent_window(qtbot: QtBot, reporter: ErrorReporter) -> None:
    window = QWidget()
    qtbot.addWidget(window)
    presenter = ErrorDialogPresenter(reporter, window)
    presenter.show_report(make_report(1))
    dialog = presenter.dialog
    assert isinstance(dialog, ErrorDialog)
    assert dialog.parent() is window
    dialog.close()
