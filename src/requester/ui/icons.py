"""Icons (qtawesome, Material Design Icons) and method/status colours and labels."""

from pathlib import Path

import qtawesome as qta  # type: ignore[import-untyped]
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QGuiApplication, QIcon

from requester.ui.theme import current_tokens
from requester.ui.theme.tokens import ColorTokens

DEFAULT_ICON_COLOR = "text.primary"
DEFAULT_ICON_SIZE = 16
_ICON_PREFIX = "mdi6."

_cache: dict[tuple[str, str, str, int], QIcon] = {}

_METHOD_LABELS = {"DELETE": "DEL", "OPTIONS": "OPT"}
_METHOD_TOKENS = {
    "GET": "method.get",
    "POST": "method.post",
    "PUT": "method.put",
    "PATCH": "method.patch",
    "DELETE": "method.delete",
    "HEAD": "method.head",
    "OPTIONS": "method.options",
}
_APP_ICON = Path(__file__).resolve().parent.parent / "resources" / "requester.svg"


def _render(qta_name: str, color: str, disabled: str, size: int) -> QIcon:
    """Pre-render the icon at ``size`` logical px for the highest screen DPR, keeping states."""
    source = qta.icon(qta_name, color=color, color_disabled=disabled)
    screens = QGuiApplication.screens()
    dpr = max((s.devicePixelRatio() for s in screens), default=1.0)
    result = QIcon()
    box = QSize(size, size)
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Disabled):
        pixmap = source.pixmap(box, dpr, mode, QIcon.State.Off)
        result.addPixmap(pixmap, mode, QIcon.State.Off)
    return result


def icon(name: str, color_token: str | None = None, size: int = DEFAULT_ICON_SIZE) -> QIcon:
    """Return a themed icon.

    ``name`` is a Material Design Icons name (``"chevron-down"``) or a full qtawesome id
    (``"fa5s.cog"``). ``color_token`` is a colour token of the current theme (``"text.secondary"``,
    default ``text.primary``); ``size`` is the logical size in px. Icons are cached per
    (name, colour, size), so after a theme change a fresh call yields the new colours.
    """
    tokens = current_tokens()
    color = tokens.get(color_token or DEFAULT_ICON_COLOR)
    disabled = tokens.text_disabled
    qta_name = name if "." in name else _ICON_PREFIX + name
    key = (qta_name, color, disabled, size)
    cached = _cache.get(key)
    if cached is None:
        cached = _cache[key] = _render(qta_name, color, disabled, size)
    return cached


def clear_icon_cache() -> None:
    """Drop all cached icons."""
    _cache.clear()


def app_icon() -> QIcon:
    """The application icon (``resources/requester.svg``)."""
    return QIcon(str(_APP_ICON))


def method_label(method: str) -> str:
    """Tree label of a method: ``DELETE`` -> ``DEL``, unknown methods -> first 4 letters."""
    upper = method.strip().upper()
    if upper in _METHOD_TOKENS:
        return _METHOD_LABELS.get(upper, upper)
    return upper[:4]


def _method_hex(method: str, tokens: ColorTokens) -> str:
    return tokens.get(_METHOD_TOKENS.get(method.strip().upper(), "text.secondary"))


def method_color(method: str) -> QColor:
    """Colour of an HTTP method in the current theme; custom methods use ``text.secondary``."""
    return QColor(_method_hex(method, current_tokens()))


def _status_token(code: int) -> str:
    match code // 100:
        case 1 | 3:
            return "info"
        case 2:
            return "success"
        case 4 | 5:
            return "danger"
        case _:
            return "text.secondary"


def status_color(code: int) -> QColor:
    """Colour of an HTTP status code: 1xx/3xx info, 2xx success, 4xx/5xx danger."""
    return QColor(current_tokens().get(_status_token(code)))
