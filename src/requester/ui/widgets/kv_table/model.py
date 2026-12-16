"""Table model of the key-value table: rows plus an invitation row at the bottom."""

# Qt virtual methods keep their camelCase names.
# ruff: noqa: N802

from dataclasses import replace
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    Qt,
    Signal,
)
from PySide6.QtGui import QBrush, QColor

from requester.ui.theme import current_tokens
from requester.ui.widgets.kv_table.data import TEXT_FIELDS, KvColumn, KvField, KvKind, KvRow

_NO_PARENT = QModelIndex()
_ANY_INDEX = QModelIndex | QPersistentModelIndex


class KvModel(QAbstractTableModel):
    """Rows of :class:`KvRow`; the last model row (when allowed) is an empty invitation row.

    Typing into the invitation row materialises it as a real row. ``user_changed`` is emitted
    after every change made through the UI (not after :meth:`set_rows`).
    """

    user_changed = Signal()

    def __init__(self, columns: list[KvColumn], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._data_columns = list(columns)
        self._fields: list[KvField] = self._build_fields()
        self._rows: list[KvRow] = []
        self._read_only = False
        self._fixed_rows = False

    def _build_fields(self) -> list[KvField]:
        return [KvField.CHECK, *(c.field for c in self._data_columns), KvField.ACTIONS]

    # --- Configuration ---

    def set_columns(self, columns: list[KvColumn]) -> None:
        """Replace the data columns (resets the model, keeps rows)."""
        self.beginResetModel()
        self._data_columns = list(columns)
        self._fields = self._build_fields()
        self.endResetModel()

    def column_spec(self, column: int) -> KvColumn | None:
        """Spec of a data column, ``None`` for the check and action columns."""
        if 1 <= column <= len(self._data_columns):
            return self._data_columns[column - 1]
        return None

    def field_at(self, column: int) -> KvField:
        """Field shown by a model column."""
        return self._fields[column]

    def column_of(self, field: KvField) -> int:
        """Model column of ``field`` or -1."""
        try:
            return self._fields.index(field)
        except ValueError:
            return -1

    @property
    def read_only(self) -> bool:
        """Cells cannot be edited and rows cannot be added/removed/moved; checkboxes work."""
        return self._read_only

    def set_read_only(self, value: bool) -> None:
        if value != self._read_only:
            self.beginResetModel()
            self._read_only = value
            self.endResetModel()

    @property
    def fixed_rows(self) -> bool:
        """No invitation row, no deleting or moving; cells stay editable per column."""
        return self._fixed_rows or self._read_only

    def set_fixed_rows(self, value: bool) -> None:
        if value != self._fixed_rows:
            self.beginResetModel()
            self._fixed_rows = value
            self.endResetModel()

    # --- Rows ---

    def rows(self) -> list[KvRow]:
        """Copy of the real rows (without the invitation row)."""
        return list(self._rows)

    def row_at(self, index: int) -> KvRow | None:
        """The row at ``index`` or ``None`` for the invitation row / out of range."""
        return self._rows[index] if 0 <= index < len(self._rows) else None

    def real_row_count(self) -> int:
        return len(self._rows)

    def is_placeholder(self, row: int) -> bool:
        """True for the invitation row."""
        return not self.fixed_rows and row == len(self._rows)

    def set_rows(self, rows: list[KvRow]) -> None:
        """Replace all rows silently."""
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def replace_all(self, rows: list[KvRow]) -> None:
        """Replace all rows as a user change."""
        self.set_rows(rows)
        self.user_changed.emit()

    def insert_rows(self, at: int, rows: list[KvRow]) -> None:
        """Insert rows at ``at`` (user change)."""
        if not rows:
            return
        at = max(0, min(at, len(self._rows)))
        self.beginInsertRows(_NO_PARENT, at, at + len(rows) - 1)
        self._rows[at:at] = rows
        self.endInsertRows()
        self.user_changed.emit()

    def _materialize(self, item: KvRow) -> None:
        """The invitation row becomes real; a new invitation row appears below it.

        Qt-wise this is an append after the old invitation row, so an open editor (and the
        current index) stays on the same row.
        """
        row = len(self._rows)
        self.beginInsertRows(_NO_PARENT, row + 1, row + 1)
        self._rows.append(item)
        self.endInsertRows()
        self.dataChanged.emit(self.index(row, 0), self.index(row, self.columnCount() - 1))
        self.user_changed.emit()

    def update_row(self, row: int, new: KvRow) -> None:
        """Replace one row (user change)."""
        if self._rows[row] == new:
            return
        self._rows[row] = new
        self.dataChanged.emit(self.index(row, 0), self.index(row, self.columnCount() - 1))
        self.user_changed.emit()

    def remove_row(self, row: int) -> None:
        """Remove one real row (user change)."""
        if self.fixed_rows or not 0 <= row < len(self._rows):
            return
        self.beginRemoveRows(_NO_PARENT, row, row)
        del self._rows[row]
        self.endRemoveRows()
        self.user_changed.emit()

    def move_row(self, source: int, final: int) -> bool:
        """Move a row so that it ends up at index ``final``."""
        count = len(self._rows)
        if self.fixed_rows or not (0 <= source < count and 0 <= final < count) or source == final:
            return False
        destination = final + 1 if final > source else final
        if not self.beginMoveRows(_NO_PARENT, source, source, _NO_PARENT, destination):
            return False
        self._rows.insert(final, self._rows.pop(source))
        self.endMoveRows()
        self.user_changed.emit()
        return True

    def set_enabled(self, row: int, enabled: bool) -> None:
        """Toggle the checkbox of a row (works in read-only mode too)."""
        if 0 <= row < len(self._rows):
            self.update_row(row, replace(self._rows[row], enabled=enabled))

    def set_kind(self, row: int, kind: KvKind) -> None:
        """Switch a row between Text and File."""
        if 0 <= row < len(self._rows):
            self.update_row(row, replace(self._rows[row], kind=kind))

    def set_files(self, row: int, files: tuple[str, ...]) -> None:
        """Set the files of a File row."""
        if 0 <= row < len(self._rows):
            self.update_row(row, replace(self._rows[row], files=files))

    # --- QAbstractTableModel ---

    def rowCount(self, parent: _ANY_INDEX = _NO_PARENT) -> int:
        if parent.isValid():
            return 0
        return len(self._rows) + (0 if self.fixed_rows else 1)

    def columnCount(self, parent: _ANY_INDEX = _NO_PARENT) -> int:
        return 0 if parent.isValid() else len(self._fields)

    def cell_editable(self, row: int, column: int) -> bool:
        """Whether the text of the cell can be edited."""
        if self._read_only:
            return False
        field = self._fields[column]
        spec = self.column_spec(column)
        if field not in TEXT_FIELDS or spec is None or not spec.editable:
            return False
        item = self.row_at(row)
        return not (item is not None and item.kind == "file" and field == KvField.VALUE)

    def flags(self, index: _ANY_INDEX) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled
        if self.cell_editable(index.row(), index.column()):
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def data(self, index: _ANY_INDEX, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        item = self.row_at(index.row())
        field = self._fields[index.column()]
        if item is None:
            return None
        match role:
            case Qt.ItemDataRole.DisplayRole | Qt.ItemDataRole.EditRole:
                if field in TEXT_FIELDS:
                    return str(getattr(item, field.value))
            case Qt.ItemDataRole.CheckStateRole:
                if field == KvField.CHECK:
                    return Qt.CheckState.Checked if item.enabled else Qt.CheckState.Unchecked
            case Qt.ItemDataRole.ForegroundRole:
                if not item.enabled:
                    return QBrush(QColor(current_tokens().text_disabled))
            case Qt.ItemDataRole.ToolTipRole:
                if item.hint:
                    return item.hint
        return None

    def setData(self, index: _ANY_INDEX, value: Any, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid():
            return False
        field = self._fields[index.column()]
        row = index.row()
        if role == Qt.ItemDataRole.CheckStateRole and field == KvField.CHECK:
            item = self.row_at(row)
            if item is None:
                return False
            checked = value in (Qt.CheckState.Checked, 2, True)
            self.set_enabled(row, checked)
            return True
        if role != Qt.ItemDataRole.EditRole or field not in TEXT_FIELDS:
            return False
        if not self.cell_editable(row, index.column()):
            return False
        text = str(value)
        changes: dict[str, Any] = {field.value: text}
        item = self.row_at(row)
        if item is None:  # the invitation row: typing materialises it
            if self.is_placeholder(row) and text:
                self._materialize(replace(KvRow(), **changes))
                return True
            return False
        if getattr(item, field.value) == text:
            return False
        self.update_row(row, replace(item, **changes))
        return True

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            spec = self.column_spec(section)
            return spec.title if spec is not None else ""
        return None
