"""Building the final URL of a request (docs/ARCHITECTURE.md section 4, step 4).

Steps: pick the enabled query parameters; resolve variables in the base, in every key and value
and in the path variable values; encode the structured pieces; merge; default the scheme; fill
``:name`` path variables; percent-encode the whole text when the request asks for it
(``RequestSettings.encode_url``).

Structured pieces are the rows of the Params table and the path variable values. With encoding
on, each resolved key, value and path variable value is escaped *on its own* before it is glued
into the URL, so ``&``, ``#``, ``=``, ``?`` or ``/`` inside a value can neither start another
parameter nor a fragment. What the user typed into the URL field itself stays text and is parsed
as such. With encoding off nothing is escaped: the text goes out as written (a ``#`` in a value
then ends the URL, as it would in a browser).
"""

from collections.abc import Callable
from dataclasses import replace

from ..errors import ValidationError
from ..models import Url
from ..urlkit import (
    EncodeMode,
    QueryItem,
    build,
    encode,
    encode_path_segment,
    encode_query_key,
    encode_query_value,
    ensure_scheme,
    extract_path_variables,
    fill_path_variables,
    parse,
)
from .resolving import TextResolver

__all__ = ["build_final_url", "check_no_control_chars", "default_port"]

_DEFAULT_PORTS = {"http": "80", "https": "443"}
_FORBIDDEN_CHARS = ("\r", "\n", "\x00")


def default_port(scheme: str | None) -> str | None:
    """The default port of ``http`` / ``https`` (``None`` for other schemes)."""
    return _DEFAULT_PORTS.get((scheme or "").lower())


def check_no_control_chars(value: str, what: str) -> None:
    """Raise :class:`ValidationError` if ``value`` has CR, LF or NUL (the message has no value)."""
    if any(ch in value for ch in _FORBIDDEN_CHARS):
        raise ValidationError(
            f"control character in {what}",
            user_message=(
                f"The {what} contains a line break or a control character "
                "after its variables were resolved."
            ),
        )


def build_final_url(
    url: Url,
    resolve: TextResolver,
    *,
    encode_mode: EncodeMode,
    warn: Callable[[str], None] = lambda message: None,
) -> str:
    """Return the URL to send for ``url`` (variables resolved, path variables filled).

    The query comes from ``url.query`` (enabled rows only; they are encoded one by one); a URL
    that has no rows at all (hand-written file, importer shortcut) falls back to the query text
    of ``url.raw``, which is treated as typed text. Rows without a key and without a value (the
    empty last row, a lone ``?``) are dropped; a row with a key and no ``=`` stays ``?flag``. A
    resolved base that already has a query (``{{baseUrl}}`` = ``https://x/api?v=1``) keeps it;
    the request's own parameters follow. ``warn`` receives texts (names only) about path
    variables that are empty or not used. Raises :class:`ValidationError` if the result is empty
    or contains CR, LF or NUL.
    """
    structured = bool(url.query)
    encoding = encode_mode == "auto"
    parts = parse(url.raw)
    base = build(replace(parts, query=None, fragment=None))
    resolved = parse(resolve(base))

    rows = (
        [(p.key, p.value) for p in url.query if p.enabled]
        if structured
        else [(i.key, i.value) for i in parts.query or []]
    )
    items: list[QueryItem] = [i for i in resolved.query or [] if i.key or i.value]
    for key, value in rows:
        resolved_key = resolve(key)
        resolved_value = None if value is None else resolve(value)
        if not (resolved_key or resolved_value):
            continue
        if structured and encoding:
            resolved_key = encode_query_key(resolved_key)
            if resolved_value is not None:
                resolved_value = encode_query_value(resolved_value)
        items.append(QueryItem(resolved_key, resolved_value))

    fragment = resolved.fragment if parts.fragment is None else resolve(parts.fragment)
    text = build(replace(resolved, query=items or None, fragment=fragment))
    text = ensure_scheme(text)
    if not text:
        raise ValidationError(
            "empty URL",
            user_message="The request URL is empty. Enter a URL and send the request again.",
        )

    in_url = extract_path_variables(text)
    values: dict[str, str] = {}
    for variable in url.path_variables:
        if variable.key not in in_url:
            warn(f"Path variable '{variable.key}' is not used in the URL")
        elif value := resolve(variable.value):
            values[variable.key] = encode_path_segment(value) if encoding else value
    for name in in_url:
        if name not in values:
            warn(f"Path variable '{name}' has no value; ':{name}' is sent as it is")
    if values:
        text = fill_path_variables(text, values)

    text = encode(text, encode_mode)
    check_no_control_chars(text, "request URL")
    return text
