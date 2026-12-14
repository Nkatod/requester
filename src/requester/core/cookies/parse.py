"""Parsing and formatting of cookie strings.

Covers the ``Set-Cookie`` response header (RFC 6265 section 5.2), the editor line of the cookie
manager (``name=value; Path=/; Secure``) and the request ``Cookie`` header.

Cookie values are secrets: nothing in this module puts a name or a value into an error text.
"""

from datetime import UTC, datetime, timedelta

from ..errors import ValidationError
from ..models import CookieData, SameSite
from ._dates import format_cookie_date, parse_cookie_date
from ._match import (
    default_path,
    domain_match,
    is_ip,
    is_public_suffix,
    normalize_domain,
)

__all__ = [
    "merge_cookie_headers",
    "parse_cookie_header",
    "parse_cookie_string",
    "parse_set_cookie",
    "to_cookie_string",
]

_MAX_PAIR_BYTES = 4096
_MAX_ATTR_LEN = 1024
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MAX_DATE = datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)
_SAME_SITE: dict[str, SameSite] = {"lax": "Lax", "strict": "Strict", "none": "None"}
_CONTROL = frozenset(chr(i) for i in range(0x20) if i != 0x09) | {"\x7f"}


class _Rejected(Exception):  # noqa: N818 - internal control flow, never leaves this module
    """The cookie is refused; ``args[0]`` is a user-facing reason without cookie data."""


def _parse(header: str, host: str, path: str, now: datetime) -> CookieData:
    """Core of the Set-Cookie algorithm; raises :class:`_Rejected` with a reason.

    ``path`` is the default cookie path (from the request URL, or ``/`` in the cookie manager).
    """
    pair, _, rest = header.partition(";")
    if "=" not in pair:
        raise _Rejected("The cookie must look like name=value.")
    name, _, value = pair.partition("=")
    name, value = name.strip(), value.strip()
    if not name:
        raise _Rejected("The cookie name is empty.")
    if _CONTROL & set(name + value):
        raise _Rejected("The cookie contains control characters.")
    if len((name + value).encode("utf-8", "replace")) > _MAX_PAIR_BYTES:
        raise _Rejected("The cookie is too large.")

    domain_attr = ""
    cookie_path = path
    expires: datetime | None = None
    max_age: datetime | None = None
    secure = http_only = False
    same_site: SameSite | None = None
    for attr in rest.split(";"):
        key, _, attr_value = attr.partition("=")
        key, attr_value = key.strip().lower(), attr_value.strip()
        if len(attr_value) > _MAX_ATTR_LEN:
            continue
        match key:
            case "domain":
                domain_attr = attr_value
            case "path":
                cookie_path = attr_value if attr_value.startswith("/") else path
            case "expires":
                expires = parse_cookie_date(attr_value)
            case "max-age":
                max_age = _max_age_to_date(attr_value, now, max_age)
            case "secure":
                secure = True
            case "httponly":
                http_only = True
            case "samesite":
                same_site = _SAME_SITE.get(attr_value.lower())
            case _:
                pass

    domain, host_only = _resolve_domain(domain_attr, host)
    return CookieData(
        name=name,
        value=value,
        domain=domain,
        host_only=host_only,
        path=cookie_path,
        expires=max_age if max_age is not None else expires,
        secure=secure,
        http_only=http_only,
        same_site=same_site,
        created_at=now,
    )


def _max_age_to_date(text: str, now: datetime, previous: datetime | None) -> datetime | None:
    digits = text[1:] if text.startswith("-") else text
    if not digits.isascii() or not digits.isdigit():
        return previous
    seconds = int(text)
    if seconds <= 0:
        return _EPOCH
    try:
        return min(now + timedelta(seconds=seconds), _MAX_DATE)
    except OverflowError:
        return _MAX_DATE


def _resolve_domain(attr: str, host: str) -> tuple[str, bool]:
    domain = normalize_domain(attr)
    if not domain:
        return host, True
    if is_public_suffix(domain):
        if domain == host:
            return host, True
        raise _Rejected("The Domain attribute is a public suffix.")
    if is_ip(host):
        if domain == host:
            return host, True
        raise _Rejected("The Domain attribute does not match the host.")
    if not domain_match(host, domain):
        raise _Rejected("The Domain attribute does not match the host.")
    return domain, False


def parse_set_cookie(
    header: str, host: str, request_path: str, now: datetime | None = None
) -> CookieData | None:
    """Parse one ``Set-Cookie`` header value received from ``host`` for ``request_path``.

    ``host`` must be canonical (see ``resolve_target``). Returns ``None`` for a cookie that the
    user agent has to ignore (no ``=``, empty name, foreign ``Domain``, public suffix, too large).
    A ``Max-Age <= 0`` or past ``Expires`` yields a cookie whose ``expires`` is in the past
    (a deletion request).
    """
    when = now or datetime.now(UTC)
    try:
        return _parse(header, host, default_path(request_path), when)
    except _Rejected:
        return None


def parse_cookie_string(text: str, domain: str, now: datetime | None = None) -> CookieData:
    """Parse the cookie manager line ``name=value; Path=/; Secure`` for ``domain``.

    Without ``Domain`` the cookie is host-only for ``domain``; the path defaults to ``/``.

    Raises:
        ValidationError: the line is not a valid cookie for that domain (the message never
            contains the cookie value).
    """
    host = normalize_domain(domain)
    if not host:
        raise ValidationError("Empty domain", user_message="Enter a domain name.")
    try:
        return _parse(text, host, "/", now or datetime.now(UTC))
    except _Rejected as exc:
        raise ValidationError("Invalid cookie string", user_message=str(exc)) from None


def to_cookie_string(cookie: CookieData) -> str:
    """Format a cookie as the manager editor line (inverse of :func:`parse_cookie_string`)."""
    parts = [f"{cookie.name}={cookie.value}", f"Path={cookie.path}"]
    if not cookie.host_only:
        parts.append(f"Domain={cookie.domain}")
    if cookie.expires is not None:
        parts.append(f"Expires={format_cookie_date(cookie.expires)}")
    if cookie.secure:
        parts.append("Secure")
    if cookie.http_only:
        parts.append("HttpOnly")
    if cookie.same_site is not None:
        parts.append(f"SameSite={cookie.same_site}")
    return "; ".join(parts)


def parse_cookie_header(header: str) -> list[tuple[str, str]]:
    """Split a request ``Cookie`` header into ``(name, value)`` pairs, in order.

    Segments without ``=`` or with an empty name are skipped.
    """
    pairs: list[tuple[str, str]] = []
    for segment in header.split(";"):
        name, sep, value = segment.partition("=")
        name = name.strip()
        if sep and name:
            pairs.append((name, value.strip()))
    return pairs


def merge_cookie_headers(user: str | None, jar: str | None) -> str | None:
    """Combine the user's ``Cookie`` header with the jar's: user values win by name.

    The user's pairs come first, in their order; jar pairs whose name the user already set
    are dropped. Returns ``None`` when both are empty.
    """
    user_pairs = parse_cookie_header(user) if user else []
    user_names = {name for name, _ in user_pairs}
    jar_pairs = [(n, v) for n, v in parse_cookie_header(jar) if n not in user_names] if jar else []
    merged = "; ".join(f"{n}={v}" for n, v in [*user_pairs, *jar_pairs])
    return merged or None
