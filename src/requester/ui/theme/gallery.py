"""Style gallery: every styled widget, method labels and statuses, with a theme switcher.

Run: ``uv run python -m requester.ui.theme.gallery``.
"""

import sys

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from requester.ui.icons import app_icon, icon, method_color, method_label, status_color
from requester.ui.theme import ThemeManager
from requester.ui.theme.tokens import HEIGHTS, MONO_FONT_SIZE, UI_FONT_SIZE, ThemeMode

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "PROPFIND")
STATUSES = (101, 200, 204, 301, 404, 500)
VARIANTS = ("primary", "secondary", "ghost", "danger")
THEME_CHOICES: tuple[tuple[str, ThemeMode], ...] = (
    ("System", "system"),
    ("Dark", "dark"),
    ("Light", "light"),
)


def _tr(text: str) -> str:
    return QCoreApplication.translate("Gallery", text)


class GalleryWindow(QMainWindow):
    """Window showing all themed widgets; re-reads icons and colours on ``theme_changed``."""

    def __init__(self, manager: ThemeManager) -> None:
        super().__init__()
        self._manager = manager
        self.setWindowTitle(self.tr("Requester - style gallery"))
        self.setWindowIcon(app_icon())
        self.resize(1100, 760)

        self._method_items: list[tuple[QTreeWidgetItem, str]] = []
        self._status_labels: list[tuple[QLabel, int]] = []
        self._method_labels: list[tuple[QLabel, str]] = []
        self._icon_buttons: list[tuple[QToolButton, str]] = []

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_tree())
        splitter.addWidget(self._build_tabs())
        splitter.setSizes([260, 840])
        root.addWidget(splitter, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage(self.tr("Ready"))

        manager.theme_changed.connect(self._refresh)
        self._refresh()

    # --- Building ---

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setFixedHeight(HEIGHTS.header)
        lay = QHBoxLayout(header)
        title = QLabel(self.tr("Style gallery"))
        title.setProperty("role", "heading")
        lay.addWidget(title)
        lay.addStretch(1)

        lay.addWidget(QLabel(self.tr("Theme")))
        self.theme_combo = QComboBox()
        self.theme_combo.setAccessibleName(self.tr("Theme"))
        for label, mode in THEME_CHOICES:
            self.theme_combo.addItem(self.tr(label), mode)
        index = self.theme_combo.findData(self._manager.mode)
        self.theme_combo.setCurrentIndex(max(0, index))
        self.theme_combo.currentIndexChanged.connect(self._on_theme_selected)
        lay.addWidget(self.theme_combo)

        lay.addWidget(QLabel(self.tr("UI font")))
        self.font_spin = QSpinBox()
        self.font_spin.setAccessibleName(self.tr("UI font size"))
        self.font_spin.setRange(10, 20)
        self.font_spin.setValue(UI_FONT_SIZE)
        self.font_spin.setSuffix(" px")
        self.font_spin.valueChanged.connect(self._on_font_changed)
        lay.addWidget(self.font_spin)
        return header

    def _build_tree(self) -> QWidget:
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        folder = QTreeWidgetItem(self.tree, [self.tr("Sample collection")])
        for method in METHODS:
            item = QTreeWidgetItem(folder, [f"{method_label(method):<5} /resource"])
            self._method_items.append((item, method))
        folder.setExpanded(True)
        return self.tree

    def _build_tabs(self) -> QWidget:
        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        tabs.addTab(self._wrap(self._build_controls()), self.tr("Controls"))
        tabs.addTab(self._wrap(self._build_semantics()), self.tr("Methods and statuses"))
        tabs.addTab(self._build_table(), self.tr("Table"))
        tabs.addTab(self._build_editor(), self.tr("Editor"))
        return tabs

    @staticmethod
    def _wrap(widget: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(widget)
        return area

    def _build_controls(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)

        buttons = QGroupBox(self.tr("Buttons"))
        row = QHBoxLayout(buttons)
        for variant in VARIANTS:
            button = QPushButton(self.tr(variant.capitalize()))
            button.setProperty("variant", variant)
            row.addWidget(button)
        disabled = QPushButton(self.tr("Disabled"))
        disabled.setProperty("variant", "primary")
        disabled.setEnabled(False)
        row.addWidget(disabled)
        menu_button = QPushButton(self.tr("With menu"))
        menu = QMenu(menu_button)
        menu.addAction(self.tr("First action"))
        menu.addAction(self.tr("Second action"))
        menu.addSeparator()
        disabled_action = menu.addAction(self.tr("Disabled action"))
        disabled_action.setEnabled(False)
        menu_button.setMenu(menu)
        row.addWidget(menu_button)
        row.addStretch(1)
        lay.addWidget(buttons)

        tools = QGroupBox(self.tr("Tool buttons"))
        trow = QHBoxLayout(tools)
        for name, tip in (
            ("plus", self.tr("Add")),
            ("content-copy", self.tr("Copy")),
            ("delete-outline", self.tr("Delete")),
            ("cog-outline", self.tr("Settings")),
            ("history", self.tr("History")),
        ):
            btn = QToolButton()
            btn.setToolTip(tip)
            btn.setAccessibleName(tip)
            self._icon_buttons.append((btn, name))
            trow.addWidget(btn)
        toggle = QToolButton()
        toggle.setText(self.tr("Checked"))
        toggle.setCheckable(True)
        toggle.setChecked(True)
        trow.addWidget(toggle)
        trow.addStretch(1)
        lay.addWidget(tools)

        fields = QGroupBox(self.tr("Inputs"))
        grid = QGridLayout(fields)
        line = QLineEdit(self.tr("https://api.example.com/items"))
        line.setPlaceholderText(self.tr("Enter URL"))
        empty = QLineEdit()
        empty.setPlaceholderText(self.tr("Placeholder"))
        readonly = QLineEdit(self.tr("Read-only value"))
        readonly.setReadOnly(True)
        invalid = QLineEdit(self.tr("Invalid value"))
        invalid.setProperty("invalid", True)
        off = QLineEdit(self.tr("Disabled"))
        off.setEnabled(False)
        combo = QComboBox()
        combo.addItems([self.tr("JSON"), self.tr("XML"), self.tr("Text")])
        spin = QSpinBox()
        spin.setValue(30)
        for i, w in enumerate((line, empty, readonly, invalid, off, combo, spin)):
            grid.addWidget(w, i // 2, i % 2)
        lay.addWidget(fields)

        toggles = QGroupBox(self.tr("Checkboxes, radios, progress"))
        t = QHBoxLayout(toggles)
        for text, checked, enabled in (
            (self.tr("Checked"), True, True),
            (self.tr("Unchecked"), False, True),
            (self.tr("Disabled"), True, False),
        ):
            cb = QCheckBox(text)
            cb.setChecked(checked)
            cb.setEnabled(enabled)
            t.addWidget(cb)
        for text, checked in ((self.tr("Radio on"), True), (self.tr("Radio off"), False)):
            rb = QRadioButton(text)
            rb.setChecked(checked)
            t.addWidget(rb)
        progress = QProgressBar()
        progress.setRange(0, 100)
        progress.setValue(60)
        progress.setTextVisible(False)
        progress.setFixedWidth(160)
        t.addWidget(progress)
        t.addStretch(1)
        lay.addWidget(toggles)
        lay.addStretch(1)
        return page

    def _build_semantics(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        methods = QGroupBox(self.tr("HTTP methods"))
        mrow = QHBoxLayout(methods)
        for method in METHODS:
            label = QLabel(method_label(method))
            label.setToolTip(method)
            self._method_labels.append((label, method))
            mrow.addWidget(label)
        mrow.addStretch(1)
        lay.addWidget(methods)

        statuses = QGroupBox(self.tr("Status codes"))
        srow = QHBoxLayout(statuses)
        for code in STATUSES:
            label = QLabel(str(code))
            self._status_labels.append((label, code))
            srow.addWidget(label)
        srow.addStretch(1)
        lay.addWidget(statuses)

        text = QGroupBox(self.tr("Text roles"))
        trow = QVBoxLayout(text)
        trow.addWidget(QLabel(self.tr("Primary text")))
        secondary = QLabel(self.tr("Secondary text"))
        secondary.setProperty("role", "secondary")
        trow.addWidget(secondary)
        small = QLabel(self.tr("Small caption"))
        small.setProperty("role", "small")
        trow.addWidget(small)
        disabled = QLabel(self.tr("Disabled text"))
        disabled.setEnabled(False)
        trow.addWidget(disabled)
        lay.addWidget(text)
        lay.addStretch(1)
        return page

    def _build_table(self) -> QWidget:
        table = QTableWidget(6, 3)
        table.setHorizontalHeaderLabels([self.tr("Key"), self.tr("Value"), self.tr("Description")])
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(HEIGHTS.table_row)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setShowGrid(False)
        for r in range(6):
            for c, text in enumerate((f"key-{r}", f"value-{r}", self.tr("Sample row"))):
                table.setItem(r, c, QTableWidgetItem(text))
        return table

    def _build_editor(self) -> QWidget:
        editor = QPlainTextEdit()
        editor.setPlainText('{\n  "name": "Requester",\n  "items": [1, 2, 3]\n}\n')
        return editor

    # --- Behaviour ---

    def _on_theme_selected(self) -> None:
        mode = self.theme_combo.currentData()
        self._manager.apply(mode)

    def _on_font_changed(self, value: int) -> None:
        self._manager.set_fonts(value, MONO_FONT_SIZE)

    def _refresh(self) -> None:
        """Re-read colours and icons that are set from code rather than QSS."""
        for item, method in self._method_items:
            item.setForeground(0, QBrush(method_color(method)))
        for label, method in self._method_labels:
            label.setStyleSheet(f"color: {method_color(method).name()}; font-weight: 600;")
        for label, code in self._status_labels:
            label.setStyleSheet(f"color: {status_color(code).name()}; font-weight: 600;")
        for button, name in self._icon_buttons:
            button.setIcon(icon(name, "text.secondary"))
        self.statusBar().showMessage(
            self.tr("Theme: {0} (mode: {1})").format(self._manager.theme, self._manager.mode)
        )


def main(argv: list[str] | None = None) -> int:
    """Open the gallery window."""
    app = QApplication(list(sys.argv if argv is None else argv))
    app.setApplicationName("Requester")
    manager = ThemeManager(app)
    manager.apply("dark")
    window = GalleryWindow(manager)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
