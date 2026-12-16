"""The table view: click handling, hover, row drag-and-drop, keyboard navigation."""

# Qt virtual methods keep their camelCase names.
# ruff: noqa: N802

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import cast

from PySide6.QtCore import QEvent, QMimeData, QModelIndex, QPoint, QRect, Qt
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QDrag,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QHoverEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHeaderView,
    QLineEdit,
    QMenu,
    QTableView,
    QWidget,
)

from requester.ui.theme import current_tokens
from requester.ui.theme.tokens import HEIGHTS
from requester.ui.widgets.kv_table.bulk import parse_lines
from requester.ui.widgets.kv_table.data import KvField, KvKind
from requester.ui.widgets.kv_table.delegate import (
    ACTIONS_COLUMN_WIDTH,
    CHECK_COLUMN_WIDTH,
    EditorFactory,
    KvDelegate,
    delete_rect,
    type_rect,
)
from requester.ui.widgets.kv_table.model import KvModel

MIME_ROW = "application/x-requester-kv-row"
_EDGE_SCROLL_ZONE = 24
_EDGE_SCROLL_STEP = 16

type FilePicker = Callable[[QWidget, list[str]], list[str] | None]


def default_editor(field: KvField, parent: QWidget) -> QLineEdit:
    """Default cell editor: a plain ``QLineEdit`` (T-033 plugs a ``VariableLineEdit`` in)."""
    return QLineEdit(parent)


def default_file_picker(parent: QWidget, current: list[str]) -> list[str] | None:
    """Ask for files with the native dialog; ``None`` when cancelled."""
    start = str(Path(current[0]).parent) if current else ""
    names, _filter = QFileDialog.getOpenFileNames(parent, parent.tr("Select Files"), start)
    return names or None


