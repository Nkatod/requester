"""The cookie jar: RFC 6265 storage, request matching and persistence."""

import threading
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..errors import ValidationError
from ..models import CookieData
from ._match import Target, domain_match, normalize_domain, path_match, resolve_target
from .parse import merge_cookie_headers, parse_cookie_string, parse_set_cookie
from .store import load_cookies, save_cookies

__all__ = ["MAX_COOKIES_PER_DOMAIN", "MAX_COOKIES_TOTAL", "CookieJar", "CookieKey", "cookie_key"]

MAX_COOKIES_PER_DOMAIN = 180
MAX_COOKIES_TOTAL = 3000
_MIN_DATE = datetime.min.replace(tzinfo=UTC)

type Clock = Callable[[], datetime]


@dataclass(slots=True, frozen=True)
class CookieKey:
    """Identity of a cookie in the jar: ``(name, domain, path)``."""

    name: str
    domain: str
    path: str


def cookie_key(cookie: CookieData) -> CookieKey:
    """The :class:`CookieKey` of ``cookie`` (domain as stored)."""
    return CookieKey(cookie.name, cookie.domain, cookie.path)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class CookieJar:
    """Cookies of the workspace, matched like a browser does (RFC 6265).

    * ``store_from_response`` applies ``Set-Cookie`` headers; call it for every hop of a redirect
      chain with the URL of that hop, so that the next hop sees the new cookies.
    * ``cookie_header_for`` builds the ``Cookie`` request header (optionally merged with the
      user's own header, whose values win).
    * The manager API (``domains``, ``cookies``, ``upsert``, ``add_from_string``, ``remove``,
      ``clear_domain``, ``clear``) edits the jar from the UI.

    All methods are thread-safe. Cookie values are secrets: ``repr`` shows only the count and no
    log record or error text contains a name or value. ``dirty`` becomes true on every change;
    :meth:`save` writes ``.local/cookies.json`` atomically (blocking I/O: call it from
    ``run_blocking`` and debounce it).
    """

    def __init__(
        self,
        cookies: Iterable[CookieData] = (),
        *,
        clock: Clock = _utc_now,
        path: Path | None = None,
    ) -> None:
        self._clock = clock
        self._lock = threading.RLock()
        self._save_lock = threading.Lock()  # one writer at a time; the last snapshot wins
        self._domain_counts: Counter[str] = Counter()
        self._items: dict[CookieKey, CookieData] = {}
        self._dirty = False
        self.path = path
        now = clock()
        for cookie in cookies:
            try:
                fixed = _normalized(cookie)  # hand-edited files: case, dots, relative paths
            except ValidationError:
                continue
            self._insert(fixed, now, keep_created=False)
        self._dirty = False

    # ------------------------------------------------------------------ persistence

    @classmethod
    def load(cls, path: Path, *, clock: Clock = _utc_now) -> CookieJar:
        """Open the jar stored in ``path`` (missing file = empty jar); expired cookies are dropped.

        Raises:
            StorageError: the file is unreadable or damaged.
            MigrationError: the file is of a newer schema version.
        """
        return cls(load_cookies(path), clock=clock, path=path)

    def save(self, path: Path | None = None) -> None:
        """Write the jar atomically to ``path`` (default: the path it was loaded from).

        Raises:
            ValidationError: no path is known.
            StorageError: the write failed.
        """
        target = path or self.path
        if target is None:
            raise ValidationError("The jar has no file path", user_message="No cookie file is set.")
        with self._save_lock:  # snapshot and write are one step: a stale snapshot never wins
            with self._lock:
                self._purge(self._clock())
                snapshot = [c.model_copy() for c in self._items.values()]
                self._dirty = False
            try:
                save_cookies(target, snapshot)
            except Exception:
                with self._lock:
                    self._dirty = True
                raise
        self.path = target

    def now(self) -> datetime:
        """Current time of the jar's clock (aware UTC); use it for expiry arithmetic."""
        return self._clock()

    @property
    def dirty(self) -> bool:
        """True when the jar changed since it was loaded or last saved."""
        return self._dirty

    def __repr__(self) -> str:
        return f"<CookieJar cookies={len(self._items)}>"

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    # ------------------------------------------------------------------ responses and requests

    def store_from_response(self, url: str, headers: Iterable[tuple[str, str]]) -> list[CookieData]:
        """Apply every ``Set-Cookie`` header of a response received from ``url``.

        Returns the cookies of this response in header order (copies), including those that
        deleted a stored cookie (past ``Expires`` / ``Max-Age=0``); cookies the user agent must
        ignore are omitted. A malformed ``url`` stores nothing.
        """
        try:
            target = resolve_target(url)
        except ValidationError:
            return []
        now = self._clock()
        accepted: list[CookieData] = []
        with self._lock:
            for name, value in headers:
                if name.lower() != "set-cookie":
                    continue
                cookie = parse_set_cookie(value, target.host, target.path, now)
                if cookie is None:
                    continue
                self._insert(cookie, now, keep_created=True)
                accepted.append(cookie.model_copy())
        return accepted

    def matching(self, url: str, *, ignore_secure: bool = False) -> list[CookieData]:
        """Cookies that a request to ``url`` carries, in ``Cookie`` header order (copies).

        Longer paths come first, then older cookies. ``Secure`` cookies are skipped for non-HTTPS
        URLs unless ``ignore_secure`` is set. A malformed ``url`` matches nothing.
        """
        try:
            target = resolve_target(url)
        except ValidationError:
            return []
        now = self._clock()
        with self._lock:
            found = [
                c
                for c in self._items.values()
                if not _expired(c, now) and _applies(c, target, ignore_secure)
            ]
        found.sort(key=lambda c: (-len(c.path), c.created_at or _MIN_DATE))
        return [c.model_copy() for c in found]

    def cookie_header_for(self, url: str, user_header: str | None = None) -> str | None:
        """Value of the ``Cookie`` header for a request to ``url``, or ``None`` if empty.

        ``user_header`` is a ``Cookie`` header the user set by hand: its cookies come first and
        win over jar cookies of the same name.
        """
        jar_part = "; ".join(f"{c.name}={c.value}" for c in self.matching(url)) or None
        return merge_cookie_headers(user_header, jar_part)

    # ------------------------------------------------------------------ manager API

    def domains(self) -> list[str]:
        """Sorted domains of the stored (not expired) cookies."""
        now = self._clock()
        with self._lock:
            return sorted({c.domain for c in self._items.values() if not _expired(c, now)})

    def cookies(self, domain: str | None = None) -> list[CookieData]:
        """Stored (not expired) cookies, optionally of one ``domain`` (copies, jar order)."""
        wanted = normalize_domain(domain) if domain is not None else None
        now = self._clock()
        with self._lock:
            return [
                c.model_copy()
                for c in self._items.values()
                if not _expired(c, now) and (wanted is None or c.domain == wanted)
            ]

    def get(self, name: str, domain: str, path: str = "/") -> CookieData | None:
        """The cookie with this identity, or ``None``."""
        key = CookieKey(name, normalize_domain(domain), path)
        with self._lock:
            cookie = self._items.get(key)
            if cookie is None or _expired(cookie, self._clock()):
                return None
            return cookie.model_copy()

    def upsert(self, cookie: CookieData) -> CookieData | None:
        """Add or replace a cookie (the identity is ``name``, ``domain``, ``path``).

        The creation time of a replaced cookie is kept. Returns the stored copy, or ``None``
        when the cookie is already expired (it removes the stored one instead).

        Raises:
            ValidationError: the name or the domain is empty.
        """
        fixed = _normalized(cookie)
        now = self._clock()
        with self._lock:
            self._insert(fixed, now, keep_created=True)
            stored = self._items.get(cookie_key(fixed))
            return stored.model_copy() if stored is not None else None

    def update(self, old: CookieKey, cookie: CookieData) -> CookieData | None:
        """Replace the cookie ``old`` by ``cookie`` (which may change name, domain or path).

        The creation time of ``old`` is kept. Another cookie with the new identity is overwritten.
        """
        fixed = _normalized(cookie)
        now = self._clock()
        with self._lock:
            previous = self._pop(old)
            if previous is not None:
                fixed = fixed.model_copy(update={"created_at": previous.created_at})
                self._dirty = True
            self._insert(fixed, now, keep_created=previous is None)
            stored = self._items.get(cookie_key(fixed))
            return stored.model_copy() if stored is not None else None

    def add_from_string(self, domain: str, text: str) -> CookieData | None:
        """Add or replace a cookie typed in the manager as ``name=value; Path=/; Secure ...``.

        Raises:
            ValidationError: the line is not a valid cookie for ``domain``.
        """
        return self.upsert(parse_cookie_string(text, domain, self._clock()))

    def remove(self, name: str, domain: str, path: str = "/") -> bool:
        """Delete one cookie; returns whether it existed."""
        key = CookieKey(name, normalize_domain(domain), path)
        with self._lock:
            removed = self._pop(key) is not None
            self._dirty = self._dirty or removed
            return removed

    def clear_domain(self, domain: str) -> int:
        """Delete every cookie stored under ``domain``; returns how many were removed."""
        wanted = normalize_domain(domain)
        with self._lock:
            return self._delete_where(lambda c: c.domain == wanted)

    def clear(self) -> int:
        """Delete all cookies; returns how many were removed."""
        with self._lock:
            return self._delete_where(lambda _c: True)

    def remove_matching(self, url: str, name: str | None = None) -> int:
        """Delete the cookies a request to ``url`` would carry (regardless of ``Secure``).

        With ``name`` only the cookies of that name. Returns how many were removed.
        """
        try:
            target = resolve_target(url)
        except ValidationError:
            return 0
        with self._lock:
            return self._delete_where(
                lambda c: _applies(c, target, True) and (name is None or c.name == name)
            )

    def purge_expired(self) -> int:
        """Drop expired cookies from memory; returns how many were removed."""
        with self._lock:
            return self._purge(self._clock())

    # ------------------------------------------------------------------ internals

    def _insert(self, cookie: CookieData, now: datetime, *, keep_created: bool) -> None:
        key = cookie_key(cookie)
        existing = self._items.get(key)
        if _expired(cookie, now):
            if existing is not None:
                self._pop(key)
                self._dirty = True
            return
        stored = cookie.model_copy()
        if keep_created and existing is not None:
            stored.created_at = existing.created_at
        elif stored.created_at is None:
            stored.created_at = now
        self._items[key] = stored  # an existing key keeps its position in the dict
        if existing is None:
            self._domain_counts[stored.domain] += 1
            self._enforce_limits(key, now)
        self._dirty = True

    def _pop(self, key: CookieKey) -> CookieData | None:
        cookie = self._items.pop(key, None)
        if cookie is not None:
            self._domain_counts[cookie.domain] -= 1
            if self._domain_counts[cookie.domain] <= 0:
                del self._domain_counts[cookie.domain]
        return cookie

    def _enforce_limits(self, fresh: CookieKey, now: datetime) -> None:
        """Evict the oldest cookies (never ``fresh``) when a domain or the jar is over its cap."""
        over = self._domain_counts[fresh.domain] > MAX_COOKIES_PER_DOMAIN
        if over or len(self._items) > MAX_COOKIES_TOTAL:
            self._purge(now)  # expired cookies go first
        if self._domain_counts[fresh.domain] > MAX_COOKIES_PER_DOMAIN:
            self._evict_oldest(lambda k: k.domain == fresh.domain, fresh)
        if len(self._items) > MAX_COOKIES_TOTAL:
            self._evict_oldest(lambda _k: True, fresh)

    def _evict_oldest(self, scope: Callable[[CookieKey], bool], fresh: CookieKey) -> None:
        candidates = [(k, c) for k, c in self._items.items() if k != fresh and scope(k)]
        if candidates:
            oldest = min(candidates, key=lambda item: item[1].created_at or _MIN_DATE)[0]
            self._pop(oldest)

    def _delete_where(self, predicate: Callable[[CookieData], bool]) -> int:
        doomed = [k for k, c in self._items.items() if predicate(c)]
        for key in doomed:
            self._pop(key)
        self._dirty = self._dirty or bool(doomed)
        return len(doomed)

    def _purge(self, now: datetime) -> int:
        return self._delete_where(lambda c: _expired(c, now))


def _expired(cookie: CookieData, now: datetime) -> bool:
    return cookie.expires is not None and cookie.expires <= now


def _applies(cookie: CookieData, target: Target, ignore_secure: bool) -> bool:
    return (
        domain_match(target.host, cookie.domain, host_only=cookie.host_only)
        and path_match(target.path, cookie.path)
        and (ignore_secure or target.secure or not cookie.secure)
    )


def _normalized(cookie: CookieData) -> CookieData:
    domain = normalize_domain(cookie.domain)
    if not cookie.name.strip():
        raise ValidationError("Empty cookie name", user_message="The cookie name is empty.")
    if not domain:
        raise ValidationError("Empty cookie domain", user_message="The cookie domain is empty.")
    path = cookie.path if cookie.path.startswith("/") else "/"
    return cookie.model_copy(update={"name": cookie.name.strip(), "domain": domain, "path": path})
