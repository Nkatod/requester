"""Host, domain and path matching helpers (RFC 6265 sections 5.1.2 - 5.1.4)."""

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

from ..errors import ValidationError
from ..urlkit import to_ascii_host

__all__ = [
    "Target",
    "default_path",
    "domain_match",
    "is_ip",
    "is_public_suffix",
    "normalize_domain",
    "path_match",
    "resolve_target",
]

# There is no public suffix list in the dependencies: single labels and the most common
# two-level registries are refused as ``Domain=`` values (ADR in the task report).
_TWO_LEVEL_SUFFIXES = frozenset(
    {
        "co.uk",
        "org.uk",
        "ac.uk",
        "gov.uk",
        "me.uk",
        "ltd.uk",
        "plc.uk",
        "com.au",
        "net.au",
        "org.au",
        "edu.au",
        "gov.au",
        "co.nz",
        "org.nz",
        "net.nz",
        "co.jp",
        "ne.jp",
        "or.jp",
        "ac.jp",
        "com.cn",
        "net.cn",
        "org.cn",
        "gov.cn",
        "com.br",
        "net.br",
        "org.br",
        "com.mx",
        "co.in",
        "net.in",
        "org.in",
        "co.za",
        "com.tr",
        "com.ua",
        "com.hk",
        "com.sg",
        "co.kr",
        "co.il",
    }
)


@dataclass(slots=True, frozen=True)
class Target:
    """The parts of a request URL that cookies depend on."""

    host: str
    path: str
    secure: bool


def resolve_target(url: str) -> Target:
    """Extract the canonical host, path and transport security from ``url``.

    A URL without scheme is read as ``http://``. The host is lower-cased, punycoded and
    without the trailing dot.

    Raises:
        ValidationError: the URL is malformed or has no host.
    """
    text = url.strip()
    if "://" not in text:
        text = "http://" + text
    try:
        parts = urlsplit(text)
        host = parts.hostname
    except ValueError:
        raise ValidationError("Malformed URL", user_message="The URL is not valid.") from None
    if not host:
        raise ValidationError("URL has no host", user_message="The URL has no host name.")
    return Target(
        host=normalize_domain(host),
        path=parts.path,
        secure=parts.scheme.lower() in ("https", "wss"),
    )


def normalize_domain(domain: str) -> str:
    """Lower-case, strip one leading dot, whitespace and the trailing dot, punycode the labels."""
    text = domain.strip().lower().removeprefix(".").removesuffix(".")
    return to_ascii_host(text)


def is_ip(host: str) -> bool:
    """True when ``host`` is an IPv4 or IPv6 literal (without brackets)."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def is_public_suffix(domain: str) -> bool:
    """Heuristic stand-in for a public suffix list: a single label or a common registry."""
    return "." not in domain or domain in _TWO_LEVEL_SUFFIXES


def domain_match(host: str, domain: str, *, host_only: bool = False) -> bool:
    """RFC 6265 domain-match of a request ``host`` against a cookie ``domain``."""
    if host == domain:
        return True
    return not host_only and host.endswith("." + domain) and not is_ip(host)


def default_path(request_path: str) -> str:
    """Default cookie path of a request path (RFC 6265 section 5.1.4)."""
    if not request_path.startswith("/") or request_path.count("/") <= 1:
        return "/"
    return request_path[: request_path.rindex("/")]


def path_match(request_path: str, cookie_path: str) -> bool:
    """RFC 6265 path-match of ``request_path`` against a cookie path."""
    path = request_path if request_path.startswith("/") else "/"
    if path == cookie_path:
        return True
    if not path.startswith(cookie_path):
        return False
    return cookie_path.endswith("/") or path[len(cookie_path)] == "/"
