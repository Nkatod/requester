"""ThemeManager: applies dark/light/system themes to the application at runtime."""

import logging

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from requester.ui.theme import assets, fonts
from requester.ui.theme.qss import generate_qss
from requester.ui.theme.tokens import (
    MONO_FONT_SIZE,
    UI_FONT_SIZE,
    ColorTokens,
    ThemeMode,
    ThemeName,
    tokens_for,
)

logger = logging.getLogger(__name__)

_current: ThemeName = "dark"


def current_theme() -> ThemeName:
    """Return the name of the theme applied last (``dark`` until a manager applies one)."""
    return _current


def current_tokens() -> ColorTokens:
    """Return the colour tokens of the theme applied last (dark until a manager applies one)."""
    return tokens_for(_current)


def system_theme() -> ThemeName:
    """Resolve the OS colour scheme; ``dark`` when it is unknown."""
    hints = QGuiApplication.styleHints()
    if hints is not None and hints.colorScheme() == Qt.ColorScheme.Light:
        return "light"
    return "dark"


def build_palette(tokens: ColorTokens) -> QPalette:
    """Build a QPalette from tokens, for widgets that paint themselves or ignore QSS."""
    p = QPalette()
    role = QPalette.ColorRole
    group = QPalette.ColorGroup
    pairs = {
        role.Window: tokens.bg_base,
        role.WindowText: tokens.text_primary,
        role.Base: tokens.bg_input,
        role.AlternateBase: tokens.bg_surface,
        role.Text: tokens.text_primary,
        role.Button: tokens.bg_hover,
        role.ButtonText: tokens.text_primary,
        role.BrightText: tokens.danger,
        role.ToolTipBase: tokens.bg_elevated,
        role.ToolTipText: tokens.text_primary,
        role.PlaceholderText: tokens.text_secondary,
        role.Highlight: tokens.selection,
        role.HighlightedText: tokens.text_primary,
        role.Link: tokens.info,
        role.LinkVisited: tokens.var_dynamic,
        role.Light: tokens.bg_selected,
        role.Midlight: tokens.bg_hover,
        role.Mid: tokens.border_default,
        role.Dark: tokens.border_strong,
        role.Shadow: tokens.bg_base,
    }
    for r, color in pairs.items():
        p.setColor(r, QColor(color))
    for r in (role.WindowText, role.Text, role.ButtonText, role.HighlightedText):
        p.setColor(group.Disabled, r, QColor(tokens.text_disabled))
    return p


class ThemeManager(QObject):
    """Owns the active theme: generates and installs QSS and palette, emits ``theme_changed``.

    ``mode`` is the user's choice (``dark``/``light``/``system``); ``theme`` is the resolved
    theme actually in use. In ``system`` mode the manager follows OS colour-scheme changes.
    """

    theme_changed = Signal(str)  # resolved theme name: "dark" | "light"

    def __init__(self, app: QApplication | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        instance = app or QApplication.instance()
        if not isinstance(instance, QApplication):
            raise RuntimeError("ThemeManager needs a QApplication")
        self._app: QApplication = instance
        self._mode: ThemeMode = "dark"
        self._theme: ThemeName = "dark"
        self._ui_px = UI_FONT_SIZE
        self._mono_px = MONO_FONT_SIZE
        self._mono_family: str | None = None
        self._applied: tuple[object, ...] | None = None
        self._style_set = False
        hints = QGuiApplication.styleHints()
        if hints is not None:
            hints.colorSchemeChanged.connect(self._on_color_scheme_changed)

    # --- State ---

    @property
    def mode(self) -> ThemeMode:
        """The selected mode (``dark``/``light``/``system``)."""
        return self._mode

    @property
    def theme(self) -> ThemeName:
        """The resolved theme in use (``dark`` or ``light``)."""
        return self._theme

    @property
    def tokens(self) -> ColorTokens:
        """Colour tokens of the resolved theme."""
        return tokens_for(self._theme)

    def color(self, token: str) -> QColor:
        """Return a token colour (``"text.primary"``) as QColor."""
        return QColor(self.tokens.get(token))

    def palette(self) -> QPalette:
        """Palette for the resolved theme, for widgets with custom painting."""
        return build_palette(self.tokens)

    # --- Actions ---

    def apply(self, mode: ThemeMode) -> None:
        """Select ``mode`` and (re)apply stylesheet and palette to the application."""
        self._mode = mode
        self._reapply()

    def set_fonts(
        self,
        ui_size: int = UI_FONT_SIZE,
        mono_size: int = MONO_FONT_SIZE,
        mono_family: str | None = None,
    ) -> None:
        """Set font sizes (px) and the preferred monospace family, then reapply the theme."""
        self._ui_px = ui_size
        self._mono_px = mono_size
        self._mono_family = mono_family
        self._reapply()

    def ui_font(self) -> QFont:
        """The UI font at the current size."""
        return fonts.make_ui_font(self._ui_px)

    def mono_font(self) -> QFont:
        """The monospace font at the current size."""
        return fonts.make_mono_font(self._mono_px, self._mono_family)

    # --- Internals ---

    @Slot(Qt.ColorScheme)
    def _on_color_scheme_changed(self, _scheme: Qt.ColorScheme) -> None:
        if self._mode == "system":
            self._reapply()

    def _reapply(self) -> None:
        global _current
        theme: ThemeName = system_theme() if self._mode == "system" else self._mode
        state = (theme, self._ui_px, self._mono_px, self._mono_family)
        if state == self._applied:
            return
        tokens = tokens_for(theme)
        if not self._style_set:
            self._app.setStyle("Fusion")  # QSS renders consistently on top of Fusion
            self._style_set = True
        ui_family = fonts.ui_family()
        mono_family = fonts.mono_family(self._mono_family)
        self._app.setFont(fonts.make_ui_font(self._ui_px))
        self._app.setPalette(build_palette(tokens))
        self._app.setStyleSheet(
            generate_qss(
                tokens,
                ui_family=ui_family,
                ui_px=self._ui_px,
                mono_family=mono_family,
                mono_px=self._mono_px,
                glyphs=assets.glyph_urls(theme, tokens),
            )
        )
        self._theme = theme
        _current = theme
        self._applied = state
        logger.debug("theme applied: %s (mode=%s)", theme, self._mode)
        self.theme_changed.emit(theme)