class KvTableView(QTableView):
    """``QTableView`` specialised for :class:`KvModel`."""

    def __init__(self, model: KvModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._model = model
        self.hover_row = -1
        self.editor_factory: EditorFactory = default_editor
        self.file_picker: FilePicker = default_file_picker
        self._press_pos: QPoint | None = None
        self._press_row = -1
        self._drop_gap = -1
        self._user_visibility: dict[KvField, bool] = {}

        self.setModel(model)
        self._delegate = KvDelegate(self, model)
        self.setItemDelegate(self._delegate)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setDragEnabled(False)
        self.setDropIndicatorShown(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(
            QAbstractItemView.EditTrigger.AnyKeyPressed
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(HEIGHTS.table_row)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setHighlightSections(False)
        header.setSectionsClickable(False)
        header.setSectionsMovable(False)
        header.setStretchLastSection(False)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._show_header_menu)

        self._delegate.tab_pressed.connect(self._on_tab)
        self._delegate.enter_pressed.connect(self._on_enter)
        self._delegate.multiline_pasted.connect(self.paste_lines)
        model.modelReset.connect(self.apply_columns)
        self.apply_columns()

    # --- Columns ---

    def apply_columns(self) -> None:
        """(Re)apply column sizes and visibility from the model's column specs."""
        header = self.horizontalHeader()
        model = self._model
        for column in range(model.columnCount()):
            field = model.field_at(column)
            spec = model.column_spec(column)
            match field:
                case KvField.CHECK:
                    header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
                    self.setColumnWidth(column, CHECK_COLUMN_WIDTH)
                case KvField.ACTIONS:
                    header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
                    self.setColumnWidth(column, ACTIONS_COLUMN_WIDTH)
                case KvField.CONTENT_TYPE:
                    header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
                    self.setColumnWidth(column, 180)
                case _:
                    header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
            if spec is not None:
                visible = self._user_visibility.get(field, spec.visible)
                self.setColumnHidden(column, not visible)

    def set_column_visible(self, field: KvField, visible: bool) -> None:
        """Show or hide a data column (remembered until the columns are replaced)."""
        column = self._model.column_of(field)
        if column >= 0:
            self._user_visibility[field] = visible
            self.setColumnHidden(column, not visible)

    def reset_column_overrides(self) -> None:
        """Forget user visibility choices (used when the columns are replaced)."""
        self._user_visibility.clear()

    def _show_header_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        any_item = False
        for column in range(self._model.columnCount()):
            spec = self._model.column_spec(column)
            if spec is None or not spec.hideable:
                continue
            any_item = True
            action = menu.addAction(spec.title)
            action.setCheckable(True)
            action.setChecked(not self.isColumnHidden(column))
            field = spec.field
            action.toggled.connect(lambda checked, f=field: self.set_column_visible(f, checked))
        if any_item:
            menu.popup(self.horizontalHeader().mapToGlobal(pos))
        else:
            menu.deleteLater()

    # --- Editors ---

    def make_editor(self, field: KvField, parent: QWidget) -> QLineEdit:
        """Create a cell editor through the pluggable factory."""
        return self.editor_factory(field, parent)

    def _begin_edit(self, index: QModelIndex) -> bool:
        trigger = QAbstractItemView.EditTrigger.AllEditTriggers
        return bool(self.edit(index, trigger, cast(QEvent, None)))

    # --- Mouse ---

    def _set_hover(self, row: int) -> None:
        if row == self.hover_row:
            return
        old, self.hover_row = self.hover_row, row
        for r in (old, row):
            if r >= 0:
                self.viewport().update(
                    QRect(
                        0, self.rowViewportPosition(r), self.viewport().width(), self.rowHeight(r)
                    )
                )

    def viewportEvent(self, event: QEvent) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
            self._set_hover(-1)
        elif kind in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove) and isinstance(
            event, QHoverEvent
        ):
            self._set_hover(self.rowAt(event.position().toPoint().y()))
        return super().viewportEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        self._set_hover(self.rowAt(pos.y()))
        if (
            self._press_pos is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            row, self._press_pos = self._press_row, None
            self._start_drag(row, pos)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._press_pos = None
        super().mouseReleaseEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._press_pos = None
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        if event.button() != Qt.MouseButton.LeftButton or not index.isValid():
            super().mousePressEvent(event)
            return
        model = self._model
        row = index.row()
        item = model.row_at(row)
        cell = self.visualRect(index)
        field = model.field_at(index.column())
        spec = model.column_spec(index.column())
        handled = False
        if item is not None:
            if field == KvField.CHECK:
                model.set_enabled(row, not item.enabled)
                handled = True
            elif field == KvField.ACTIONS:
                if not model.fixed_rows:
                    if delete_rect(cell).contains(pos):
                        model.remove_row(row)
                    else:
                        self._press_pos, self._press_row = pos, row
                    handled = True
            elif spec is not None and spec.typed and type_rect(cell).contains(pos):
                if not model.read_only:
                    self._show_type_menu(row, self.viewport().mapToGlobal(cell.bottomRight()))
                handled = True
            elif field == KvField.VALUE and item.kind == "file":
                if not model.read_only:
                    self.pick_files(row)
                handled = True
        if handled:
            if field != KvField.ACTIONS and model.row_at(row) is not None:
                self.setCurrentIndex(index)
            event.accept()
            return
        super().mousePressEvent(event)
        if self.currentIndex() == index and self.state() != QAbstractItemView.State.EditingState:
            self._begin_edit(index)

    def leaveEvent(self, event: QEvent) -> None:
        self._set_hover(-1)
        super().leaveEvent(event)

    # --- Type / files ---

    def _show_type_menu(self, row: int, global_pos: QPoint) -> None:
        item = self._model.row_at(row)
        if item is None:
            return
        menu = QMenu(self)
        menu.setObjectName("kvTypeMenu")
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        group = QActionGroup(menu)
        for kind, label in (("text", self.tr("Text")), ("file", self.tr("File"))):
            action = QAction(label, menu)
            action.setCheckable(True)
            action.setChecked(item.kind == kind)
            action.setData(kind)
            group.addAction(action)
            menu.addAction(action)
        menu.triggered.connect(lambda a: self._model.set_kind(row, a.data()))
        menu.popup(global_pos - QPoint(menu.sizeHint().width(), 0))

    def set_kind(self, row: int, kind: KvKind) -> None:
        """Switch a row between Text and File."""
        self._model.set_kind(row, kind)

    def pick_files(self, row: int) -> None:
        """Ask for the files of a File row through the pluggable picker."""
        item = self._model.row_at(row)
        if item is None:
            return
        picked = self.file_picker(self, list(item.files))
        if picked is not None:
            self._model.set_files(row, tuple(picked))

    # --- Keyboard ---

    def keyPressEvent(self, event: QKeyEvent) -> None:
        index = self.currentIndex()
        if (
            event.key() == Qt.Key.Key_Space
            and index.isValid()
            and self._model.field_at(index.column()) == KvField.CHECK
            and self._model.row_at(index.row()) is not None
        ):
            item = self._model.row_at(index.row())
            if item is not None:
                self._model.set_enabled(index.row(), not item.enabled)
            return
        super().keyPressEvent(event)

    def _editable_cells(self, row: int, column: int, step: int) -> Iterator[QModelIndex]:
        columns = [c for c in range(self._model.columnCount()) if not self.isColumnHidden(c)]
        if column not in columns:
            return
        position = columns.index(column)
        total = self._model.rowCount()
        while True:
            position += step
            if position >= len(columns):
                position, row = 0, row + 1
            elif position < 0:
                position, row = len(columns) - 1, row - 1
            if not 0 <= row < total:
                return
            index = self._model.index(row, columns[position])
            if self._model.flags(index) & Qt.ItemFlag.ItemIsEditable:
                yield index

    def _go_to(self, index: QModelIndex) -> None:
        self.setCurrentIndex(index)
        self.scrollTo(index)
        self._begin_edit(index)

    def _on_tab(self, backwards: bool) -> None:
        current = self.currentIndex()
        for index in self._editable_cells(current.row(), current.column(), -1 if backwards else 1):
            self._go_to(index)
            return
        self._begin_edit(current)

    def _on_enter(self) -> None:
        current = self.currentIndex()
        below = self._model.index(current.row() + 1, current.column())
        if below.isValid() and self._model.flags(below) & Qt.ItemFlag.ItemIsEditable:
            self._go_to(below)
        else:
            self._begin_edit(current)

    def focus_cell(self, row: int, field: KvField) -> None:
        """Move the current cell to ``row``/``field`` and start editing it when possible."""
        column = self._model.column_of(field)
        index = self._model.index(row, column)
        if index.isValid():
            self._go_to(index)

    # --- Paste ---

    def paste_lines(self, text: str) -> None:
        """Turn multi-line ``Key: Value`` / ``key=value`` text into rows at the current row."""
        parsed = parse_lines(text, first_of_both=True)
        if not parsed:
            return
        model = self._model
        row = max(self.currentIndex().row(), 0)
        item = model.row_at(row)
        if item is None:
            model.insert_rows(row, parsed)
        elif not item.key and not item.value:
            model.update_row(row, replace(item, key=parsed[0].key, value=parsed[0].value))
            model.insert_rows(row + 1, parsed[1:])
        else:
            model.insert_rows(row + 1, parsed)
            row += 1
        last = min(row + len(parsed) - 1, model.rowCount() - 1)
        self.setCurrentIndex(model.index(last, model.column_of(KvField.KEY)))

    # --- Drag and drop of rows ---

    def _start_drag(self, row: int, pos: QPoint) -> None:
        if self._model.row_at(row) is None:
            return
        rect = QRect(0, self.rowViewportPosition(row), self.viewport().width(), self.rowHeight(row))
        mime = QMimeData()
        mime.setData(MIME_ROW, f"{id(self)}:{row}".encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.viewport().grab(rect))
        drag.setHotSpot(QPoint(pos.x(), pos.y() - rect.top()))
        drag.exec(Qt.DropAction.MoveAction)
        self._set_drop_gap(-1)

    def _dragged_row(self, mime: QMimeData) -> int:
        if not mime.hasFormat(MIME_ROW):
            return -1
        owner, _sep, row = bytes(mime.data(MIME_ROW).data()).decode().partition(":")
        return int(row) if owner == str(id(self)) and row.isdigit() else -1

    def _gap_at(self, y: int) -> int:
        count = self._model.real_row_count()
        row = self.rowAt(y)
        if row < 0 or row >= count:
            return count
        top = self.rowViewportPosition(row)
        return row + (1 if y >= top + self.rowHeight(row) // 2 else 0)

    def _set_drop_gap(self, gap: int) -> None:
        if gap != self._drop_gap:
            self._drop_gap = gap
            self.viewport().update()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._dragged_row(event.mimeData()) >= 0:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self._dragged_row(event.mimeData()) < 0:
            event.ignore()
            return
        y = event.position().toPoint().y()
        self._set_drop_gap(self._gap_at(y))
        bar = self.verticalScrollBar()
        if y < _EDGE_SCROLL_ZONE:
            bar.setValue(bar.value() - _EDGE_SCROLL_STEP)
        elif y > self.viewport().height() - _EDGE_SCROLL_ZONE:
            bar.setValue(bar.value() + _EDGE_SCROLL_STEP)
        event.acceptProposedAction()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._set_drop_gap(-1)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        source = self._dragged_row(event.mimeData())
        gap = self._gap_at(event.position().toPoint().y())
        self._set_drop_gap(-1)
        if source < 0:
            event.ignore()
            return
        self._model.move_row(source, gap - (1 if gap > source else 0))
        event.acceptProposedAction()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._drop_gap < 0:
            return
        count = self._model.real_row_count()
        if self._drop_gap >= count:
            y = self.rowViewportPosition(count - 1) + self.rowHeight(count - 1) if count else 0
        else:
            y = self.rowViewportPosition(self._drop_gap)
        painter = QPainter(self.viewport())
        painter.fillRect(
            QRect(0, y - 1, self.viewport().width(), 2), QColor(current_tokens().accent_primary)
        )
        painter.end()

    def changeEvent(self, event: QEvent) -> None:
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.viewport().update()
        super().changeEvent(event)
