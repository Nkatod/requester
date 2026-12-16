"""ThemeManager: apply, system mode, live switching, fonts, palette."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QMainWindow, QPushButton

from requester.ui.theme import current_theme, current_tokens
from requester.ui.theme import manager as manager_module
from requester.ui.theme.tokens import DARK, LIGHT


def test_apply_sets_stylesheet_palette_and_signal(theme_manager, qapp, qtbot):
    with qtbot.waitSignal(theme_manager.theme_changed) as blocker:
        theme_manager.apply("light")
    assert blocker.args == ["light"]
    assert theme_manager.theme == "light" and theme_manager.mode == "light"
    assert LIGHT.accent_primary in qapp.styleSheet()
    assert qapp.palette().color(QPalette.ColorRole.Window).name().upper() == LIGHT.bg_base
    assert current_theme() == "light" and current_tokens() is LIGHT


def test_switch_on_the_fly_restyles_live_widget(theme_manager, qapp, qtbot):
    theme_manager.apply("dark")
    window = QMainWindow()
    qtbot.addWidget(window)
    window.resize(120, 80)
    window.show()
    assert window.grab().toImage().pixelColor(5, 5).name().upper() == DARK.bg_base
    theme_manager.apply("light")
    assert window.grab().toImage().pixelColor(5, 5).name().upper() == LIGHT.bg_base
    assert DARK.accent_primary not in qapp.styleSheet()


def test_reapplying_same_state_does_not_emit(theme_manager, qtbot):
    theme_manager.apply("dark")
    with qtbot.assertNotEmitted(theme_manager.theme_changed):
        theme_manager.apply("dark")


def test_system_mode_follows_os_scheme(theme_manager, monkeypatch, qtbot):
    scheme = {"value": "light"}
    monkeypatch.setattr(manager_module, "system_theme", lambda: scheme["value"])
    theme_manager.apply("system")
    assert theme_manager.mode == "system" and theme_manager.theme == "light"

    scheme["value"] = "dark"
    with qtbot.waitSignal(theme_manager.theme_changed) as blocker:
        theme_manager._on_color_scheme_changed(Qt.ColorScheme.Dark)
    assert blocker.args == ["dark"] and theme_manager.theme == "dark"


def test_os_scheme_change_ignored_in_explicit_mode(theme_manager, monkeypatch, qtbot):
    monkeypatch.setattr(manager_module, "system_theme", lambda: "light")
    theme_manager.apply("dark")
    with qtbot.assertNotEmitted(theme_manager.theme_changed):
        theme_manager._on_color_scheme_changed(Qt.ColorScheme.Light)
    assert theme_manager.theme == "dark"


def test_system_theme_resolves_to_a_known_name(qapp):
    assert manager_module.system_theme() in ("dark", "light")


def test_set_fonts_regenerates_qss(theme_manager, qapp, qtbot):
    theme_manager.apply("dark")
    with qtbot.waitSignal(theme_manager.theme_changed):
        theme_manager.set_fonts(ui_size=16, mono_size=15)
    assert "font-size: 16px" in qapp.styleSheet()
    assert "font-size: 15px" in qapp.styleSheet()
    assert qapp.font().pixelSize() == 16
    assert theme_manager.ui_font().pixelSize() == 16
    assert theme_manager.mono_font().pixelSize() == 15
    assert theme_manager.mono_font().fixedPitch()


def test_palette_and_color_helpers(theme_manager):
    theme_manager.apply("light")
    assert theme_manager.color("text.primary").name().upper() == LIGHT.text_primary
    palette = theme_manager.palette()
    assert palette.color(QPalette.ColorRole.Base).name().upper() == LIGHT.bg_input
    disabled = palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
    assert disabled.name().upper() == LIGHT.text_disabled


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_polish_variant_property_after_runtime_change(theme_manager, qtbot, mode):
    theme_manager.apply(mode)
    button = QPushButton("x")
    qtbot.addWidget(button)
    button.setProperty("variant", "danger")
    style = button.style()
    style.unpolish(button)
    style.polish(button)
    assert button.property("variant") == "danger"
