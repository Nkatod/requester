"""Font selection: UI and monospace families with fallback chains (UI_SPEC 2.3)."""

from collections.abc import Iterable

from PySide6.QtGui import QFont, QFontDatabase

from requester.ui.theme.tokens import (
    MONO_FONT_CHAIN,
    MONO_FONT_SIZE,
    UI_FONT_CHAIN,
    UI_FONT_SIZE,
)

_MIN_PIXEL_SIZE = 8


def pick_family(candidates: Iterable[str], available: Iterable[str] | None = None) -> str | None:
    """Return the first candidate installed on the system (case-insensitive), or ``None``."""
    installed = {
        f.casefold() for f in (QFontDatabase.families() if available is None else available)
    }
    for name in candidates:
        if name.casefold() in installed:
            return name
    return None


def ui_family() -> str:
    """Return the UI font family: first installed of the chain, else the system default."""
    return (
        pick_family(UI_FONT_CHAIN)
        or QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()
    )


def mono_family(preferred: str | None = None) -> str:
    """Return the monospace family: ``preferred`` (a setting) if installed, then the chain."""
    chain = (preferred, *MONO_FONT_CHAIN) if preferred else MONO_FONT_CHAIN
    return (
        pick_family(chain) or QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    )


def make_ui_font(
    pixel_size: int = UI_FONT_SIZE, *, weight: QFont.Weight = QFont.Weight.Normal
) -> QFont:
    """Build the UI font with the given pixel size."""
    font = QFont(ui_family())
    font.setPixelSize(max(_MIN_PIXEL_SIZE, pixel_size))
    font.setWeight(weight)
    return font


def make_mono_font(pixel_size: int = MONO_FONT_SIZE, family: str | None = None) -> QFont:
    """Build the monospace font (code editor, response body)."""
    font = QFont(mono_family(family))
    font.setPixelSize(max(_MIN_PIXEL_SIZE, pixel_size))
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setFixedPitch(True)
    return font
