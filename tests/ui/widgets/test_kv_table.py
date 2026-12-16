"""KeyValueTable (T-031): editing, invitation row, toggling, reordering, Bulk Edit, paste."""

import time

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDropEvent, QGuiApplication, QHoverEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu

from requester.ui.widgets.kv_table import (
    KeyValueTable,
    KvColumn,
    KvField,
    KvRow,
    form_data_columns,
    format_rows,
    merge_rows,
    parse_lines,
    variable_columns,
)
from requester.ui.widgets.kv_table.delegate import delete_rect
from requester.ui.widgets.kv_table.view import MIME_ROW

pytestmark = pytest.mark.ui

KEY, VALUE, DESC = (KvField.KEY, KvField.VALUE, KvField.DESCRIPTION)


@pytest.fixture
def table(theme_manager, qtbot):
    theme_manager.apply("dark")
    widget = KeyValueTable(debounce_ms=20)
    qtbot.addWidget(widget)
    widget.resize(900, 400)
    widget.show()
    return widget


def cell(table: KeyValueTable, row: int, field: KvField):
    return table.model.index(row, table.model.column_of(field))


def editor(table: KeyValueTable, row: int, field: KvField) -> QLineEdit:
    found = table.table_view.indexWidget(cell(table, row, field))
    assert isinstance(found, QLineEdit)
    return found


def click(table: KeyValueTable, row: int, field: KvField, dx: int | None = None) -> None:
    view = table.table_view
    rect = view.visualRect(cell(table, row, field))
    pos = rect.center() if dx is None else QPoint(rect.left() + dx, rect.center().y())
    QTest.mouseClick(
        view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos
    )


def type_into(table: KeyValueTable, row: int, field: KvField, text: str) -> None:
    table.focus_cell(row, field)
    line = editor(table, row, field)
    line.end(False)  # entering a cell selects its text; append instead of replacing
    QTest.keyClicks(line, text)


def three_rows() -> list[KvRow]:
    return [KvRow("a", "1", "first"), KvRow("b", "2"), KvRow("c", "3", "third")]


# --- Bulk text format (pure) ---


def test_format_marks_disabled_rows():
    rows = [KvRow("a", "1"), KvRow("b", "2", enabled=False)]
    assert format_rows(rows) == "a: 1\n// b: 2"


def test_parse_lines_bulk_prefers_colon_and_handles_disabled():
    rows = parse_lines("a: 1\n// b: x:y\n\nc=3\nd:\n//")
    assert rows == [
        KvRow("a", "1"),
        KvRow("b", "x:y", enabled=False),
        KvRow("c", "3"),
        KvRow("d", ""),
    ]


def test_parse_lines_paste_splits_at_first_separator():
    rows = parse_lines("a=b:c\nContent-Type: a/b; charset=utf-8", first_of_both=True)
    assert rows == [KvRow("a", "b:c"), KvRow("Content-Type", "a/b; charset=utf-8")]


def test_merge_keeps_description_and_files():
    previous = [
        KvRow("a", "1", "first", content_type="text/x"),
        KvRow("f", kind="file", files=("C:/x.txt",)),
    ]
    parsed = parse_lines("f: C:/x.txt; C:/y.txt\na: 2\nnew: v")
    merged = merge_rows(parsed, previous)
    assert merged[0] == KvRow("f", kind="file", files=("C:/x.txt", "C:/y.txt"))
    assert merged[1] == KvRow("a", "2", "first", content_type="text/x")
    assert merged[2] == KvRow("new", "v")


# --- Adding and editing ---


def test_invitation_row_is_always_last(table):
    assert table.model.rowCount() == 1
    assert table.model.is_placeholder(0)
    table.set_rows(three_rows())
    assert table.model.rowCount() == 4
    assert table.model.is_placeholder(3)
    assert table.rows() == three_rows()


def test_typing_into_invitation_row_creates_row_and_new_invitation(table):
    table.set_rows(three_rows())
    type_into(table, 3, KEY, "new")
    assert table.rows()[-1] == KvRow("new")
    assert table.model.rowCount() == 5 and table.model.is_placeholder(4)
    # the editor stays on the same (now real) row
    assert editor(table, 3, KEY).text() == "new"
    QTest.keyClicks(editor(table, 3, KEY), "er")
    assert table.rows()[-1].key == "newer"


def test_typing_into_value_of_invitation_row(table):
    type_into(table, 0, VALUE, "v")
    assert table.rows() == [KvRow("", "v")]


