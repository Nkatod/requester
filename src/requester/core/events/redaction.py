"""Masking of secrets for anything that may end up in logs or ``repr`` output.

The rules come from docs/ARCHITECTURE.md section 9: the values of ``Authorization``,
``Proxy-Authorization``, ``Cookie`` and ``Set-Cookie`` headers and of the query parameters
``token``, ``access_token``, ``client_secret`` and ``password`` are replaced with :data:`MASK`.

Events keep the real data (the in-app console is in memory and shows it to its owner), but their
``repr`` and everything written through ``logging`` must go through these helpers.
"""

import re
from collections.abc import Iterable
from urllib.parse import unquote_plus

__all__ = [
    "MASK",
    "SENSITIVE_HEADERS",
    "SENSITIVE_PARAMS",
    "is_sensitive_header",
    "is_sensitive_param",
    "redact_headers",
    "redact_url",
]

MASK = "***"

SENSITIVE_HEADERS: frozenset[str] = frozenset(
    {"authorization", "proxy-authorization", "cookie", "set-cookie"}
)
SENSITIVE_PARAMS: frozenset[str] = frozenset({"token", "access_token", "client_secret", "password"})

# ``scheme://user:password@host`` - the password part of the userinfo.
_USERINFO_PASSWORD = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*://[^/:@?#\s]*):[^@/?#\s]*@")


def is_sensitive_header(name: str) -> bool:
    """Return whether the values of header ``name`` must be masked (case-insensitive)."""
    return name.strip().lower() in SENSITIVE_HEADERS


def is_sensitive_param(name: str) -> bool:
    """Return whether the value of query parameter ``name`` must be masked (case-insensitive)."""
    return unquote_plus(name).strip().lower() in SENSITIVE_PARAMS


def redact_headers(headers: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """Return a copy of ``headers`` with the values of sensitive headers masked."""
    return [(name, MASK if is_sensitive_header(name) else value) for name, value in headers]


def redact_url(url: str) -> str:
    """Return ``url`` with the userinfo password and sensitive query values masked.

    The URL is edited as text (not parsed and rebuilt), so templates such as
    ``{{base}}/x?token={{t}}`` and malformed URLs are handled the same way.
    """
    fragment = ""
    if "#" in url:
        url, _, rest = url.partition("#")
        fragment = "#" + rest
    url = _USERINFO_PASSWORD.sub(rf"\1:{MASK}@", url)
    if "?" not in url:
        return url + fragment
    base, _, query = url.partition("?")
    parts = []
    for part in query.split("&"):
        key, sep, _value = part.partition("=")
        parts.append(f"{key}={MASK}" if sep and is_sensitive_param(key) else part)
    return base + "?" + "&".join(parts) + fragment
