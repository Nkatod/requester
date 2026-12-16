"""Painting and editing of cells of the key-value table."""

# Qt virtual methods keep their camelCase names.
# ruff: noqa: N802

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QModelIndex, QObject, QPersistentModelIndex, QRect, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QKeySequence, QPainter
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QApplication,
    QLineEdit,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from requester.ui.icons import icon
from requester.ui.theme import current_tokens
from requester.ui.theme.tokens import HEIGHTS, SPACING
from requester.ui.widgets.kv_table.data import KvField
from requester.ui.widgets.kv_table.model import KvModel

if TYPE_CHECKING:
    from requester.ui.widgets.kv_table.view import KvTableView

CHECK_COLUMN_WIDTH = 40
ACTIONS_COLUMN_WIDTH = 64
TYPE_SELECTOR_WIDTH = 64
_BOX = 16

type EditorFactory = Callable[[KvField, QWidget], QLineEdit]
_ANY_INDEX = QModelIndex | QPersistentModelIndex


def text_inset(option: QStyleOptionViewItem) -> int:
    """Left inset of item text: QSS cell padding plus the style's text margin."""
    style = option.widget.style() if option.widget is not None else QApplication.style()
    margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, option, option.widget) + 1
    return SPACING.sm + margin


def check_box_rect(cell: QRect) -> QRect:
    """The checkbox square centred in a cell."""
    return QRect(
        cell.left() + (cell.width() - _BOX) // 2,
        cell.top() + (cell.height() - _BOX) // 2,
        _BOX,
        _BOX,
    )