def test_empty_commit_does_not_create_rows(table):
    table.focus_cell(0, KEY)
    QTest.keyClick(editor(table, 0, KEY), Qt.Key.Key_Tab)
    assert table.rows() == []


def test_edit_existing_cells_and_description(table):
    table.set_rows(three_rows())
    type_into(table, 1, VALUE, "!")
    type_into(table, 1, DESC, "note")
    assert table.rows()[1] == KvRow("b", "2!", "note")


def test_changed_is_debounced_and_not_emitted_by_set_rows(table, qtbot):
    emitted = []
    table.changed.connect(lambda: emitted.append(1))
    table.set_rows(three_rows())
    qtbot.wait(60)
    assert emitted == []
    table.set_debounce_ms(80)
    type_into(table, 0, VALUE, "abc")
    assert emitted == []  # still debouncing
    qtbot.waitUntil(lambda: emitted == [1], timeout=2000)
    qtbot.wait(150)
    assert emitted == [1]


def test_flush_emits_pending_change_immediately(table):
    emitted = []
    table.changed.connect(lambda: emitted.append(1))
    table.set_debounce_ms(10_000)
    type_into(table, 0, KEY, "k")
    table.flush()
    assert emitted == [1]
    table.flush()
    assert emitted == [1]


# --- Toggle, delete, reorder ---


def test_checkbox_click_toggles_and_greys_out_row(table):
    table.set_rows(three_rows())
    click(table, 1, KvField.CHECK)
    assert [r.enabled for r in table.rows()] == [True, False, True]
    brush = table.model.data(cell(table, 1, KEY), Qt.ItemDataRole.ForegroundRole)
    assert brush is not None
    assert table.model.data(cell(table, 0, KEY), Qt.ItemDataRole.ForegroundRole) is None
    assert table.model.data(cell(table, 1, KvField.CHECK), Qt.ItemDataRole.CheckStateRole) == (
        Qt.CheckState.Unchecked
    )
    click(table, 1, KvField.CHECK)
    assert all(r.enabled for r in table.rows())


def test_space_toggles_checkbox_from_keyboard(table):
    table.set_rows(three_rows())
    click(table, 0, KvField.CHECK)  # toggles off and makes the cell current
    table.table_view.setFocus()
    QTest.keyClick(table.table_view, Qt.Key.Key_Space)
    assert table.rows()[0].enabled


def test_delete_button_removes_row_and_shows_on_hover(table):
    table.set_rows(three_rows())
    view = table.table_view
    rect = view.visualRect(cell(table, 1, KvField.ACTIONS))
    QTest.mouseMove(view.viewport(), rect.center())
    assert view.hover_row == 1
    QTest.mouseClick(
        view.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        delete_rect(rect).center(),
    )
    assert [r.key for r in table.rows()] == ["a", "c"]


def test_hover_events_track_the_row_and_leave_clears_it(table):
    table.set_rows(three_rows())
    view = table.table_view
    point = QPointF(view.visualRect(cell(table, 2, KEY)).center())
    event = QHoverEvent(QEvent.Type.HoverMove, point, view.viewport().mapToGlobal(point), point)
    QApplication.sendEvent(view.viewport(), event)
    assert view.hover_row == 2
    QApplication.sendEvent(view.viewport(), QEvent(QEvent.Type.HoverLeave))
    assert view.hover_row == -1


