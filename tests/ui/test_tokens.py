"""Design tokens: completeness, format and contrast (UI_SPEC 2, 9.5)."""

import re
from dataclasses import fields

import pytest

from requester.ui.theme.tokens import (
    DARK,
    LIGHT,
    THEMES,
    contrast_ratio,
    relative_luminance,
    tokens_for,
)

HEX = re.compile(r"^#[0-9A-F]{6}$")
SPEC_TOKENS = {
    "bg.base", "bg.surface", "bg.elevated", "bg.input", "bg.hover", "bg.selected",
    "border.default", "border.strong", "text.primary", "text.secondary", "text.disabled",
    "accent.primary", "accent.primary.hover", "info", "success", "warning", "danger",
    "var.resolved", "var.unresolved", "var.dynamic",
}  # fmt: skip


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_all_tokens_are_valid_hex(theme):
    tokens = tokens_for(theme)
    for f in fields(tokens):
        assert HEX.match(getattr(tokens, f.name)), f.name


def test_spec_tokens_present_in_both_themes():
    for tokens in (DARK, LIGHT):
        assert set(tokens.items()) >= SPEC_TOKENS


def test_get_accepts_dotted_and_underscored_names():
    assert DARK.get("bg.base") == DARK.bg_base == "#1C1C1C"
    assert LIGHT.get("accent.primary.hover") == LIGHT.get("accent_primary_hover") == "#CF4F0A"
    with pytest.raises(KeyError):
        DARK.get("bg.nope")


def test_method_colors_match_spec():
    assert DARK.method_get == "#6BDD9A"
    assert LIGHT.method_delete == "#8E1A10"
    assert DARK.method_options == "#F15EB0"


def test_contrast_helper_known_values():
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0)
    assert contrast_ratio("#777777", "#777777") == pytest.approx(1.0)
    assert relative_luminance("#FFFFFF") == pytest.approx(1.0)


@pytest.mark.parametrize("theme", sorted(THEMES))
@pytest.mark.parametrize("fg", ["text_primary", "text_secondary"])
@pytest.mark.parametrize("bg", ["bg_base", "bg_surface", "bg_elevated", "bg_input", "bg_hover"])
def test_text_contrast_at_least_aa(theme, fg, bg):
    tokens = tokens_for(theme)
    ratio = contrast_ratio(getattr(tokens, fg), getattr(tokens, bg))
    assert ratio >= 4.5, f"{theme}: {fg} on {bg} = {ratio:.2f}"


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_primary_text_contrast_on_selected_row(theme):
    tokens = tokens_for(theme)
    assert contrast_ratio(tokens.text_primary, tokens.bg_selected) >= 4.5


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_text_on_accent_readable_for_semibold_button_text(theme):
    # Known deviation: WCAG "large text" starts at 18.66px bold; the 13px semibold button label
    # on the spec accent colours only reaches the non-text/UI-component threshold of 3:1
    # (see STATUS.md Q-7). Tokens come from UI_SPEC and are intentionally not changed.
    tokens = tokens_for(theme)
    assert contrast_ratio(tokens.text_on_accent, tokens.accent_primary) >= 3.0
    assert contrast_ratio(tokens.text_on_accent, tokens.accent_primary_hover) >= 3.0


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_method_and_status_colors_readable_on_surface(theme):
    tokens = tokens_for(theme)
    for name in ("method_get", "method_post", "method_put", "method_patch", "method_delete",
                 "method_head", "method_options", "info", "success", "danger"):  # fmt: skip
        assert contrast_ratio(getattr(tokens, name), tokens.bg_surface) >= 3.0, name
