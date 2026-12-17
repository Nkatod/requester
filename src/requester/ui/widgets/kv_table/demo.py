"""Manual harness for KeyValueTable: all presets in tabs with a theme switcher.

Run: ``uv run python -m requester.ui.widgets.kv_table.demo``.
"""

import sys

from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from requester.ui.theme import ThemeManager
from requester.ui.theme.tokens import ThemeMode
from requester.ui.widgets.kv_table import (
    KeyValueTable,
    KvRow,
    form_data_columns,
    variable_columns,
)

_THEMES: tuple[tuple[str, ThemeMode], ...] = (
    ("Dark", "dark"),
    ("Light", "light"),
    ("System", "system"),
)


class DemoWindow(QMainWindow):
    """Window with a table per preset: params, headers (read-only), form-data, variables."""

    def __init__(self, theme_manager: ThemeManager) -> None:
        super().__init__()
        self.setWindowTitle("KeyValueTable demo")
        self.resize(980, 520)
        self.theme_manager = theme_manager
        self.params = KeyValueTable()
        self.params.set_rows(
            [
                KvRow("page", "1", "Page number"),
                KvRow("per_page", "50"),
                KvRow("debug", "true", enabled=False),
                KvRow("q", "{{search}}", "Free text"),
            ]
        )
        self.headers = KeyValueTable()
        self.headers.set_read_only(True)
        self.headers.set_rows(
            [
                KvRow("Accept", "*/*", hint=self.tr("This header was automatically added")),
                KvRow("Connection", "keep-alive"),
                KvRow("Cache-Control", "no-cache", enabled=False),
            ]
        )
        self.form = KeyValueTable(form_data_columns())
        self.form.set_rows(
            [
                KvRow("name", "Ada"),
                KvRow("avatar", kind="file", files=("C:/Users/ada/avatar.png",)),
                KvRow("attachment", kind="file"),
            ]
        )
        self.variables = KeyValueTable(variable_columns())
        self.variables.set_bulk_edit_available(False)
        self.variables.set_rows(
            [KvRow("base_url", "https://example.test", current_value="http://localhost:8765")]
        )
        self.large = KeyValueTable()
        self.large.set_rows([KvRow(f"key{i}", f"value {i}", f"row {i}") for i in range(1000)])
        tabs = QTabWidget()
        for title, widget in (
            ("Params", self.params),
            ("Headers (read-only)", self.headers),
            ("form-data", self.form),
            ("Variables", self.variables),
            ("1000 rows", self.large),
        ):
            page = QWidget()
            QVBoxLayout(page).addWidget(widget)
            tabs.addTab(page, title)
        self.tabs = tabs

        self.theme_combo = QComboBox()
        for label, mode in _THEMES:
            self.theme_combo.addItem(label, mode)
        self.theme_combo.currentIndexChanged.connect(
            lambda: theme_manager.apply(self.theme_combo.currentData())
        )
        top = QHBoxLayout()
        top.addWidget(QLabel("Theme"))
        top.addWidget(self.theme_combo)
        top.addStretch(1)
        root = QWidget()
        column = QVBoxLayout(root)
        column.addLayout(top)
        column.addWidget(tabs, 1)
        self.setCentralWidget(root)


def main(argv: list[str] | None = None) -> int:
    """Open the demo window."""
    app = QApplication(argv if argv is not None else sys.argv)
    manager = ThemeManager(app)
    manager.apply("dark")
    window = DemoWindow(manager)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