def grip_rect(cell: QRect) -> QRect:
    """The drag handle in the actions cell."""
    return QRect(cell.left() + SPACING.sm, cell.center().y() - _BOX // 2 + 1, _BOX, _BOX)


def delete_rect(cell: QRect) -> QRect:
    """The delete (x) button in the actions cell."""
    return QRect(
        cell.right() - SPACING.sm - _BOX + 1, cell.center().y() - _BOX // 2 + 1, _BOX, _BOX
    )


def type_rect(cell: QRect) -> QRect:
    """The Text/File selector at the right edge of a typed key cell."""
    return QRect(
        cell.right() - TYPE_SELECTOR_WIDTH + 1, cell.top(), TYPE_SELECTOR_WIDTH, cell.height()
    )


class KvDelegate(QStyledItemDelegate):
    """Draws checkboxes, row actions, the Text/File selector and file lists; creates editors.

    Row hover, selection and focus are painted here (not by QSS item states) so that the
    whole row reacts uniformly. All colours come from the theme tokens.
    """

    tab_pressed = Signal(bool)  # True for Shift+Tab (backwards)
    enter_pressed = Signal()
    multiline_pasted = Signal(str)

    def __init__(self, view: KvTableView, model: KvModel) -> None:
        super().__init__(view)
        self._view = view
        self._model = model

    # --- Painting ---

    def initStyleOption(self, option: QStyleOptionViewItem, index: _ANY_INDEX) -> None:
        super().initStyleOption(option, index)
        option.state &= ~(
            QStyle.StateFlag.State_MouseOver
            | QStyle.StateFlag.State_Selected
            | QStyle.StateFlag.State_HasFocus
        )
        option.showDecorationSelected = False

    def sizeHint(self, option: QStyleOptionViewItem, index: _ANY_INDEX):  # type: ignore[no-untyped-def]
        size = super().sizeHint(option, index)
        size.setHeight(HEIGHTS.table_row)
        return size

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: _ANY_INDEX) -> None:
        model = self._model
        tokens = current_tokens()
        field = model.field_at(index.column())
        row = index.row()
        item = model.row_at(row)
        cell = option.rect
        if row == self._view.hover_row:
            painter.fillRect(cell, QColor(tokens.bg_hover))
        match field:
            case KvField.CHECK:
                if item is not None:
                    self._paint_check(painter, cell, item.enabled)
            case KvField.ACTIONS:
                if item is not None and row == self._view.hover_row and not model.fixed_rows:
                    icon("drag-vertical", "text.secondary").paint(painter, grip_rect(cell))
                    icon("close", "text.secondary").paint(painter, delete_rect(cell))
            case _:
                self._paint_text_cell(painter, option, index, field)
        if option.state & QStyle.StateFlag.State_HasFocus:
            painter.save()
            painter.setPen(QColor(tokens.accent_primary))
            painter.drawRect(cell.adjusted(1, 1, -2, -2))
            painter.restore()

    def _paint_check(self, painter: QPainter, cell: QRect, checked: bool) -> None:
        tokens = current_tokens()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = check_box_rect(cell)
        accent = QColor(tokens.accent_primary)
        painter.setBrush(accent if checked else QColor(tokens.bg_input))
        painter.setPen(accent if checked else QColor(tokens.border_strong))
        painter.drawRoundedRect(box.adjusted(0, 0, -1, -1), 3, 3)
        if checked:
            icon("check", "text.on.accent", 12).paint(painter, box.adjusted(2, 2, -2, -2))
        painter.restore()

    def _paint_text_cell(
        self, painter: QPainter, option: QStyleOptionViewItem, index: _ANY_INDEX, field: KvField
    ) -> None:
        model = self._model
        tokens = current_tokens()
        row = index.row()
        item = model.row_at(row)
        spec = model.column_spec(index.column())
        cell = option.rect
        text_option = QStyleOptionViewItem(option)
        if spec is not None and spec.typed and item is not None:
            text_option.rect = cell.adjusted(0, 0, -TYPE_SELECTOR_WIDTH, 0)
            self._paint_type_selector(painter, cell, item.kind)
        if item is not None and item.kind == "file" and field == KvField.VALUE:
            self._paint_files(painter, option, item.files, item.enabled)
            return
        if item is None:
            if spec is not None and spec.placeholder and not model.fixed_rows:
                painter.save()
                painter.setFont(option.font)
                painter.setPen(QColor(tokens.text_secondary))
                painter.drawText(
                    cell.adjusted(text_inset(option), 0, -SPACING.sm, 0),
                    int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                    spec.placeholder,
                )
                painter.restore()
            return
        super().paint(painter, text_option, index)

    def _paint_type_selector(self, painter: QPainter, cell: QRect, kind: str) -> None:
        tokens = current_tokens()
        area = type_rect(cell)
        painter.save()
        painter.setPen(QColor(tokens.text_secondary))
        label = self._view.tr("File") if kind == "file" else self._view.tr("Text")
        painter.drawText(
            area.adjusted(0, 0, -_BOX - 2, 0),
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
            label,
        )
        icon("chevron-down", "text.secondary", 14).paint(
            painter, QRect(area.right() - _BOX, area.center().y() - 6, 14, 14)
        )
        painter.restore()

    def _paint_files(
        self, painter: QPainter, option: QStyleOptionViewItem, files: tuple[str, ...], enabled: bool
    ) -> None:
        tokens = current_tokens()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cell = option.rect
        inner = cell.adjusted(text_inset(option), 0, -SPACING.sm, 0)
        metrics = painter.fontMetrics()
        if files:
            names = ", ".join(_file_name(f) for f in files)
            painter.setPen(QColor(tokens.text_primary if enabled else tokens.text_disabled))
            painter.drawText(
                inner,
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                metrics.elidedText(names, Qt.TextElideMode.ElideMiddle, inner.width()),
            )
        else:
            label = self._view.tr("Select Files")
            width = min(metrics.horizontalAdvance(label) + 2 * SPACING.md, inner.width())
            button = QRect(inner.left(), cell.top() + 4, width, cell.height() - 8)
            painter.setBrush(QColor(tokens.bg_hover))
            painter.setPen(QColor(tokens.border_default))
            painter.drawRoundedRect(button.adjusted(0, 0, -1, -1), 4, 4)
            painter.setPen(QColor(tokens.text_primary if enabled else tokens.text_disabled))
            painter.drawText(button, int(Qt.AlignmentFlag.AlignCenter), label)
        painter.restore()

    # --- Editing ---

    def createEditor(
        self, parent: QWidget, option: QStyleOptionViewItem, index: _ANY_INDEX
    ) -> QWidget:
        field = self._model.field_at(index.column())
        editor = self._view.make_editor(field, parent)
        spec = self._model.column_spec(index.column())
        if spec is not None:
            editor.setPlaceholderText(spec.placeholder)
        editor.setProperty("kvField", field.value)
        # Live apply: the model (and the debounced ``changed`` signal) follow every keystroke.
        editor.textEdited.connect(lambda _text, e=editor: self.commitData.emit(e))
        return editor

    def setEditorData(self, editor: QWidget, index: _ANY_INDEX) -> None:
        if isinstance(editor, QLineEdit):
            text = index.data(Qt.ItemDataRole.EditRole) or ""
            if editor.text() != text:
                editor.setText(text)

    def setModelData(self, editor: QWidget, model, index: _ANY_INDEX) -> None:  # type: ignore[no-untyped-def]
        if isinstance(editor, QLineEdit):
            model.setData(index, editor.text(), Qt.ItemDataRole.EditRole)

    def updateEditorGeometry(
        self, editor: QWidget, option: QStyleOptionViewItem, index: _ANY_INDEX
    ) -> None:
        rect = option.rect
        spec = self._model.column_spec(index.column())
        if spec is not None and spec.typed and self._model.row_at(index.row()) is not None:
            rect = rect.adjusted(0, 0, -TYPE_SELECTOR_WIDTH, 0)
        editor.setGeometry(rect.adjusted(2, 2, -2, -2))

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if (
            isinstance(obj, QLineEdit)
            and isinstance(event, QKeyEvent)
            and event.type() == QEvent.Type.KeyPress
            and self._handle_key(obj, event)
        ):
            return True
        return super().eventFilter(obj, event)

    def _handle_key(self, editor: QLineEdit, event: QKeyEvent) -> bool:
        key = event.key()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self._finish(editor)
            self.tab_pressed.emit(key == Qt.Key.Key_Backtab or shift)
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish(editor)
            self.enter_pressed.emit()
            return True
        if event.matches(QKeySequence.StandardKey.Paste) and editor.property("kvField") == "key":
            text = QGuiApplication.clipboard().text()
            if "\n" in text.strip("\r\n"):
                self._finish(editor)
                self.multiline_pasted.emit(text)
                return True
        return False

    def _finish(self, editor: QWidget) -> None:
        self.commitData.emit(editor)
        self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)


def _file_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1] or path
