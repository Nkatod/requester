"""Building the final URL of a request (docs/ARCHITECTURE.md section 4, step 4).

Steps: pick the enabled query parameters; resolve variables in the base, in every key and value
and in the path variable values; merge; default the scheme; fill ``:name`` path variables;
percent-encode when the request asks for it (``RequestSettings.encode_url``).
"""

from dataclasses import replace

from ..errors import ValidationError
from ..models import Url
from ..urlkit import (
    EncodeMode,
    QueryItem,
    build,
    encode,
    ensure_scheme,
    fill_path_variables,
    parse,
)
from .resolving import TextResolver

__all__ = ["build_final_url", "default_port"]

_DEFAULT_PORTS = {"http": "80", "https": "443"}


def default_port(scheme: str | None) -> str | None:
    """The default port of ``http`` / ``https`` (``None`` for other schemes)."""
    return _DEFAULT_PORTS.get((scheme or "").lower())


def _enabled_query(url: Url, raw_query: list[QueryItem] | None) -> list[QueryItem]:
    """The query items to send, unresolved.

    ``url.query`` is the source of truth (it also holds the disabled items, which are never
    sent). A URL that has no ``query`` rows at all (hand-written file, importer shortcut) falls
    back to the query part of ``url.raw``.
    """
    if url.query:
        return [QueryItem(p.key, p.value) for p in url.query if p.enabled]
    return list(raw_query or [])


def build_final_url(url: Url, resolve: TextResolver, *, encode_mode: EncodeMode) -> str:
    """Return the URL to send for ``url`` (variables resolved, path variables filled).

    Rows without a key and without a value (the empty last row of the table, a lone ``?``) are
    dropped; a row with a key and no ``=`` stays ``?flag``. A resolved base that already has a
    query (``{{baseUrl}}`` = ``https://x/api?v=1``) keeps it; the request's own parameters
    follow. Raises :class:`ValidationError` if the result is empty.
    """
    parts = parse(url.raw)
    base = build(replace(parts, query=None, fragment=None))
    resolved = parse(resolve(base))

    items: list[QueryItem] = [i for i in resolved.query or [] if i.key or i.value]
    for key, value in _enabled_query(url, parts.query):
        resolved_key = resolve(key)
        resolved_value = None if value is None else resolve(value)
        if resolved_key or resolved_value:
            items.append(QueryItem(resolved_key, resolved_value))

    fragment = resolved.fragment if parts.fragment is None else resolve(parts.fragment)
    text = build(replace(resolved, query=items or None, fragment=fragment))
    text = ensure_scheme(text)
    if not text:
        raise ValidationError(
            "empty URL",
            user_message="The request URL is empty. Enter a URL and send the request again.",
        )

    values = {p.key: resolve(p.value) for p in url.path_variables if p.value}
    if values:
        text = fill_path_variables(text, values)
    return encode(text, encode_mode)
