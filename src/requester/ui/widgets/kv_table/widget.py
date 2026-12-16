"""KeyValueTable: the public widget (table + Bulk Edit), UI_SPEC 9.1."""

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from requester.ui.widgets.kv_table.bulk import format_rows, merge_rows, parse_lines
from requester.ui.widgets.kv_table.data import KvColumn, KvField, KvKind, KvRow, default_columns
from requester.ui.widgets.kv_table.delegate import EditorFactory
from requester.ui.widgets.kv_table.model import KvModel
from requester.ui.widgets.kv_table.view import FilePicker, KvTableView

DEFAULT_DEBOUNCE_MS = 200


class KeyValueTable(QWidget):
    """Key-value table for params, headers, urlencoded, form-data and variables.

    * An empty invitation row is always at the bottom; typing into it creates a row.
    * Rows can be toggled (checkbox), deleted (x on hover) and reordered (drag the handle).
    * Bulk Edit switches to a text view (``key: value``; ``//`` prefix = disabled row) and back
      without losing descriptions, content types or files.
    * ``changed`` is emitted (debounced) after user edits, never after :meth:`set_rows`.
    * Cell editors are pluggable: :meth:`set_editor_factory` (T-033 supplies a variable-aware
      ``QLineEdit``). The factory must return a ``QLineEdit`` (subclass); every keystroke is
      applied to the model right away, so :meth:`rows` is always current.
    """

    changed = Signal()
    bulk_mode_changed = Signal(bool)

    def __init__(
        self,
        columns: list[KvColumn] | None = None,
        parent: QWidget | None = None,
        *,
        debounce_ms: int = DEFAULT_DEBOUNCE_MS,
    ) -> None:
        super().__init__(parent)
        self._model = KvModel(columns if columns is not None else default_columns(), self)
        self._view = KvTableView(self._model, self)
        self._view.setObjectName("kvTableView")
        self._bulk = QPlainTextEdit(self)
        self._bulk.setObjectName("kvBulkEdit")
        self._bulk.setPlaceholderText(self.tr("key: value\n// disabled: value"))
        self._bulk.setAccessibleName(self.tr("Bulk edit"))
        self._bulk_dirty = False
        self._bulk_mode = False
        self._bulk_available = True

        self._bulk_button = QPushButton(self)
        self._bulk_button.setObjectName("kvBulkButton")
        self._bulk_button.setProperty("variant", "ghost")
        self._bulk_button.setCheckable(True)
        self._bulk_button.clicked.connect(self.set_bulk_mode)

        self._stack = QStackedWidget(self)
        self._stack.addWidget(self._view)
        self._stack.addWidget(self._bulk)

        self._bar = QWidget(self)
        bar = QHBoxLayout(self._bar)
        bar.setContentsMargins(0, 0, 0, 4)
        bar.addStretch(1)
        bar.addWidget(self._bulk_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._bar)
        layout.addWidget(self._stack, 1)
        self._update_bulk_button()

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(debounce_ms)
        self._timer.timeout.connect(self._emit_changed)
        self._model.user_changed.connect(self._timer.start)
        self._bulk.textChanged.connect(self._on_bulk_text_changed)

    # --- Parts (for tests and host widgets) ---

    @property
    def table_view(self) -> KvTableView:
        """The underlying view."""
        return self._view

    @property
    def model(self) -> KvModel:
        """The underlying model."""
        return self._model

    @property
    def bulk_editor(self) -> QPlainTextEdit:
        """The Bulk Edit text editor."""
        return self._bulk

    # --- Data ---

    def rows(self) -> list[KvRow]:
        """The current rows (without the invitation row); always up to date."""
        self._apply_bulk()
        return self._model.rows()

    def set_rows(self, rows: list[KvRow]) -> None:
        """Replace all rows without emitting ``changed``."""
        self._model.set_rows(list(rows))
        self._bulk_dirty = False
        if self._bulk_mode:
            self._set_bulk_text(format_rows(self._model.rows()))

    def set_columns(self, columns: list[KvColumn]) -> None:
        """Replace the column set (rows are kept)."""
        self._view.reset_column_overrides()
        self._model.set_columns(columns)

    def remove_row(self, row: int) -> None:
        """Remove a row (emits ``changed``)."""
        self._model.remove_row(row)

    def move_row(self, source: int, final: int) -> None:
        """Move a row to index ``final`` (emits ``changed``)."""
        self._model.move_row(source, final)

    def set_row_enabled(self, row: int, enabled: bool) -> None:
        """Set the checkbox of a row (emits ``changed``)."""
        self._model.set_enabled(row, enabled)

    def set_row_kind(self, row: int, kind: KvKind) -> None:
        """Switch a form-data row between Text and File (emits ``changed``)."""
        self._model.set_kind(row, kind)

    def focus_cell(self, row: int, field: KvField = KvField.KEY) -> None:
        """Start editing a cell (``row`` may be the invitation row)."""
        self.set_bulk_mode(False)
        self._view.focus_cell(row, field)

    def paste_text(self, text: str) -> None:
        """Insert multi-line ``Key: Value`` / ``key=value`` text as rows at the current row."""
        self._view.paste_lines(text)

    # --- Configuration ---

    @property
    def read_only(self) -> bool:
        """Read-only mode: nothing can be edited, added, removed or moved; checkboxes work."""
        return self._model.read_only

    def set_read_only(self, value: bool) -> None:
        if value:
            self.set_bulk_mode(False)
        self._model.set_read_only(value)
        self._update_bulk_button()

    def set_fixed_rows(self, value: bool) -> None:
        """No invitation row, no deleting/moving; cells stay editable per column spec."""
        self._model.set_fixed_rows(value)
        if value:
            self.set_bulk_mode(False)
        self._update_bulk_button()

    def set_column_visible(self, field: KvField, visible: bool) -> None:
        """Show or hide a data column."""
        self._view.set_column_visible(field, visible)

    def is_column_visible(self, field: KvField) -> bool:
        """Whether a data column is currently shown."""
        column = self._model.column_of(field)
        return column >= 0 and not self._view.isColumnHidden(column)

    def set_editor_factory(self, factory: EditorFactory) -> None:
        """Use ``factory(field, parent) -> QLineEdit`` for cell editors."""
        self._view.editor_factory = factory

    def set_file_picker(self, picker: FilePicker) -> None:
        """Use ``picker(parent, current_files) -> files | None`` instead of the file dialog."""
        self._view.file_picker = picker

    def set_debounce_ms(self, milliseconds: int) -> None:
        """Debounce of ``changed`` (150-300 ms recommended)."""
        self._timer.setInterval(milliseconds)

    def set_bulk_edit_available(self, value: bool) -> None:
        """Show or hide the Bulk Edit switch."""
        self._bulk_available = value
        self._update_bulk_button()

    # --- Bulk Edit ---

    @property
    def bulk_mode(self) -> bool:
        """True while the text editor is shown."""
        return self._bulk_mode

    def set_bulk_mode(self, on: bool) -> None:
        """Switch between the table and the Bulk Edit text view."""
        if on == self._bulk_mode:
            return
        if on and (self._model.read_only or self._model.fixed_rows):
            return
        if on:
            self._set_bulk_text(format_rows(self._model.rows()))
            self._bulk_dirty = False
            self._bulk_mode = True
            self._stack.setCurrentWidget(self._bulk)
            self._bulk.setFocus()
        else:
            self._apply_bulk()
            self._bulk_mode = False
            self._stack.setCurrentWidget(self._view)
        self._update_bulk_button()
        self.bulk_mode_changed.emit(on)

    def _set_bulk_text(self, text: str) -> None:
        self._bulk.blockSignals(True)
        self._bulk.setPlainText(text)
        self._bulk.blockSignals(False)

    def _on_bulk_text_changed(self) -> None:
        self._bulk_dirty = True
        self._timer.start()

    def _apply_bulk(self) -> None:
        if not (self._bulk_mode and self._bulk_dirty):
            return
        self._bulk_dirty = False
        previous = self._model.rows()
        merged = merge_rows(parse_lines(self._bulk.toPlainText()), previous)
        if merged != previous:
            self._model.set_rows(merged)

    def _update_bulk_button(self) -> None:
        self._bulk_button.setText(
            self.tr("Key-Value Edit") if self._bulk_mode else self.tr("Bulk Edit")
        )
        self._bulk_button.setChecked(self._bulk_mode)
        allowed = not (self._model.read_only or self._model.fixed_rows)
        self._bulk_button.setEnabled(allowed or self._bulk_mode)
        self._bar.setVisible(self._bulk_available)

    # --- Change notification ---

    def flush(self) -> None:
        """Emit a pending ``changed`` now (e.g. before saving)."""
        if self._timer.isActive() or self._bulk_dirty:
            self._timer.stop()
            self._emit_changed()

    def _emit_changed(self) -> None:
        self._apply_bulk()
        self.changed.emit()
