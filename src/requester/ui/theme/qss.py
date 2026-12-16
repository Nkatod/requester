"""QSS generation from tokens (UI_SPEC section 2).

Buttons pick a look from the dynamic property ``variant``: ``primary``, ``secondary``
(the default), ``ghost`` or ``danger``. After changing the property at runtime call
``style().unpolish(w); style().polish(w)``.

Row heights of tables and trees are set here for QTreeView items only; QTableView row
height (``HEIGHTS.table_row``) is applied by the view code via
``verticalHeader().setDefaultSectionSize``.
"""

from string import Template

from requester.ui.theme.tokens import (
    HEIGHTS,
    RADIUS,
    SPACING,
    UI_FONT_SIZE_HEADING,
    UI_FONT_SIZE_SMALL,
    WIDTHS,
    ColorTokens,
)

_TEMPLATE = Template(
    """
* {
    font-family: "$ui_family";
    font-size: ${ui_px}px;
    color: $text_primary;
    outline: 0;
}
QWidget:disabled { color: $text_disabled; }
QMainWindow, QDialog { background: $bg_base; }
QMainWindow::separator { background: $border_default; width: 1px; height: 1px; }
QStatusBar { background: $bg_surface; border-top: 1px solid $border_default; min-height: ${h_status}px; }
QStatusBar::item { border: 0; }
QToolBar { background: $bg_surface; border: 0; spacing: ${sp_xs}px; padding: ${sp_xs}px; }
QLabel { background: transparent; }
QLabel[role="secondary"] { color: $text_secondary; }
QLabel[role="small"] { color: $text_secondary; font-size: ${small_px}px; }
QLabel[role="heading"] { font-size: ${heading_px}px; font-weight: 600; }
QFrame[frameShape="4"], QFrame[frameShape="5"] { color: $border_default; background: $border_default; }

/* --- Tabs --- */
QTabWidget::pane { border: 0; border-top: 1px solid $border_default; background: $bg_base; }
QTabBar { background: $bg_surface; qproperty-drawBase: 0; }
QTabBar::tab {
    background: transparent; color: $text_secondary; padding: 0 ${sp_md}px;
    min-height: ${h_tab}px; border: 0; border-bottom: 2px solid transparent;
}
QTabBar::tab:hover { background: $bg_hover; color: $text_primary; }
QTabBar::tab:selected { color: $text_primary; border-bottom: 2px solid $accent_primary; background: $bg_base; }
QTabBar::tab:disabled { color: $text_disabled; }
QTabBar::close-button { subcontrol-position: right; margin: 0 0 0 ${sp_xs}px; }
QTabBar QToolButton { background: $bg_surface; border: 0; }

/* --- Views --- */
QAbstractItemView {
    background: $bg_input; alternate-background-color: $bg_surface;
    border: 1px solid $border_default; selection-background-color: $bg_selected;
    selection-color: $text_primary;
}
QTreeView, QListView { background: $bg_surface; border: 0; show-decoration-selected: 1; }
QTreeView::item { min-height: ${h_tree}px; padding: 0 ${sp_xs}px; border: 0; }
QListView::item { min-height: ${h_tree}px; padding: 0 ${sp_sm}px; }
QTreeView::item:hover, QListView::item:hover, QTableView::item:hover { background: $bg_hover; }
QTreeView::item:selected, QListView::item:selected, QTableView::item:selected {
    background: $bg_selected; color: $text_primary;
}
QTreeView::item:disabled, QTableView::item:disabled { color: $text_disabled; }
QTreeView::branch { background: transparent; }
QTreeView::branch:has-children:closed { image: url("$g_chevron_right"); }
QTreeView::branch:has-children:open { image: url("$g_chevron_down"); }
QTableView { gridline-color: $border_default; }
QTableView::item { padding: 0 ${sp_sm}px; border: 0; }
QTableView QTableCornerButton::section { background: $bg_surface; border: 0; }
QHeaderView { background: $bg_surface; border: 0; }
QHeaderView::section {
    background: $bg_surface; color: $text_secondary; padding: 0 ${sp_sm}px; min-height: ${h_table}px;
    border: 0; border-right: 1px solid $border_default; border-bottom: 1px solid $border_default;
    font-weight: 600;
}

/* --- Inputs --- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox {
    background: $bg_input; border: 1px solid $border_default; border-radius: ${r_control}px;
    padding: 3px ${sp_sm}px; selection-background-color: $selection; selection-color: $text_primary;
}
QLineEdit { min-height: ${h_control}px; padding-top: 0; padding-bottom: 0; }
QPlainTextEdit, QTextEdit { border-radius: 0; padding: ${sp_xs}px; font-family: "$mono_family"; font-size: ${mono_px}px; }
QLineEdit:hover, QPlainTextEdit:hover, QTextEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QComboBox:hover { border-color: $border_strong; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus { border-color: $accent_primary; }
QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QComboBox:disabled {
    color: $text_disabled; background: $bg_surface;
}
QLineEdit[readOnly="true"] { background: $bg_surface; }
QLineEdit[role="mono"] { font-family: "$mono_family"; font-size: ${mono_px}px; }
QLineEdit[invalid="true"] { border-color: $danger; }

QComboBox {
    background: $bg_input; border: 1px solid $border_default; border-radius: ${r_control}px;
    padding: 0 ${sp_sm}px; min-height: ${h_control}px;
}
QComboBox::drop-down { border: 0; width: 20px; }
QComboBox::down-arrow { image: url("$g_chevron_down"); width: 16px; height: 16px; }
QComboBox QAbstractItemView {
    background: $bg_elevated; border: 1px solid $border_strong; padding: ${sp_xs}px;
    selection-background-color: $bg_selected; outline: 0;
}
QComboBox QAbstractItemView::item { min-height: ${h_control}px; padding: 0 ${sp_sm}px; }
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    border: 0; width: 16px; background: transparent;
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url("$g_chevron_up"); width: 12px; height: 12px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url("$g_chevron_down"); width: 12px; height: 12px; }

/* --- Buttons --- */
QPushButton {
    background: $bg_hover; color: $text_primary; border: 1px solid $border_default;
    border-radius: ${r_control}px; padding: 0 ${sp_md}px; min-height: ${h_control}px;
}
QPushButton:hover { background: $bg_selected; border-color: $border_strong; }
QPushButton:pressed { background: $bg_input; }
QPushButton:focus { border-color: $accent_primary; }
QPushButton:disabled { color: $text_disabled; background: $bg_surface; border-color: $border_default; }
QPushButton[variant="primary"] {
    background: $accent_primary; color: $text_on_accent; border: 1px solid $accent_primary; font-weight: 600;
}
QPushButton[variant="primary"]:hover { background: $accent_primary_hover; border-color: $accent_primary_hover; }
QPushButton[variant="primary"]:pressed { background: $accent_primary_hover; }
QPushButton[variant="primary"]:disabled { background: $bg_selected; color: $text_disabled; border-color: $bg_selected; }
QPushButton[variant="secondary"] { background: $bg_hover; }
QPushButton[variant="ghost"] { background: transparent; border: 1px solid transparent; }
QPushButton[variant="ghost"]:hover { background: $bg_hover; border-color: transparent; }
QPushButton[variant="ghost"]:pressed { background: $bg_selected; }
QPushButton[variant="ghost"]:disabled { background: transparent; border-color: transparent; }
QPushButton[variant="danger"] { background: transparent; color: $danger; border: 1px solid $danger; }
QPushButton[variant="danger"]:hover { background: $danger; color: $text_on_accent; border-color: $danger; }
QPushButton[variant="danger"]:disabled { color: $text_disabled; border-color: $border_default; background: transparent; }
QPushButton::menu-indicator { image: url("$g_chevron_down"); subcontrol-position: right center; right: 6px; width: 12px; }

QToolButton {
    background: transparent; border: 1px solid transparent; border-radius: ${r_control}px;
    padding: ${sp_xs}px; color: $text_primary;
}
QToolButton:hover { background: $bg_hover; }
QToolButton:pressed, QToolButton:checked { background: $bg_selected; }
QToolButton:focus { border-color: $accent_primary; }
QToolButton:disabled { color: $text_disabled; }
QToolButton::menu-indicator { image: none; }

/* --- Checkbox / radio --- */
QCheckBox, QRadioButton { spacing: ${sp_sm}px; background: transparent; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 16px; height: 16px; border: 1px solid $border_strong; background: $bg_input;
}
QCheckBox::indicator { border-radius: 3px; }
QRadioButton::indicator { border-radius: 9px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: $accent_primary; }
QCheckBox::indicator:checked { background: $accent_primary; border-color: $accent_primary; image: url("$g_check"); }
QRadioButton::indicator:checked { background: $accent_primary; border-color: $accent_primary; image: url("$g_radio_dot"); }
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { background: $bg_surface; border-color: $border_default; }
QCheckBox:focus, QRadioButton:focus { color: $text_primary; }

/* --- Splitter, scrollbars --- */
QSplitter::handle { background: $border_default; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QSplitter::handle:hover, QSplitter::handle:pressed { background: $accent_primary; }

QScrollBar:vertical { background: transparent; width: ${sb}px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: ${sb}px; margin: 0; }
QScrollBar::handle { background: $border_strong; border-radius: 3px; min-height: 24px; min-width: 24px; margin: 1px; }
QScrollBar::handle:hover, QScrollBar::handle:pressed { background: $text_disabled; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent; border: 0; width: 0; height: 0;
}
QAbstractScrollArea::corner { background: transparent; }

/* --- Menus, tooltips, progress --- */
QMenu {
    background: $bg_elevated; border: 1px solid $border_strong; border-radius: ${r_popup}px; padding: ${sp_xs}px;
}
QMenu::item { padding: 6px 24px 6px ${sp_md}px; border-radius: ${r_control}px; min-height: 18px; }
QMenu::item:selected { background: $bg_hover; }
QMenu::item:disabled { color: $text_disabled; }
QMenu::separator { height: 1px; background: $border_default; margin: ${sp_xs}px ${sp_sm}px; }
QMenu::indicator { width: 16px; height: 16px; }
QMenuBar { background: $bg_surface; }
QMenuBar::item { padding: ${sp_xs}px ${sp_sm}px; background: transparent; border-radius: ${r_control}px; }
QMenuBar::item:selected { background: $bg_hover; }
QToolTip {
    background: $bg_elevated; color: $text_primary; border: 1px solid $border_strong;
    border-radius: ${r_control}px; padding: ${sp_xs}px ${sp_sm}px;
}
QProgressBar {
    background: $bg_selected; border: 0; border-radius: 2px; max-height: 4px; min-height: 4px; text-align: center;
}
QProgressBar::chunk { background: $accent_primary; border-radius: 2px; }
QGroupBox { border: 1px solid $border_default; border-radius: ${r_popup}px; margin-top: ${sp_md}px; padding-top: ${sp_sm}px; }
QGroupBox::title { subcontrol-origin: margin; left: ${sp_md}px; padding: 0 ${sp_xs}px; color: $text_secondary; }
QDialogButtonBox { background: transparent; }
"""  # noqa: E501
)


