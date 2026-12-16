"""Design tokens (UI_SPEC.md section 2): the only place where colours are defined.

Everything else (QSS, palette, icons, painted widgets) derives from these values.
Token names in the spec use dots (``bg.base``); fields use underscores (``bg_base``) and
:meth:`ColorTokens.get` accepts either form.
"""

from dataclasses import dataclass, fields
from typing import Literal

type ThemeName = Literal["dark", "light"]
type ThemeMode = Literal["dark", "light", "system"]


@dataclass(slots=True, frozen=True)
class ColorTokens:
    """Colour tokens of one theme (``#RRGGBB`` strings)."""

    bg_base: str
    bg_surface: str
    bg_elevated: str
    bg_input: str
    bg_hover: str
    bg_selected: str
    border_default: str
    border_strong: str
    text_primary: str
    text_secondary: str
    text_disabled: str
    accent_primary: str
    accent_primary_hover: str
    info: str
    success: str
    warning: str
    danger: str
    var_resolved: str
    var_unresolved: str
    var_dynamic: str
    # Additions not listed in UI_SPEC 2.1 (needed to style text on accent fills and selections).
    text_on_accent: str
    selection: str
    # HTTP methods (UI_SPEC 2.2); custom methods use ``text_secondary``.
    method_get: str
    method_post: str
    method_put: str
    method_patch: str
    method_delete: str
    method_head: str
    method_options: str

    def get(self, name: str) -> str:
        """Return a colour by token name, e.g. ``"bg.base"`` or ``"bg_base"``."""
        key = name.replace(".", "_")
        if key not in _FIELD_NAMES:
            raise KeyError(f"unknown colour token: {name!r}")
        value: str = getattr(self, key)
        return value

    def items(self) -> dict[str, str]:
        """Return all tokens as ``{"bg.base": "#...", ...}`` (dotted spec names)."""
        return {f.name.replace("_", "."): getattr(self, f.name) for f in fields(self)}


_FIELD_NAMES = frozenset(f.name for f in fields(ColorTokens))

DARK = ColorTokens(
    bg_base="#1C1C1C",
    bg_surface="#212121",
    bg_elevated="#2B2B2B",
    bg_input="#262626",
    bg_hover="#2F2F2F",
    bg_selected="#363636",
    border_default="#353535",
    border_strong="#474747",
    text_primary="#EDEDED",
    text_secondary="#A6A6A6",
    text_disabled="#6B6B6B",
    accent_primary="#F26B3A",
    accent_primary_hover="#E05A2A",
    info="#4A9EFF",
    success="#2FB36C",
    warning="#E8A33D",
    danger="#F05454",
    var_resolved="#F5A35C",
    var_unresolved="#F05454",
    var_dynamic="#B79CF2",
    text_on_accent="#1C1C1C",
    selection="#2F4B6E",
    method_get="#6BDD9A",
    method_post="#FFE47E",
    method_put="#74AEF6",
    method_patch="#C0A8E1",
    method_delete="#F79A8E",
    method_head="#6BDD9A",
    method_options="#F15EB0",
)

LIGHT = ColorTokens(
    bg_base="#FFFFFF",
    bg_surface="#F9F9F9",
    bg_elevated="#FFFFFF",
    bg_input="#FFFFFF",
    bg_hover="#EDEDED",
    bg_selected="#E6E6E6",
    border_default="#E0E0E0",
    border_strong="#CCCCCC",
    text_primary="#212121",
    text_secondary="#6B6B6B",
    text_disabled="#A6A6A6",
    accent_primary="#E8590C",
    accent_primary_hover="#CF4F0A",
    info="#0B6BCB",
    success="#0B8A43",
    warning="#B26B00",
    danger="#C62828",
    var_resolved="#C2570C",
    var_unresolved="#C62828",
    var_dynamic="#6E40C9",
    text_on_accent="#FFFFFF",
    selection="#CCE0FF",
    method_get="#007F31",
    method_post="#AD7A03",
    method_put="#0053B8",
    method_patch="#623497",
    method_delete="#8E1A10",
    method_head="#007F31",
    method_options="#A61468",
)

THEMES: dict[ThemeName, ColorTokens] = {"dark": DARK, "light": LIGHT}


def tokens_for(theme: ThemeName) -> ColorTokens:
    """Return the colour tokens of ``theme``."""
    return THEMES[theme]


# --- Typography (UI_SPEC 2.3) ---

UI_FONT_CHAIN: tuple[str, ...] = ("Segoe UI", "Inter", "Noto Sans", "Helvetica Neue", "Arial")
MONO_FONT_CHAIN: tuple[str, ...] = ("Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Menlo")
UI_FONT_SIZE = 13  # px
UI_FONT_SIZE_SMALL = 12
UI_FONT_SIZE_HEADING = 14
MONO_FONT_SIZE = 12


@dataclass(slots=True, frozen=True)
class Spacing:
    """Spacing scale in px."""

    xs: int = 4
    sm: int = 8
    md: int = 12
    lg: int = 16


@dataclass(slots=True, frozen=True)
class Radius:
    """Corner radii in px."""

    control: int = 4  # fields, buttons
    popup: int = 6  # popovers, dialogs


@dataclass(slots=True, frozen=True)
class Heights:
    """Fixed element heights in px."""

    header: int = 44
    tab_row: int = 40
    url_row: int = 40
    table_row: int = 32
    tree_row: int = 28
    status_bar: int = 28
    control: int = 28  # buttons, combo boxes, single-line fields (not in the spec)


@dataclass(slots=True, frozen=True)
class Widths:
    """Fixed element widths in px."""

    icon_rail: int = 56
    sidebar: int = 300
    sidebar_min: int = 200
    right_panel: int = 360
    scrollbar: int = 10  # thin scrollbars (not in the spec)


SPACING = Spacing()
RADIUS = Radius()
HEIGHTS = Heights()
WIDTHS = Widths()


# --- Contrast helpers ---


def _channel(value: int) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(color: str) -> float:
    """WCAG relative luminance of a ``#RRGGBB`` colour."""
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG contrast ratio (1..21) between two ``#RRGGBB`` colours."""
    a, b = relative_luminance(foreground), relative_luminance(background)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)
