"""User and automatic headers (docs/UI_SPEC.md section 5.4, Headers; ARCHITECTURE.md section 4).

User headers go out exactly as written (order, letter case, duplicates). Automatic headers fill
in what the user did not set: a user header with the same name (case-insensitive) replaces the
automatic one, and the user may switch an automatic header off (``Request.disabled_auto_headers``).
"""

from collections.abc import Sequence

from requester import __version__

from ..errors import ValidationError
from ..models import AutoHeader, Header
from ..models.app_settings import AppSettings
from ..urlkit import parse, to_ascii_host
from .resolving import TextResolver
from .url_builder import default_port

__all__ = [
    "AUTO_HEADER_NAMES",
    "BODY_METHODS_WITH_LENGTH",
    "build_auto_headers",
    "header_names",
    "host_header_value",
    "resolve_user_headers",
]

AUTO_HEADER_NAMES: tuple[str, ...] = (
    "Cache-Control",
    "User-Agent",
    "Accept",
    "Accept-Encoding",
    "Connection",
    "Host",
    "Content-Type",
    "Content-Length",
    "Cookie",
)
"""The automatic headers in the order they are shown and sent (UI_SPEC.md section 5.4)."""

BODY_METHODS_WITH_LENGTH = frozenset({"POST", "PUT", "PATCH", "QUERY"})
"""Methods that carry ``Content-Length: 0`` even without a body (the transport does the same)."""

_FORBIDDEN_CHARS = ("\r", "\n", "\x00")


def resolve_user_headers(headers: Sequence[Header], resolve: TextResolver) -> list[tuple[str, str]]:
    """Enabled headers with variables resolved, in their original order.

    Rows whose resolved name is empty are skipped. A name or value with a line break or NUL
    after resolution raises :class:`ValidationError` (it would split the header or the request);
    the message names the row by its *unresolved* name, never by a value.
    """
    result: list[tuple[str, str]] = []
    for header in headers:
        if not header.enabled:
            continue
        name = resolve(header.key).strip()
        if not name:
            continue
        value = resolve(header.value)
        if any(ch in name or ch in value for ch in _FORBIDDEN_CHARS):
            label = header.key.strip() or "(unnamed)"
            raise ValidationError(
                "header with a control character",
                user_message=(
                    f"The header '{label}' contains a line break or a control character "
                    "after its variables were resolved."
                ),
            )
        result.append((name, value))
    return result


def header_names(headers: Sequence[tuple[str, str]]) -> frozenset[str]:
    """Lower-cased names of ``headers``."""
    return frozenset(name.lower() for name, _ in headers)


def host_header_value(url: str) -> str | None:
    """The ``Host`` header value for ``url``: ``host`` or ``host:port`` (default port omitted).

    ``None`` when the URL has no host. The host is converted to punycode; user info is dropped.
    """
    parts = parse(url)
    host = to_ascii_host(parts.host)
    if "{{" not in host:
        host = host.lower()
    if not host:
        return None
    if parts.port and parts.port != default_port(parts.protocol):
        return f"{host}:{parts.port}"
    return host


def build_auto_headers(
    *,
    settings: AppSettings,
    disabled: Sequence[str],
    user_names: frozenset[str],
    url: str,
    content_type: str | None,
    content_length: int | None,
    cookie: str | None,
) -> list[AutoHeader]:
    """The automatic headers that apply to this request, in :data:`AUTO_HEADER_NAMES` order.

    ``user_names`` are the lower-cased names of the headers already present (user and auth):
    an automatic header with such a name is left out. ``enabled`` is ``False`` for the ones the
    user switched off (they stay in the list so that the UI can show the unchecked box, but are
    not sent). A header without a value to give (no body, no cookies, no host) is omitted.
    """
    off = {name.strip().lower() for name in disabled}
    candidates: dict[str, str | None] = {
        "Cache-Control": "no-cache" if settings.general.send_no_cache_header else None,
        "User-Agent": f"Requester/{__version__}",
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Connection": "keep-alive",
        "Host": host_header_value(url),
        "Content-Type": content_type,
        "Content-Length": None if content_length is None else str(content_length),
        "Cookie": cookie or None,
    }
    result: list[AutoHeader] = []
    for name in AUTO_HEADER_NAMES:
        value = candidates[name]
        if value is None or name.lower() in user_names:
            continue
        result.append(AutoHeader(name=name, value=value, enabled=name.lower() not in off))
    return result