def drop_on(table: KeyValueTable, source: int, y: int) -> None:
    view = table.table_view
    mime = QMimeData()
    mime.setData(MIME_ROW, f"{id(view)}:{source}".encode())
    event = QDropEvent(
        QPointF(20, y),
        Qt.DropAction.MoveAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.dropEvent(event)


def row_y(table: KeyValueTable, row: int, lower_half: bool) -> int:
    rect = table.table_view.visualRect(cell(table, row, KEY))
    return rect.bottom() - 3 if lower_half else rect.top() + 3


def test_drag_and_drop_reorders_rows(table):
    table.set_rows(three_rows())
    drop_on(table, 0, row_y(table, 2, lower_half=True))  # after "c"
    assert [r.key for r in table.rows()] == ["b", "c", "a"]
    drop_on(table, 2, row_y(table, 0, lower_half=False))  # before "b"
    assert [r.key for r in table.rows()] == ["a", "b", "c"]
    drop_on(table, 1, row_y(table, 2, lower_half=False))  # between b and c: no-op
    assert [r.key for r in table.rows()] == ["a", "b", "c"]


def test_drop_below_rows_goes_to_end_and_foreign_drag_is_ignored(table):
    table.set_rows(three_rows())
    drop_on(table, 0, 380)
    assert [r.key for r in table.rows()] == ["b", "c", "a"]
    mime = QMimeData()
    mime.setData(MIME_ROW, b"0:0")
    event = QDropEvent(
        QPointF(5, 5),
        Qt.DropAction.MoveAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    table.table_view.dropEvent(event)
    assert [r.key for r in table.rows()] == ["b", "c", "a"]


def test_move_row_api_keeps_data(table):
    table.set_rows(three_rows())
    table.move_row(2, 0)
    assert [r.key for r in table.rows()] == ["c", "a", "b"]
    assert table.rows()[0].description == "third"


# --- Bulk Edit ---


def test_bulk_round_trip_is_lossless(table):
    rows = [
        KvRow("a", "1", "first", content_type="text/x"),
        KvRow("b", "x: y", enabled=False),
        KvRow("c", "3", "third"),
    ]
    table.set_rows(rows)
    table.set_bulk_mode(True)
    assert table.bulk_mode
    assert table.bulk_editor.toPlainText() == "a: 1\n// b: x: y\nc: 3"
    table.set_bulk_mode(False)
    assert table.rows() == rows


def test_bulk_edit_applies_changes_and_keeps_extras(table, qtbot):
    table.set_rows([KvRow("a", "1", "first"), KvRow("b", "2", "second")])
    table.set_bulk_mode(True)
    table.bulk_editor.setPlainText("b: 22\n// a: 1\nz: new\n")
    with qtbot.waitSignal(table.changed, timeout=2000):
        pass
    assert table.rows() == [
        KvRow("b", "22", "second"),
        KvRow("a", "1", "first", enabled=False),
        KvRow("z", "new"),
    ]
    table.set_bulk_mode(False)
    assert not table.bulk_mode
    assert [r.key for r in table.rows()] == ["b", "a", "z"]
    assert table.model.rowCount() == 4  # plus the invitation row


def test_bulk_mode_rows_are_current_before_debounce(table):
    table.set_debounce_ms(10_000)
    table.set_rows([KvRow("a", "1")])
    table.set_bulk_mode(True)
    table.bulk_editor.setPlainText("a: 2\nb: 3")
    assert [r.value for r in table.rows()] == ["2", "3"]


def test_bulk_button_toggles_mode_and_label(table):
    button = table.findChild(type(table._bulk_button), "kvBulkButton")
    assert button.text() == "Bulk Edit"
    button.click()
    assert table.bulk_mode and button.text() == "Key-Value Edit"
    button.click()
    assert not table.bulk_mode and button.text() == "Bulk Edit"


def test_set_rows_in_bulk_mode_refreshes_text(table):
    table.set_bulk_mode(True)
    table.set_rows([KvRow("k", "v")])
    assert table.bulk_editor.toPlainText() == "k: v"


# --- Paste ---


def test_multiline_paste_into_key_cell_makes_several_rows(table):
    QGuiApplication.clipboard().setText("Accept: */*\nX-Id=42\n// Debug: 1\n")
    table.focus_cell(0, KEY)
    QTest.keyClick(editor(table, 0, KEY), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert table.rows() == [
        KvRow("Accept", "*/*"),
        KvRow("X-Id", "42"),
        KvRow("Debug", "1", enabled=False),
    ]
    assert table.model.is_placeholder(3)


def test_paste_into_empty_row_replaces_it_and_into_filled_row_inserts_after(table):
    table.set_rows([KvRow("a", "1"), KvRow("", "")])
    table.table_view.setCurrentIndex(cell(table, 1, KEY))
    table.paste_text("x: 1\ny: 2")
    assert [r.key for r in table.rows()] == ["a", "x", "y"]
    table.table_view.setCurrentIndex(cell(table, 0, KEY))
    table.paste_text("m: 1\nn: 2")
    assert [r.key for r in table.rows()] == ["a", "m", "n", "x", "y"]


def test_single_line_paste_is_left_to_the_line_edit(table):
    QGuiApplication.clipboard().setText("just-a-key")
    table.focus_cell(0, KEY)
    QTest.keyClick(editor(table, 0, KEY), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert table.rows() == [KvRow("just-a-key")]


# --- Keyboard navigation ---


def test_tab_and_shift_tab_move_between_cells(table):
    table.set_rows(three_rows())
    table.focus_cell(0, KEY)
    QTest.keyClick(editor(table, 0, KEY), Qt.Key.Key_Tab)
    assert table.table_view.currentIndex() == cell(table, 0, VALUE)
    QTest.keyClick(editor(table, 0, VALUE), Qt.Key.Key_Tab)
    QTest.keyClick(editor(table, 0, DESC), Qt.Key.Key_Tab)  # wraps to the next row
    assert table.table_view.currentIndex() == cell(table, 1, KEY)
    assert isinstance(table.table_view.indexWidget(cell(table, 1, KEY)), QLineEdit)
    QTest.keyClick(editor(table, 1, KEY), Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert table.table_view.currentIndex() == cell(table, 0, DESC)


def test_tab_from_last_real_cell_reaches_invitation_row(table):
    table.set_rows([KvRow("a", "1")])
    table.focus_cell(0, DESC)
    QTest.keyClick(editor(table, 0, DESC), Qt.Key.Key_Tab)
    assert table.table_view.currentIndex() == cell(table, 1, KEY)
    editor(table, 1, KEY)


def test_enter_moves_down_the_column(table):
    table.set_rows(three_rows())
    table.focus_cell(0, VALUE)
    QTest.keyClick(editor(table, 0, VALUE), Qt.Key.Key_Return)
    assert table.table_view.currentIndex() == cell(table, 1, VALUE)
    editor(table, 1, VALUE)


def test_typing_in_a_current_cell_starts_editing(table):
    table.set_rows(three_rows())
    table.table_view.setCurrentIndex(cell(table, 0, KEY))
    table.table_view.setFocus()
    QTest.keyClick(table.table_view, Qt.Key.Key_Z)
    assert editor(table, 0, KEY).text() == "z"  # a key press replaces the content


# --- Modes and columns ---


def test_read_only_mode_keeps_checkboxes_working(table):
    table.set_rows(three_rows())
    table.set_read_only(True)
    assert table.model.rowCount() == 3  # no invitation row
    assert not table.model.flags(cell(table, 0, KEY)) & Qt.ItemFlag.ItemIsEditable
    table.focus_cell(0, KEY)
    assert table.table_view.indexWidget(cell(table, 0, KEY)) is None
    click(table, 0, KEY)
    assert table.table_view.indexWidget(cell(table, 0, KEY)) is None
    rect = table.table_view.visualRect(cell(table, 1, KvField.ACTIONS))
    QTest.mouseClick(
        table.table_view.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        delete_rect(rect).center(),
    )
    assert len(table.rows()) == 3
    click(table, 2, KvField.CHECK)
    assert [r.enabled for r in table.rows()] == [True, True, False]
    table.set_bulk_mode(True)
    assert not table.bulk_mode
    table.set_read_only(False)
    assert table.model.is_placeholder(3)


def test_fixed_rows_with_read_only_key_column(table):
    table.set_columns(
        [
            KvColumn(KEY, "Key", editable=False),
            KvColumn(VALUE, "Value"),
        ]
    )
    table.set_fixed_rows(True)
    table.set_rows([KvRow("id", "")])
    assert table.model.rowCount() == 1
    assert not table.model.flags(cell(table, 0, KEY)) & Qt.ItemFlag.ItemIsEditable
    assert table.model.flags(cell(table, 0, VALUE)) & Qt.ItemFlag.ItemIsEditable
    type_into(table, 0, VALUE, "42")
    assert table.rows() == [KvRow("id", "42")]


def test_row_hint_is_the_tooltip(table):
    table.set_rows([KvRow("Accept", "*/*", hint="This header was automatically added")])
    tip = table.model.data(cell(table, 0, KEY), Qt.ItemDataRole.ToolTipRole)
    assert tip == "This header was automatically added"


def test_column_visibility(theme_manager, qtbot):
    widget = KeyValueTable(form_data_columns())
    qtbot.addWidget(widget)
    widget.show()
    assert not widget.is_column_visible(KvField.CONTENT_TYPE)
    assert widget.is_column_visible(DESC)
    widget.set_column_visible(KvField.CONTENT_TYPE, True)
    widget.set_column_visible(DESC, False)
    assert widget.is_column_visible(KvField.CONTENT_TYPE)
    assert not widget.is_column_visible(DESC)


def test_variable_columns_edit_current_value(theme_manager, qtbot):
    widget = KeyValueTable(variable_columns())
    qtbot.addWidget(widget)
    widget.show()
    widget.set_rows([KvRow("base", "https://x", current_value="http://l")])
    type_into(widget, 0, KvField.CURRENT_VALUE, "!")
    assert widget.rows()[0].current_value == "http://l!"
    assert widget.rows()[0].value == "https://x"
    widget.set_bulk_mode(True)
    widget.set_bulk_mode(False)
    assert widget.rows()[0].current_value == "http://l!"


def test_editor_factory_is_pluggable(table):
    class Special(QLineEdit):
        pass

    seen: list[KvField] = []

    def factory(field, parent):
        seen.append(field)
        return Special(parent)

    table.set_editor_factory(factory)
    type_into(table, 0, KEY, "k")
    assert isinstance(editor(table, 0, KEY), Special)
    assert seen[0] == KEY
    assert table.rows() == [KvRow("k")]


# --- form-data ---


@pytest.fixture
def form(theme_manager, qtbot):
    theme_manager.apply("dark")
    widget = KeyValueTable(form_data_columns(), debounce_ms=20)
    qtbot.addWidget(widget)
    widget.resize(900, 400)
    widget.show()
    return widget


def test_type_selector_switches_row_to_file(form):
    form.set_rows([KvRow("avatar", "stale")])
    click(form, 0, KEY, dx=form.table_view.visualRect(cell(form, 0, KEY)).width() - 20)
    menu = form.table_view.findChild(QMenu, "kvTypeMenu")
    assert menu is not None
    file_action = next(a for a in menu.actions() if a.data() == "file")
    file_action.trigger()
    assert form.rows()[0].kind == "file"
    # the Value cell of a File row is no longer a text editor
    assert not form.model.flags(cell(form, 0, VALUE)) & Qt.ItemFlag.ItemIsEditable


def test_clicking_a_file_value_opens_the_picker(form):
    asked: list[list[str]] = []

    def picker(parent, current):
        asked.append(current)
        return ["C:/data/a.txt", "C:/data/b.txt"]

    form.set_file_picker(picker)
    form.set_rows([KvRow("upload", kind="file")])
    click(form, 0, VALUE)
    assert asked == [[]]
    assert form.rows()[0].files == ("C:/data/a.txt", "C:/data/b.txt")
    click(form, 0, VALUE)
    assert asked[1] == ["C:/data/a.txt", "C:/data/b.txt"]


def test_cancelled_picker_keeps_files(form):
    form.set_file_picker(lambda parent, current: None)
    form.set_rows([KvRow("upload", kind="file", files=("C:/x.bin",))])
    click(form, 0, VALUE)
    assert form.rows()[0].files == ("C:/x.bin",)


def test_content_type_column_is_editable_when_shown(form):
    form.set_column_visible(KvField.CONTENT_TYPE, True)
    form.set_rows([KvRow("n", "v")])
    type_into(form, 0, KvField.CONTENT_TYPE, "text/plain")
    assert form.rows()[0].content_type == "text/plain"


def test_form_data_bulk_round_trip_keeps_files(form):
    rows = [KvRow("n", "v", "d"), KvRow("f", kind="file", files=("C:/a.txt", "C:/b.txt"))]
    form.set_rows(rows)
    form.set_bulk_mode(True)
    form.set_bulk_mode(False)
    assert form.rows() == rows


# --- Rendering and performance ---


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_renders_in_both_themes(theme_manager, qtbot, theme):
    theme_manager.apply(theme)
    widget = KeyValueTable(form_data_columns())
    qtbot.addWidget(widget)
    widget.resize(900, 300)
    widget.set_rows(
        [
            KvRow("a", "1", enabled=False),
            KvRow("f", kind="file", files=("C:/x.txt",)),
            KvRow("g", kind="file"),
        ]
    )
    widget.show()
    QTest.mouseMove(
        widget.table_view.viewport(), widget.table_view.visualRect(cell(widget, 0, KEY)).center()
    )
    image = widget.grab().toImage()
    assert image.width() > 0
    corner = image.pixelColor(image.width() - 5, image.height() - 5)
    expected = theme_manager.color("bg.input")
    assert corner.name() == expected.name()


def test_one_thousand_rows_are_fast(table, qtbot):
    rows = [KvRow(f"key{i}", f"value {i}", f"row {i}") for i in range(1000)]
    started = time.perf_counter()
    table.set_rows(rows)
    table.table_view.viewport().grab()
    load = time.perf_counter() - started
    assert load < 0.25, load
    bar = table.table_view.verticalScrollBar()
    started = time.perf_counter()
    for step in range(0, bar.maximum(), max(bar.maximum() // 40, 1)):
        bar.setValue(step)
        table.table_view.viewport().grab()
    per_frame = (time.perf_counter() - started) / 40
    assert per_frame < 0.05, per_frame
    started = time.perf_counter()
    table.set_bulk_mode(True)
    table.set_bulk_mode(False)
    assert time.perf_counter() - started < 0.5
    assert table.rows() == rows
