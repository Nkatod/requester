"""UI test setup: headless Qt and a clean theme state for every test."""

import os
from collections.abc import Iterator

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def theme_manager(qapp) -> Iterator[ThemeManager]:  # noqa: F821
    """A ThemeManager on the shared QApplication; stylesheet and palette are reset afterwards."""
    from requester.ui.theme import ThemeManager, manager

    palette = qapp.palette()
    font = qapp.font()
    tm = ThemeManager(qapp)
    yield tm
    tm.deleteLater()
    qapp.setStyleSheet("")
    qapp.setPalette(palette)
    qapp.setFont(font)
    manager._current = "dark"
