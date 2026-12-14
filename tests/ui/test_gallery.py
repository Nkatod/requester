"""Gallery smoke test: builds in both themes and switches on the fly."""

import pytest
from PySide6.QtWidgets import QPushButton

from requester.ui.theme.gallery import VARIANTS, GalleryWindow


@pytest.fixture
def gallery(theme_manager, qtbot):
    theme_manager.apply("dark")
    window = GalleryWindow(theme_manager)
    qtbot.addWidget(window)
    window.show()
    return window


def test_gallery_shows_all_button_variants(gallery):
    variants = {b.property("variant") for b in gallery.findChildren(QPushButton)}
    assert set(VARIANTS) <= variants


def test_gallery_switches_theme_without_restart(gallery, theme_manager, qapp):
    combo = gallery.theme_combo
    combo.setCurrentIndex(combo.findData("light"))
    assert theme_manager.theme == "light"
    assert "light" in gallery.statusBar().currentMessage()
    combo.setCurrentIndex(combo.findData("dark"))
    assert theme_manager.theme == "dark"
    assert gallery.grab().width() > 0


def test_gallery_font_scale(gallery, theme_manager, qapp):
    gallery.font_spin.setValue(16)
    assert "font-size: 16px" in qapp.styleSheet()
