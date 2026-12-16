"""Lossless URL splitting and joining that tolerates ``{{variables}}`` anywhere.

``build(parse(x)) == x`` holds for *every* string ``x`` (the parts partition the text), not just
for well-formed URLs. Nothing is decoded or encoded here; see :mod:`requester.core.urlkit.encode`.
"""

import re
from dataclasses import dataclass, field
from typing import NamedTuple

from ._scan import (
    VAR_RE,
    count_outside,
    find_outside,
    find_str_outside,
    rfind_outside,
    split_outside,
)

__all__ = ["QueryItem", "UrlParts", "build", "build_query", "parse", "parse_query"]

_PORT_RE = re.compile(r"[0-9]*")


class QueryItem(NamedTuple):
    """One ``key[=value]`` pair of a query string; ``value=None`` means no ``=`` (``?flag``)."""

    key: str
    value: str | None


@dataclass(slots=True, frozen=True)
class UrlParts:
    """A URL split into components; each is ``None`` when its delimiter is absent.

    * ``protocol`` - text before ``://`` (``"https"``, ``"{{scheme}}"``), without the delimiter.
    * ``auth`` - ``user[:password]`` before the last ``@`` of the authority.
    * ``host`` - host name, IPv4, ``[IPv6]`` or a variable such as ``{{baseUrl}}`` (may be ``""``).
    * ``port`` - text after the ``:`` (``""`` for ``host:``); digits and/or variables only.
    * ``path_segments`` - the path split at ``/`` without the leading slash: ``/a/b/`` is
      ``["a", "b", ""]``, ``/`` is ``[""]`` and no path at all is ``[]``.
    * ``query`` - ``None`` without ``?``; ``?`` alone is ``[QueryItem("", None)]`` (one empty pair).
    * ``fragment`` - text after the first ``#`` outside variables (``""`` for a lone ``#``).
    """

    protocol: str | None = None
    auth: str | None = None
    host: str = ""
    port: str | None = None
    path_segments: list[str] = field(default_factory=list)
    query: list[QueryItem] | None = None
    fragment: str | None = None

    @property
    def path(self) -> str:
        """The path with its leading slash (``""`` when there is none)."""
        return "/" + "/".join(self.path_segments) if self.path_segments else ""


def parse_query(query: str) -> list[QueryItem]:
    """Split a query string (without ``?``) into pairs at ``&`` and the first ``=``.

    Empty pieces are kept as ``QueryItem("", None)`` so that ``build_query`` restores the text.
    """
    items: list[QueryItem] = []
    for piece in split_outside(query, "&"):
        eq = find_outside(piece, "=")
        if eq == -1:
            items.append(QueryItem(piece, None))
        else:
            items.append(QueryItem(piece[:eq], piece[eq + 1 :]))
    return items


def build_query(items: list[QueryItem]) -> str:
    """Join pairs into a query string (without ``?``)."""
    return "&".join(k if v is None else f"{k}={v}" for k, v in items)


def _split_protocol(raw: str) -> tuple[str | None, str]:
    idx = find_str_outside(raw, "://")
    if idx > 0 and find_outside(raw[:idx], "/?#") == -1:
        return raw[:idx], raw[idx + 3 :]
    return None, raw


def _split_host_port(hostport: str) -> tuple[str, str | None]:
    if hostport.startswith("["):
        close = hostport.find("]")
        if close != -1:
            rest = hostport[close + 1 :]
            if rest.startswith(":") and _PORT_RE.fullmatch(VAR_RE.sub("", rest[1:])):
                return hostport[: close + 1], rest[1:]
            return hostport, None
    if count_outside(hostport, ":") != 1:
        return hostport, None
    colon = rfind_outside(hostport, ":")
    port = hostport[colon + 1 :]
    if _PORT_RE.fullmatch(VAR_RE.sub("", port)):
        return hostport[:colon], port
    return hostport, None


def parse(raw: str) -> UrlParts:
    """Split ``raw`` into :class:`UrlParts`. Never raises; ``{{vars}}`` are opaque atoms.

    ``{{baseUrl}}/users`` has host ``{{baseUrl}}``; ``localhost:8080/a`` has no protocol
    (as in Postman a missing scheme is not invented here - see ``encode.ensure_scheme``).
    """
    fragment: str | None = None
    hash_at = find_outside(raw, "#")
    if hash_at != -1:
        fragment = raw[hash_at + 1 :]
        raw = raw[:hash_at]

    query: list[QueryItem] | None = None
    q_at = find_outside(raw, "?")
    if q_at != -1:
        query = parse_query(raw[q_at + 1 :])
        raw = raw[:q_at]

    protocol, rest = _split_protocol(raw)

    slash = find_outside(rest, "/")
    authority, path = (rest, "") if slash == -1 else (rest[:slash], rest[slash:])
    segments = split_outside(path[1:], "/") if path else []

    auth: str | None = None
    at = rfind_outside(authority, "@")
    if at != -1:
        auth = authority[:at]
        authority = authority[at + 1 :]
    host, port = _split_host_port(authority)

    return UrlParts(protocol, auth, host, port, segments, query, fragment)


def build(parts: UrlParts) -> str:
    """Join :class:`UrlParts` back into a URL string (inverse of :func:`parse`)."""
    out: list[str] = []
    if parts.protocol is not None:
        out += [parts.protocol, "://"]
    if parts.auth is not None:
        out += [parts.auth, "@"]
    out.append(parts.host)
    if parts.port is not None:
        out += [":", parts.port]
    if parts.path_segments:
        out += ["/", "/".join(parts.path_segments)]
    if parts.query is not None:
        out += ["?", build_query(parts.query)]
    if parts.fragment is not None:
        out += ["#", parts.fragment]
    return "".join(out)