def generate_qss(
    tokens: ColorTokens,
    *,
    ui_family: str,
    ui_px: int,
    mono_family: str,
    mono_px: int,
    glyphs: dict[str, str],
) -> str:
    """Render the application stylesheet for ``tokens``.

    ``glyphs`` maps glyph names from :mod:`requester.ui.theme.assets` to file paths.
    """
    values: dict[str, str | int] = {
        **{k.replace(".", "_"): v for k, v in tokens.items().items()},
        "ui_family": ui_family,
        "ui_px": ui_px,
        "small_px": min(UI_FONT_SIZE_SMALL, ui_px),
        "heading_px": max(UI_FONT_SIZE_HEADING, ui_px + 1),
        "mono_family": mono_family,
        "mono_px": mono_px,
        "sp_xs": SPACING.xs,
        "sp_sm": SPACING.sm,
        "sp_md": SPACING.md,
        "sp_lg": SPACING.lg,
        "r_control": RADIUS.control,
        "r_popup": RADIUS.popup,
        "h_tab": HEIGHTS.tab_row - 2,  # the 2px selected underline is added to the tab
        "h_table": HEIGHTS.table_row,
        "h_tree": HEIGHTS.tree_row,
        "h_status": HEIGHTS.status_bar,
        "h_control": HEIGHTS.control,
        "sb": WIDTHS.scrollbar,
        **{f"g_{k.replace('-', '_')}": v for k, v in glyphs.items()},
    }
    return _TEMPLATE.substitute(values)
