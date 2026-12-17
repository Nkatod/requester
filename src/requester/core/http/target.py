"""Building the request URL for httpx2, optionally "as written" (``encode_url = false``).

httpx2 normalises request targets (``/a/../b`` becomes ``/b``, spaces and non-ASCII are
escaped); that is what Postman does with "Encode URL automatically" on. With the option off the
target must reach the server exactly as typed, so :class:`RawURL` overrides ``raw_path``. The
only exception: bytes outside ``0x21..0x7E`` (space, controls, non-ASCII) cannot appear in an
HTTP request line at all, so they are percent-encoded (UTF-8). A fragment is never sent.
"""

import re

import httpx2

from ..errors import TransportError, TransportErrorKind

__all__ = ["RawURL", "build_url", "format_sent_url"]

_URL_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*)://([^/?#]*)(.*)$", re.DOTALL)
_DEFAULT_PORTS = {"http": 80, "https": 443}


class RawURL(httpx2.URL):
    """An ``httpx2.URL`` whose request target (path and query) is fixed bytes."""

    _raw_target: bytes = b"/"

    @classmethod
    def create(cls, base: str, raw_target: bytes) -> RawURL:
        """``base`` supplies scheme, host and port; ``raw_target`` is sent as the target."""
        url = cls(base)
        url._raw_target = raw_target
        return url

    @property
    def raw_path(self) -> bytes:
        """The target of the request line, unchanged."""
        return self._raw_target


def _escape_target(text: str) -> bytes:
    out = bytearray()
    for byte in text.encode("utf-8", errors="replace"):
        if 0x21 <= byte <= 0x7E:
            out.append(byte)
        else:
            out.extend(f"%{byte:02X}".encode("ascii"))
    return bytes(out)


def build_url(url: str, *, encode_url: bool) -> httpx2.URL:
    """Return the ``httpx2.URL`` for ``url``; invalid URLs raise ``TransportError(OTHER)``."""
    result = _build_url(url.strip(), encode_url)
    if result.port is not None and not 1 <= result.port <= 65535:
        raise TransportError(
            TransportErrorKind.OTHER,
            "invalid port",
            user_message=f"The port {result.port} is not valid (it must be 1-65535).",
        )
    if not result.host:
        raise TransportError(
            TransportErrorKind.OTHER,
            "URL without host",
            user_message="The URL has no host name.",
        )
    return result


def _build_url(url: str, encode_url: bool) -> httpx2.URL:
    try:
        if encode_url:
            return httpx2.URL(url)
        match = _URL_RE.match(url.partition("#")[0])
        if match is None:  # no scheme: let httpx2 produce its usual complaint
            return httpx2.URL(url)
        scheme, authority, rest = match.groups()
        hostport = authority.rpartition("@")[2]
        target = _escape_target(rest if rest.startswith("/") else "/" + rest)
        return RawURL.create(f"{scheme}://{hostport}/", target)
    except httpx2.InvalidURL as exc:  # its message may quote the URL: not chained
        raise TransportError(
            TransportErrorKind.OTHER,
            "invalid URL",
            user_message="The URL is not valid.",
            details=f"{type(exc).__name__}",
        ) from None


def format_sent_url(scheme: str, host: str, port: int | None, target: str) -> str:
    """``scheme://host[:port]target`` with the default port omitted (for ``SentRequest.url``)."""
    shown_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    suffix = "" if port is None or port == _DEFAULT_PORTS.get(scheme) else f":{port}"
    return f"{scheme}://{shown_host}{suffix}{target}"
