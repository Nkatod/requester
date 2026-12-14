"""Domains whose cookies scripts may touch (``pm.cookies.jar()``, docs/SCRIPTING.md section 4.7)."""

import threading
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from ..errors import RequesterError, ValidationError
from ..models import CookieData, SameSite
from ._dates import parse_cookie_date
from ._match import domain_match, normalize_domain, resolve_target
from .jar import CookieJar

__all__ = ["CookieAccessError", "CookieAllowlist", "ScriptCookies"]


class CookieAccessError(RequesterError):
    """A script touched cookies of a domain that is not in the allowlist."""

    default_user_message = "The domain is not in the cookie allowlist."


class CookieAllowlist:
    """Set of allowed domains; an entry covers the domain and all its subdomains.

    Stored by the app in ``.local/state.json`` (``cookie_allowlist``); this class is the in-memory
    model with normalisation and the access check. Thread-safe.
    """

    def __init__(self, domains: Iterable[str] = ()) -> None:
        self._lock = threading.RLock()
        self._domains: list[str] = []
        self.set_domains(domains)

    @property
    def domains(self) -> list[str]:
        """The allowed domains, in the order they were added."""
        with self._lock:
            return list(self._domains)

    def set_domains(self, domains: Iterable[str]) -> None:
        """Replace the list (invalid and duplicate entries are dropped)."""
        cleaned: list[str] = []
        for item in domains:
            try:
                domain = _clean(item)
            except ValidationError:
                continue
            if domain not in cleaned:
                cleaned.append(domain)
        with self._lock:
            self._domains = cleaned

    def add(self, domain: str) -> str:
        """Add ``domain`` (``example.com``, ``.example.com`` or a URL); returns the stored form.

        Raises:
            ValidationError: nothing usable was entered.
        """
        cleaned = _clean(domain)
        with self._lock:
            if cleaned not in self._domains:
                self._domains.append(cleaned)
        return cleaned

    def remove(self, domain: str) -> bool:
        """Remove ``domain``; returns whether it was present."""
        try:
            cleaned = _clean(domain)
        except ValidationError:
            return False
        with self._lock:
            if cleaned in self._domains:
                self._domains.remove(cleaned)
                return True
        return False

    def allows(self, url: str) -> bool:
        """True when the host of ``url`` is an allowed domain or its subdomain."""
        try:
            host = resolve_target(url).host
        except ValidationError:
            return False
        with self._lock:
            return any(domain_match(host, d) for d in self._domains)

    def require(self, url: str) -> None:
        """Raise :class:`CookieAccessError` unless :meth:`allows` ``url``."""
        if not self.allows(url):
            raise CookieAccessError(
                "Cookie access denied",
                user_message=(
                    "Scripts cannot access cookies of this domain. "
                    "Add it to the Domains Allowlist in the cookie manager."
                ),
            )


def _clean(text: str) -> str:
    entry = text.strip()
    if "://" in entry or "/" in entry:
        entry = resolve_target(entry).host
    domain = normalize_domain(entry)
    if not domain or any(ch.isspace() or ch in ",;" for ch in domain):
        raise ValidationError("Invalid domain", user_message="Enter a valid domain name.")
    return domain


class ScriptCookies:
    """The jar as scripts see it (``pm.cookies.jar()``): every call checks the allowlist.

    Operates on the cookies that apply to a URL, like Postman's ``jar.get/set/unset/clear``.
    """

    def __init__(self, jar: CookieJar, allowlist: CookieAllowlist) -> None:
        self._jar = jar
        self._allowlist = allowlist

    def get(self, url: str, name: str) -> CookieData | None:
        """The cookie ``name`` a request to ``url`` would carry (the most specific one)."""
        self._allowlist.require(url)
        for cookie in self._jar.matching(url):
            if cookie.name == name:
                return cookie
        return None

    def get_all(self, url: str) -> list[CookieData]:
        """All cookies a request to ``url`` would carry."""
        self._allowlist.require(url)
        return self._jar.matching(url)

    def set(
        self,
        url: str,
        name: str,
        value: str,
        *,
        domain: str | None = None,
        path: str = "/",
        expires: datetime | str | None = None,
        max_age: int | None = None,
        secure: bool = False,
        http_only: bool = False,
        same_site: SameSite | None = None,
    ) -> CookieData | None:
        """Add or replace a cookie for the host of ``url`` (host-only unless ``domain`` is given).

        Raises:
            CookieAccessError: the host is not allowed.
            ValidationError: ``domain`` does not cover the host of ``url`` or ``expires`` is bad.
        """
        self._allowlist.require(url)
        host = resolve_target(url).host
        cookie_domain, host_only = host, True
        if domain:
            wanted = normalize_domain(domain)
            if not domain_match(host, wanted):
                raise ValidationError(
                    "Domain does not match the URL",
                    user_message="The cookie domain does not match the URL.",
                )
            cookie_domain, host_only = wanted, False
        when: datetime | None
        if max_age is not None:
            when = datetime.now(UTC) + timedelta(seconds=max_age)
        elif isinstance(expires, str):
            when = parse_cookie_date(expires)
            if when is None:
                raise ValidationError("Bad expires", user_message="The expiry date is not valid.")
        else:
            when = expires
        return self._jar.upsert(
            CookieData(
                name=name,
                value=value,
                domain=cookie_domain,
                host_only=host_only,
                path=path,
                expires=when,
                secure=secure,
                http_only=http_only,
                same_site=same_site,
            )
        )

    def unset(self, url: str, name: str) -> int:
        """Delete the cookies named ``name`` that apply to ``url``; returns how many."""
        self._allowlist.require(url)
        return self._jar.remove_matching(url, name)

    def clear(self, url: str) -> int:
        """Delete all cookies that apply to ``url``; returns how many."""
        self._allowlist.require(url)
        return self._jar.remove_matching(url)
