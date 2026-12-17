"""Encoding of a *resolved* URL (Postman's "Encode URL automatically") and scheme defaulting.

Only characters that must be escaped are touched; existing ``%XX`` triplets, ``+`` and
``{{variables}}`` are kept as they are. Encoding is applied after variables are resolved, so any
reference still present here is an unresolved one and is left alone.
"""

import re
from dataclasses import replace
from typing import Literal

from ._scan import VAR_RE, split_outside
from .parts import QueryItem, build, parse

__all__ = [
    "EncodeMode",
    "encode",
    "encode_path_segment",
    "encode_query_key",
    "encode_query_value",
    "encode_variants",
    "ensure_scheme",
    "to_ascii_host",
]

type EncodeMode = Literal["auto", "none"]

_C0 = frozenset(chr(i) for i in range(0x20)) | {"\x7f"}
_PATH = _C0 | set(' "<>`{}')
_QUERY_KEY = _C0 | set(" \"#<>'&=")
_QUERY_VALUE = _C0 | set(" \"#<>'&")
_FRAGMENT = _C0 | set(' "<>`')
_USERINFO = _PATH | set("/:;=@[\\]^|")
_PATH_SEGMENT = _PATH | set("/?#")

_HEX_ESCAPE_RE = re.compile(r"%[0-9A-Fa-f]{2}")


def _escape(ch: str) -> str:
    try:
        data = ch.encode("utf-8")
    except UnicodeEncodeError:  # lone surrogate
        data = "�".encode()
    return "".join(f"%{b:02X}" for b in data)


def _pct(text: str, unsafe: frozenset[str]) -> str:
    """Percent-encode chars of ``unsafe`` (and non-ASCII); keep ``%XX`` and ``{{vars}}``."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("{{", i) and (m := VAR_RE.match(text, i)):
            out.append(m.group())
            i = m.end()
            continue
        if text[i] == "%" and _HEX_ESCAPE_RE.match(text, i):
            out.append(text[i : i + 3])
            i += 3
            continue
        ch = text[i]
        out.append(_escape(ch) if ch == "%" or ch in unsafe or ord(ch) > 0x7E else ch)
        i += 1
    return "".join(out)


def to_ascii_host(host: str) -> str:
    """Convert non-ASCII labels of ``host`` to punycode (``münchen.de`` -> ``xn--mnchen-3ya.de``).

    Labels containing ``{{variables}}``, bracketed IPv6 literals and labels that cannot be
    converted are returned unchanged.
    """
    if host.isascii() or host.startswith("["):
        return host
    labels: list[str] = []
    for label in host.split("."):
        if label.isascii() or "{{" in label:
            labels.append(label)
            continue
        try:
            labels.append(label.encode("idna").decode("ascii"))
        except UnicodeError:
            labels.append(label)
    return ".".join(labels)


def _encode_auth(auth: str) -> str:
    parts = split_outside(auth, ":")
    user, password = parts[0], ":".join(parts[1:]) if len(parts) > 1 else None
    out = _pct(user, _USERINFO)
    if password is not None:
        out += ":" + _pct(password, _USERINFO)
    return out


def encode(raw: str, mode: EncodeMode = "auto") -> str:
    """Encode a resolved URL; ``mode="none"`` returns it as is.

    ``auto`` percent-encodes spaces, quotes, ``<>`` and non-ASCII characters (as UTF-8) in the
    path, query keys/values, fragment and user info, converts an IDN host to punycode, and
    escapes a ``%`` that does not start a ``%XX`` triplet. ``+``, ``%XX`` and ``{{vars}}`` stay.
    """
    if mode == "none":
        return raw
    parts = parse(raw)
    query = parts.query
    if query is not None:
        query = [
            QueryItem(
                _pct(k, _QUERY_KEY),
                None if v is None else _pct(v, _QUERY_VALUE),
            )
            for k, v in query
        ]
    return build(
        replace(
            parts,
            auth=None if parts.auth is None else _encode_auth(parts.auth),
            host=to_ascii_host(parts.host),
            path_segments=[_pct(s, _PATH) for s in parts.path_segments],
            query=query,
            fragment=None if parts.fragment is None else _pct(parts.fragment, _FRAGMENT),
        )
    )


def encode_query_key(text: str) -> str:
    """Encode one *resolved* query key so that it cannot change the URL structure.

    ``&``, ``=``, ``#``, space, quotes, ``<>`` and non-ASCII are escaped; ``%XX`` and ``{{vars}}``
    stay (so applying it twice, or after :func:`encode`, changes nothing).
    """
    return _pct(text, _QUERY_KEY)


def encode_query_value(text: str) -> str:
    """Encode one *resolved* query value (``&``, ``#``, space, quotes, ``<>``, non-ASCII...)."""
    return _pct(text, _QUERY_VALUE)


def encode_path_segment(text: str) -> str:
    """Encode a value that replaces one path segment (a path variable): also ``/``, ``?``, ``#``."""
    return _pct(text, _PATH_SEGMENT)


def encode_variants(text: str) -> list[str]:
    """Every form in which ``text`` may appear inside an encoded URL (without ``text`` itself).

    The same value is escaped differently in the path, a path variable, a query key or value, the
    fragment and the user info; used to find a secret value in an encoded URL.
    """
    forms = {
        _pct(text, unsafe)
        for unsafe in (_PATH, _PATH_SEGMENT, _QUERY_KEY, _QUERY_VALUE, _FRAGMENT, _USERINFO)
    }
    forms.discard(text)
    return sorted(forms)


def ensure_scheme(raw: str, default: str = "http") -> str:
    """Trim ``raw`` and prepend ``http://`` when it has no scheme (as Postman does).

    Call it on the *resolved* URL: ``{{baseUrl}}/x`` may still resolve to ``https://...``.
    """
    text = raw.strip()
    if not text or parse(text).protocol is not None:
        return text
    return f"{default}://{text}"
