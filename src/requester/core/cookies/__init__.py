"""Cookie jar (RFC 6265) with persistence in ``.local/cookies.json`` (T-016)."""

from .allowlist import CookieAccessError, CookieAllowlist, ScriptCookies
from .jar import MAX_COOKIES_PER_DOMAIN, MAX_COOKIES_TOTAL, CookieJar, CookieKey, cookie_key
from .parse import (
    merge_cookie_headers,
    parse_cookie_header,
    parse_cookie_string,
    parse_set_cookie,
    to_cookie_string,
)
from .store import COOKIES_SCHEMA, load_cookies, save_cookies

__all__ = [
    "COOKIES_SCHEMA",
    "MAX_COOKIES_PER_DOMAIN",
    "MAX_COOKIES_TOTAL",
    "CookieAccessError",
    "CookieAllowlist",
    "CookieJar",
    "CookieKey",
    "ScriptCookies",
    "cookie_key",
    "load_cookies",
    "merge_cookie_headers",
    "parse_cookie_header",
    "parse_cookie_string",
    "parse_set_cookie",
    "save_cookies",
    "to_cookie_string",
]
