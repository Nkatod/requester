"""Icons, method/status helpers and the application icon."""

import pytest

from requester.ui import icons
from requester.ui.theme.tokens import DARK, LIGHT


def test_icon_returns_non_null_and_is_cached(qapp):
    icons.clear_icon_cache()
    first = icons.icon("chevron-down")
    assert not first.isNull()
    assert icons.icon("chevron-down") is first
    assert icons.icon("chevron-down", "text.secondary") is not first
    assert icons.icon("chevron-down", size=24) is not first


def test_icon_accepts_full_qtawesome_id(qapp):
    assert not icons.icon("fa5s.cog", "accent.primary").isNull()


def test_icon_pixmap_uses_token_colour(qapp):
    pixmap = icons.icon("square", "danger", size=16).pixmap(16, 16)
    image = pixmap.toImage()
    assert image.width() >= 16
    centre = image.pixelColor(image.width() // 2, image.height() // 2)
    assert centre.name().upper() == DARK.danger


def test_icon_follows_theme_after_change(theme_manager):
    theme_manager.apply("dark")
    dark = icons.icon("square", "danger")
    theme_manager.apply("light")
    light = icons.icon("square", "danger")
    assert dark is not light
    image = light.pixmap(16, 16).toImage()
    assert image.pixelColor(image.width() // 2, image.height() // 2).name().upper() == LIGHT.danger


@pytest.mark.parametrize(
    ("method", "label"),
    [
        ("GET", "GET"), ("post", "POST"), ("PUT", "PUT"), ("PATCH", "PATCH"), ("DELETE", "DEL"),
        ("HEAD", "HEAD"), ("OPTIONS", "OPT"), ("PROPFIND", "PROP"), ("LI", "LI"), ("", ""),
    ],
)  # fmt: skip
def test_method_label(method, label):
    assert icons.method_label(method) == label


def test_method_color_per_theme(theme_manager):
    theme_manager.apply("dark")
    assert icons.method_color("GET").name().upper() == DARK.method_get
    assert icons.method_color("delete").name().upper() == DARK.method_delete
    assert icons.method_color("CUSTOM").name().upper() == DARK.text_secondary
    theme_manager.apply("light")
    assert icons.method_color("POST").name().upper() == LIGHT.method_post
    assert icons.method_color("CUSTOM").name().upper() == LIGHT.text_secondary


@pytest.mark.parametrize(
    ("code", "token"),
    [
        (101, "info"), (200, "success"), (204, "success"), (301, "info"), (304, "info"),
        (400, "danger"), (404, "danger"), (500, "danger"), (599, "danger"),
        (0, "text_secondary"), (700, "text_secondary"),
    ],
)  # fmt: skip
def test_status_color(theme_manager, code, token):
    theme_manager.apply("dark")
    assert icons.status_color(code).name().upper() == DARK.get(token)


def test_app_icon_loads(qapp):
    icon = icons.app_icon()
    assert not icon.isNull()
    assert not icon.pixmap(32, 32).isNull()


def test_ico_file_is_valid():
    from pathlib import Path

    data = (Path(icons.__file__).parent.parent / "resources" / "requester.ico").read_bytes()
    assert data[:4] == b"\x00\x00\x01\x00"
    assert int.from_bytes(data[4:6], "little") >= 4
