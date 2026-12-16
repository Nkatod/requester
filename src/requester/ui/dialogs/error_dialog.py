"""The "Something went wrong" dialog for unhandled exceptions (ARCHITECTURE.md section 8).

``ErrorDialogPresenter`` listens to ``ErrorReporter.unhandled_error`` and keeps at most one
non-modal dialog on screen: further errors that arrive while it is open are appended to its
details and counted instead of opening more windows.
"""

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from requester.app.errors import ErrorReport, ErrorReporter

__all__ = ["ErrorDialog", "ErrorDialogPresenter"]

MAX_KEPT_REPORTS = 20
_SEPARATOR = "\n\n" + "-" * 60 + "\n\n"


class ErrorDialog(QDialog):
    """Non-modal dialog with a short message, "Copy details" and collapsible details."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("errorDialog")
        self.setWindowTitle(self.tr("Something went wrong"))
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(480)
        self._reports: list[ErrorReport] = []
        self._extra = 0  # reports dropped from the beginning of ``_reports``

        self._summary = QLabel(self)
        self._summary.setObjectName("errorSummary")
        self._summary.setWordWrap(True)
        self._summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._more = QLabel(self)
        self._more.setObjectName("errorMore")
        self._more.setVisible(False)
        self._details = QPlainTextEdit(self)
        self._details.setObjectName("errorDetails")
        self._details.setReadOnly(True)
        self._details.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._details.setMinimumHeight(180)
        self._details.setVisible(False)

        self._toggle = QPushButton(self.tr("Show details"), self)
        self._toggle.setObjectName("errorToggleDetails")
        self._toggle.setCheckable(True)
        self._toggle.toggled.connect(self._on_toggle_details)
        self._copy = QPushButton(self.tr("Copy details"), self)
        self._copy.setObjectName("errorCopyDetails")
        self._copy.clicked.connect(self.copy_details)
        buttons = QDialogButtonBox(self)
        buttons.addButton(self._toggle, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self._copy, QDialogButtonBox.ButtonRole.ActionRole)
        close = buttons.addButton(QDialogButtonBox.StandardButton.Close)
        close.setObjectName("errorClose")
        buttons.rejected.connect(self.close)

        layout = QVBoxLayout(self)
        layout.addWidget(self._summary)
        layout.addWidget(self._more)
        layout.addWidget(self._details, 1)
        layout.addWidget(buttons)

    @property
    def report_count(self) -> int:
        """How many errors the dialog has received."""
        return len(self._reports) + self._extra

    def add_report(self, report: ErrorReport) -> None:
        """Show ``report``; if the dialog already shows errors, append it to the details."""
        self._reports.append(report)
        if len(self._reports) > MAX_KEPT_REPORTS:
            del self._reports[0]
            self._extra += 1
        self._summary.setText(report.summary)
        if self.report_count > 1:
            self._more.setText(
                self.tr("%n more error(s) happened since the first one.", "", self.report_count - 1)
            )
            self._more.setVisible(True)
        self._details.setPlainText(self.details_text())

    def details_text(self) -> str:
        """All details, oldest first (what "Copy details" puts on the clipboard)."""
        return _SEPARATOR.join(report.copy_text() for report in self._reports)

    def copy_details(self) -> None:
        """Copy the details to the clipboard."""
        QGuiApplication.clipboard().setText(self.details_text())

    def _on_toggle_details(self, checked: bool) -> None:
        self._details.setVisible(checked)
        self._toggle.setText(self.tr("Hide details") if checked else self.tr("Show details"))
        self.adjustSize()


class ErrorDialogPresenter(QObject):
    """Opens an :class:`ErrorDialog` for every ``unhandled_error``, never more than one."""

    def __init__(
        self,
        reporter: ErrorReporter,
        parent_widget: QWidget | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._parent_widget = parent_widget
        self._dialog: ErrorDialog | None = None
        reporter.unhandled_error.connect(self.show_report)

    @property
    def dialog(self) -> ErrorDialog | None:
        """The dialog currently on screen, if any."""
        return self._dialog

    def set_parent_widget(self, widget: QWidget | None) -> None:
        """Window that new dialogs are attached to (the main window, once it exists)."""
        self._parent_widget = widget

    def show_report(self, report: ErrorReport) -> None:
        """Show ``report`` in the dialog, opening it if needed."""
        if self._dialog is None:
            dialog = ErrorDialog(self._parent_widget)
            dialog.finished.connect(self._on_dialog_gone)
            dialog.destroyed.connect(self._on_dialog_gone)
            self._dialog = dialog
        self._dialog.add_report(report)
        self._dialog.show()
        self._dialog.raise_()

    def _on_dialog_gone(self) -> None:
        self._dialog = None
