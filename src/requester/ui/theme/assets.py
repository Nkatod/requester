"""Theme-coloured SVG glyphs (checkmark, chevrons, ...) referenced from QSS via ``url()``.

QSS cannot tint images, so small SVG files are written once per theme into a temporary
directory that lives for the lifetime of the process.
"""

import tempfile
from pathlib import Path

from requester.ui.theme.tokens import ColorTokens, ThemeName

_DIR: tempfile.TemporaryDirectory[str] | None = None
_WRITTEN: dict[ThemeName, dict[str, str]] = {}

_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
    "{body}</svg>"
)


def _stroke(path: str, color: str, width: float = 1.8) -> str:
    return (
        f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
    )


def _glyphs(t: ColorTokens) -> dict[str, str]:
    return {
        "check": _stroke("M3.5 8.5l3 3 6-7", t.text_on_accent, 2.0),
        "radio-dot": f'<circle cx="8" cy="8" r="3" fill="{t.text_on_accent}"/>',
        "chevron-down": _stroke("M4 6l4 4 4-4", t.text_secondary),
        "chevron-up": _stroke("M4 10l4-4 4 4", t.text_secondary),
        "chevron-right": _stroke("M6 4l4 4-4 4", t.text_secondary),
        "chevron-left": _stroke("M10 4l-4 4 4 4", t.text_secondary),
    }


def glyph_urls(theme: ThemeName, tokens: ColorTokens) -> dict[str, str]:
    """Return ``{glyph name: file path with forward slashes}`` for ``theme``, writing files once."""
    global _DIR
    if theme in _WRITTEN:
        return _WRITTEN[theme]
    if _DIR is None:
        _DIR = tempfile.TemporaryDirectory(prefix="requester-theme-")
    folder = Path(_DIR.name) / theme
    folder.mkdir(parents=True, exist_ok=True)
    urls: dict[str, str] = {}
    for name, body in _glyphs(tokens).items():
        file = folder / f"{name}.svg"
        file.write_text(_SVG.format(body=body), encoding="utf-8")
        urls[name] = file.as_posix()
    _WRITTEN[theme] = urls
    return urls
