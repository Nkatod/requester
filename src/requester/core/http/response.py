"""Helpers that turn an httpx2 response into the pieces of ``ResponseData``."""

import re
from collections.abc import Iterable

__all__ = [
    "decode_header_bytes",
    "decode_headers",
    "encodings_of",
    "estimate_headers_size",
    "is_compressed",
    "split_content_type",
]

_CHARSET_RE = re.compile(r"""charset\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s;]+))""", re.IGNORECASE)
_COMPRESSION = frozenset({"gzip", "x-gzip", "deflate", "br", "zstd"})


def decode_header_bytes(raw: bytes) -> str:
    """Decode a header name/value: UTF-8 when valid, otherwise Latin-1 (never fails)."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def decode_headers(raw: Iterable[tuple[bytes, bytes]]) -> list[tuple[str, str]]:
    """Header pairs as text, keeping order, letter case and duplicates."""
    return [(decode_header_bytes(k), decode_header_bytes(v)) for k, v in raw]


def split_content_type(value: str | None) -> tuple[str | None, str | None]:
    """``"Text/HTML; charset=UTF-8"`` -> ``("text/html", "UTF-8")`` (``None`` for missing parts)."""
    if not value or not value.strip():
        return None, None
    media, _, params = value.partition(";")
    media_type = media.strip().lower() or None
    match = _CHARSET_RE.search(params)
    charset = next((g for g in match.groups() if g), None) if match else None
    return media_type, (charset.strip() or None) if charset else None


def encodings_of(headers: Iterable[tuple[str, str]]) -> list[str]:
    """Content codings (lower case, ``identity`` removed) in the order they were applied."""
    out: list[str] = []
    for name, value in headers:
        if name.lower() == "content-encoding":
            out.extend(p for p in (x.strip().lower() for x in value.split(",")) if p)
    return [e for e in out if e != "identity"]


def is_compressed(encodings: Iterable[str]) -> bool:
    """Whether any of the codings shrinks the body (and so ``body_size_compressed`` is real)."""
    return any(e in _COMPRESSION for e in encodings)


def estimate_headers_size(
    http_version: str, status: int, reason: str, headers: Iterable[tuple[str, str]]
) -> int:
    """Size in bytes of the status line and header block as HTTP/1.1 would write them."""
    size = len(f"{http_version} {status} {reason}\r\n".encode())
    for name, value in headers:
        size += len(name.encode()) + 2 + len(value.encode()) + 2
    return size + 2
