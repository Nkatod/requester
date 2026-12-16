"""QSS generation from tokens."""

import re

import pytest

from requester.ui.theme import assets
from requester.ui.theme.qss import generate_qss
from requester.ui.theme.tokens import DARK, LIGHT, THEMES

SELECTORS = [
    "QMainWindow", "QTabBar", "QTreeView", "QTableView", "QHeaderView", "QLineEdit",
    "QPlainTextEdit", "QComboBox", "QPushButton", "QToolButton", "QSplitter::handle",
    "QScrollBar", "QMenu", "QToolTip", "QCheckBox", "QRadioButton", "QProgressBar",
]  # fmt: skip
VARIANTS = ["primary", "secondary", "ghost", "danger"]


def _qss(theme="dark"):
    tokens = THEMES[theme]
    return generate_qss(
        tokens,
        ui_family="Segoe UI",
        ui_px=13,
        mono_family="Consolas",
        mono_px=12,
        glyphs=assets.glyph_urls(theme, tokens),
    )


@pytest.mark.parametrize("selector", SELECTORS)
def test_covers_standard_widgets(selector):
    assert selector in _qss()


@pytest.mark.parametrize("variant", VARIANTS)
def test_button_variants(variant):
    assert f'QPushButton[variant="{variant}"]' in _qss()


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_no_unresolved_placeholders_and_balanced_braces(theme):
    qss = _qss(theme)
    assert "$" not in qss
    assert qss.count("{") == qss.count("}")


def test_colors_come_from_the_theme():
    dark, light = _qss("dark"), _qss("light")
    assert DARK.bg_base in dark and LIGHT.bg_base not in dark.replace(DARK.bg_base, "")
    assert LIGHT.accent_primary in light
    assert DARK.accent_primary in dark and DARK.accent_primary not in light


def test_every_hex_in_qss_is_a_token():
    allowed = {v.upper() for t in (DARK, LIGHT) for v in t.items().values()}
    for theme in ("dark", "light"):
        for color in re.findall(r"#[0-9A-Fa-f]{6}\b", _qss(theme)):
            assert color.upper() in allowed


def test_font_sizes_applied():
    qss = generate_qss(
        DARK,
        ui_family="X",
        ui_px=15,
        mono_family="M",
        mono_px=14,
        glyphs=assets.glyph_urls("dark", DARK),
    )
    assert "font-size: 15px" in qss and "font-size: 14px" in qss
    assert 'font-family: "M"' in qss


def test_glyph_files_exist_and_use_theme_colors():
    urls = assets.glyph_urls("light", LIGHT)
    from pathlib import Path

    assert {"check", "radio-dot", "chevron-down", "chevron-up", "chevron-right"} <= set(urls)
    check = Path(urls["check"]).read_text(encoding="utf-8")
    assert LIGHT.text_on_accent in check
    assert LIGHT.text_secondary in Path(urls["chevron-down"]).read_text(encoding="utf-8")
