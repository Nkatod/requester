"""CookieJar: RFC 6265 storage and matching, manager API (T-016)."""

import threading
from datetime import UTC, datetime

import pytest
from tests.support.fakes import FakeClock

from requester.core.cookies import (
    MAX_COOKIES_PER_DOMAIN,
    MAX_COOKIES_TOTAL,
    CookieJar,
    CookieKey,
    cookie_key,
)
from requester.core.errors import ValidationError
from requester.core.models import CookieData


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime(2026, 6, 1, 12, 0, tzinfo=UTC))


@pytest.fixture
def jar(clock: FakeClock) -> CookieJar:
    return CookieJar(clock=clock.now)


def set_cookie(jar: CookieJar, url: str, *lines: str) -> list[CookieData]:
    return jar.store_from_response(url, [("Set-Cookie", line) for line in lines])


# ------------------------------------------------------------------ domain


def test_host_only_cookie_is_not_sent_to_subdomains(jar: CookieJar) -> None:
    set_cookie(jar, "http://example.com/", "a=1")
    assert jar.cookie_header_for("http://example.com/") == "a=1"
    assert jar.cookie_header_for("http://www.example.com/") is None
    assert jar.cookie_header_for("http://other.com/") is None


def test_domain_cookie_goes_to_subdomains_but_not_siblings(jar: CookieJar) -> None:
    set_cookie(jar, "http://www.example.com/", "a=1; Domain=example.com")
    for url in ("http://example.com/", "http://www.example.com/", "http://x.y.example.com/"):
        assert jar.cookie_header_for(url) == "a=1"
    assert jar.cookie_header_for("http://notexample.com/") is None
    assert jar.cookie_header_for("http://example.com.evil.test/") is None


def test_foreign_domain_attribute_is_rejected(jar: CookieJar) -> None:
    stored = set_cookie(jar, "http://example.com/", "a=1; Domain=other.com", "b=2; Domain=com")
    assert stored == []
    assert len(jar) == 0


def test_hosts_are_case_insensitive_and_idn(jar: CookieJar) -> None:
    set_cookie(jar, "http://EXAMPLE.com/", "a=1")
    assert jar.cookie_header_for("http://example.COM/") == "a=1"
    set_cookie(jar, "http://münchen.de/", "b=2")
    assert jar.cookie_header_for("http://xn--mnchen-3ya.de/") == "b=2"


def test_ip_hosts_are_exact_only(jar: CookieJar) -> None:
    set_cookie(jar, "http://127.0.0.1:8080/", "a=1")
    set_cookie(jar, "http://[::1]:8080/", "b=2")
    assert jar.cookie_header_for("http://127.0.0.1:9/") == "a=1"
    assert jar.cookie_header_for("http://[::1]/") == "b=2"
    assert jar.cookie_header_for("http://127.0.0.2/") is None


def test_port_is_ignored(jar: CookieJar) -> None:
    set_cookie(jar, "http://localhost:8000/", "a=1")
    assert jar.cookie_header_for("http://localhost:9000/x") == "a=1"


# ------------------------------------------------------------------ path


@pytest.mark.parametrize(
    ("cookie_path", "request_path", "sent"),
    [
        ("/", "/anything", True),
        ("/a", "/a", True),
        ("/a", "/a/", True),
        ("/a", "/a/b", True),
        ("/a", "/ab", False),
        ("/a/", "/a/b", True),
        ("/a/", "/a", False),
        ("/a/b", "/a", False),
        ("/a", "/", False),
    ],
)
def test_path_matching(jar: CookieJar, cookie_path: str, request_path: str, sent: bool) -> None:
    set_cookie(jar, "http://h.test/", f"a=1; Path={cookie_path}")
    assert (jar.cookie_header_for(f"http://h.test{request_path}") is not None) == sent


def test_default_path_from_response_url(jar: CookieJar) -> None:
    set_cookie(jar, "http://h.test/app/login", "a=1")
    assert jar.cookie_header_for("http://h.test/app/other") == "a=1"
    assert jar.cookie_header_for("http://h.test/elsewhere") is None


def test_query_and_fragment_do_not_affect_path(jar: CookieJar) -> None:
    set_cookie(jar, "http://h.test/", "a=1; Path=/a")
    assert jar.cookie_header_for("http://h.test/a?x=/b#/c") == "a=1"


def test_more_specific_path_first_then_older_first(jar: CookieJar, clock: FakeClock) -> None:
    set_cookie(jar, "http://h.test/", "root=1; Path=/")
    clock.advance(1)
    set_cookie(jar, "http://h.test/", "deep=2; Path=/a/b")
    clock.advance(1)
    set_cookie(jar, "http://h.test/", "mid=3; Path=/a", "mid2=4; Path=/a")
    assert jar.cookie_header_for("http://h.test/a/b/c") == "deep=2; mid=3; mid2=4; root=1"


# ------------------------------------------------------------------ secure


def test_secure_cookie_not_sent_over_http(jar: CookieJar) -> None:
    set_cookie(jar, "https://h.test/", "a=1; Secure", "b=2")
    assert jar.cookie_header_for("https://h.test/") == "a=1; b=2"
    assert jar.cookie_header_for("http://h.test/") == "b=2"
    assert jar.cookie_header_for("wss://h.test/") == "a=1; b=2"


def test_secure_cookie_set_over_http_is_stored_but_waits_for_https(jar: CookieJar) -> None:
    set_cookie(jar, "http://h.test/", "a=1; Secure")
    assert jar.cookie_header_for("http://h.test/") is None
    assert jar.cookie_header_for("https://h.test/") == "a=1"


def test_http_only_and_same_site_are_stored_not_enforced(jar: CookieJar) -> None:
    set_cookie(jar, "http://h.test/", "a=1; HttpOnly; SameSite=Strict")
    assert jar.cookie_header_for("http://h.test/") == "a=1"
    (cookie,) = jar.cookies()
    assert cookie.http_only
    assert cookie.same_site == "Strict"


# ------------------------------------------------------------------ expiry


def test_max_age_expiry(jar: CookieJar, clock: FakeClock) -> None:
    set_cookie(jar, "http://h.test/", "a=1; Max-Age=60")
    clock.advance(59)
    assert jar.cookie_header_for("http://h.test/") == "a=1"
    clock.advance(1)
    assert jar.cookie_header_for("http://h.test/") is None
    assert jar.cookies() == []
    assert jar.purge_expired() == 1
    assert len(jar) == 0


def test_expires_attribute(jar: CookieJar, clock: FakeClock) -> None:
    set_cookie(jar, "http://h.test/", "a=1; Expires=Mon, 01 Jun 2026 12:05:00 GMT")
    assert jar.cookie_header_for("http://h.test/") == "a=1"
    clock.advance(301)
    assert jar.cookie_header_for("http://h.test/") is None


def test_session_cookie_has_no_expiry(jar: CookieJar, clock: FakeClock) -> None:
    set_cookie(jar, "http://h.test/", "a=1")
    clock.advance(10**8)
    assert jar.cookie_header_for("http://h.test/") == "a=1"


@pytest.mark.parametrize(
    "deletion", ["a=; Max-Age=0", "a=x; Max-Age=-1", "a=x; Expires=Thu, 01 Jan 1970 00:00:00 GMT"]
)
def test_deletion_removes_the_stored_cookie(jar: CookieJar, deletion: str) -> None:
    set_cookie(jar, "http://h.test/", "a=1", "keep=1")
    stored = set_cookie(jar, "http://h.test/", deletion)
    assert jar.cookie_header_for("http://h.test/") == "keep=1"
    assert len(stored) == 1  # still reported as a cookie of the response
    assert stored[0].expires is not None


def test_deletion_matches_domain_and_path_exactly(jar: CookieJar) -> None:
    set_cookie(jar, "http://h.test/", "a=1; Path=/x", "a=2; Path=/")
    set_cookie(jar, "http://h.test/", "a=; Path=/x; Max-Age=0")
    assert jar.cookie_header_for("http://h.test/x") == "a=2"
    set_cookie(jar, "http://sub.h.test/", "a=; Max-Age=0")  # host-only sub.h.test: other domain
    set_cookie(jar, "http://h.test/", "a=; Path=/zzz; Max-Age=0")  # other path
    assert jar.cookie_header_for("http://h.test/x") == "a=2"
    set_cookie(jar, "http://sub.h.test/", "a=; Domain=h.test; Max-Age=0")  # same identity
    assert jar.cookie_header_for("http://h.test/x") is None


# ------------------------------------------------------------------ replacing


def test_same_identity_replaces_and_keeps_creation_time(jar: CookieJar, clock: FakeClock) -> None:
    set_cookie(jar, "http://h.test/", "a=1", "b=1")
    created = jar.cookies()[0].created_at
    clock.advance(100)
    set_cookie(jar, "http://h.test/", "a=2")
    cookies = jar.cookies()
    assert [(c.name, c.value) for c in cookies] == [("a", "2"), ("b", "1")]
    assert cookies[0].created_at == created


def test_same_name_different_path_or_domain_coexist(jar: CookieJar) -> None:
    set_cookie(jar, "http://a.h.test/", "n=1; Path=/x", "n=2; Path=/", "n=3; Domain=h.test")
    assert len(jar) == 3
    assert jar.cookie_header_for("http://a.h.test/x/y") == "n=1; n=2; n=3"


def test_store_returns_copies_and_ignores_other_headers(jar: CookieJar) -> None:
    stored = jar.store_from_response(
        "http://h.test/",
        [("X-Other", "a=1"), ("set-cookie", "a=1"), ("SET-COOKIE", "b=2"), ("Set-Cookie", "junk")],
    )
    assert [c.name for c in stored] == ["a", "b"]
    stored[0].value = "mutated"
    assert jar.cookie_header_for("http://h.test/") == "a=1; b=2"


def test_redirect_chain_hops(jar: CookieJar) -> None:
    set_cookie(jar, "http://a.test/login", "sid=1")
    assert jar.cookie_header_for("http://a.test/next") == "sid=1"
    set_cookie(jar, "http://a.test/next", "sid=2")
    assert jar.cookie_header_for("http://a.test/final") == "sid=2"


@pytest.mark.parametrize("url", ["", "http://", "://", "http://[bad"])
def test_malformed_urls_are_harmless(jar: CookieJar, url: str) -> None:
    assert jar.store_from_response(url, [("Set-Cookie", "a=1")]) == []
    assert jar.cookie_header_for(url) is None


def test_url_without_scheme_is_http(jar: CookieJar) -> None:
    set_cookie(jar, "h.test/x", "a=1")
    assert jar.cookie_header_for("h.test/x") == "a=1"


def test_user_cookie_header_wins(jar: CookieJar) -> None:
    set_cookie(jar, "http://h.test/", "sid=jar", "theme=dark")
    assert jar.cookie_header_for("http://h.test/", "sid=mine") == "sid=mine; theme=dark"
    assert jar.cookie_header_for("http://nope.test/", "sid=mine") == "sid=mine"


# ------------------------------------------------------------------ manager API


def test_domains_cookies_get(jar: CookieJar) -> None:
    set_cookie(jar, "http://b.test/", "x=1", "y=2")
    set_cookie(jar, "http://a.test/", "z=3")
    assert jar.domains() == ["a.test", "b.test"]
    assert [c.name for c in jar.cookies("B.test")] == ["x", "y"]
    assert [c.name for c in jar.cookies()] == ["x", "y", "z"]
    got = jar.get("z", "a.test")
    assert got is not None
    assert got.value == "3"
    assert jar.get("z", "a.test", "/other") is None


def test_add_from_string_and_edit(jar: CookieJar) -> None:
    added = jar.add_from_string("example.com", "tok=abc; Path=/api; Secure")
    assert added is not None
    assert jar.cookie_header_for("https://example.com/api/v1") == "tok=abc"
    assert jar.cookie_header_for("https://example.com/") is None
    jar.add_from_string("example.com", "tok=new; Path=/api; Secure")
    assert jar.cookie_header_for("https://example.com/api") == "tok=new"
    assert len(jar) == 1


def test_add_from_string_invalid(jar: CookieJar) -> None:
    with pytest.raises(ValidationError):
        jar.add_from_string("example.com", "nonsense")
    assert len(jar) == 0


def test_add_expired_cookie_removes_existing(jar: CookieJar) -> None:
    jar.add_from_string("h.test", "a=1")
    assert jar.add_from_string("h.test", "a=1; Max-Age=0") is None
    assert len(jar) == 0


def test_update_renames_and_keeps_creation_time(jar: CookieJar, clock: FakeClock) -> None:
    jar.add_from_string("h.test", "old=1")
    created = jar.cookies()[0].created_at
    clock.advance(500)
    (cookie,) = jar.cookies()
    edited = cookie.model_copy(update={"name": "new", "path": "/p"})
    jar.update(cookie_key(cookie), edited)
    (only,) = jar.cookies()
    assert (only.name, only.path, only.created_at) == ("new", "/p", created)


def test_update_with_missing_old_inserts(jar: CookieJar) -> None:
    jar.update(CookieKey("ghost", "h.test", "/"), CookieData(name="a", value="1", domain="h.test"))
    assert len(jar) == 1


def test_upsert_validates(jar: CookieJar) -> None:
    with pytest.raises(ValidationError):
        jar.upsert(CookieData(name="", value="1", domain="h.test"))
    with pytest.raises(ValidationError):
        jar.upsert(CookieData(name="a", value="1", domain=""))
    stored = jar.upsert(CookieData(name="a", value="1", domain=" .H.Test ", path="x"))
    assert stored is not None
    assert (stored.domain, stored.path) == ("h.test", "/")


def test_remove_and_clear(jar: CookieJar) -> None:
    set_cookie(jar, "http://a.test/", "x=1", "y=2; Path=/p")
    set_cookie(jar, "http://b.test/", "z=3")
    assert jar.remove("x", "a.test")
    assert not jar.remove("x", "a.test")
    assert jar.remove("y", "A.test", "/p")
    assert jar.clear_domain("a.test") == 0
    set_cookie(jar, "http://a.test/", "q=1")
    assert jar.clear_domain(".A.test") == 1
    assert jar.domains() == ["b.test"]
    assert jar.clear() == 1
    assert jar.domains() == []


def test_remove_matching(jar: CookieJar) -> None:
    set_cookie(jar, "https://h.test/", "a=1; Secure", "b=2", "c=3; Path=/other")
    assert jar.remove_matching("http://h.test/", "a") == 1  # Secure is ignored when deleting
    assert jar.remove_matching("http://h.test/") == 1
    assert [c.name for c in jar.cookies()] == ["c"]
    assert jar.remove_matching("not a url://") == 0


def test_dirty_flag(jar: CookieJar) -> None:
    assert not jar.dirty
    set_cookie(jar, "http://h.test/", "a=1")
    assert jar.dirty


def test_repr_hides_values(jar: CookieJar) -> None:
    set_cookie(jar, "http://h.test/", "session=topsecret")
    assert "topsecret" not in repr(jar)
    assert "1" in repr(jar)


def test_concurrent_use_is_safe(jar: CookieJar) -> None:
    def worker(n: int) -> None:
        for i in range(200):
            set_cookie(jar, "http://h.test/", f"c{n}_{i % 10}={i}")
            jar.cookie_header_for("http://h.test/")
            jar.cookies()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(jar) == 40


# ------------------------------------------------------------------ limits


def test_per_domain_limit_evicts_oldest(jar: CookieJar, clock: FakeClock) -> None:
    for i in range(MAX_COOKIES_PER_DOMAIN + 5):
        set_cookie(jar, "http://h.test/", f"c{i}=1")
        clock.advance(1)
    set_cookie(jar, "http://other.test/", "keep=1")
    names = [c.name for c in jar.cookies("h.test")]
    assert len(names) == MAX_COOKIES_PER_DOMAIN
    assert names[0] == "c5"  # c0..c4 (the oldest) are gone
    assert names[-1] == f"c{MAX_COOKIES_PER_DOMAIN + 4}"
    assert len(jar.cookies("other.test")) == 1
    jar.clear_domain("h.test")
    set_cookie(jar, "http://h.test/", "again=1")  # counters stay consistent after deletions
    assert len(jar.cookies("h.test")) == 1


def test_per_domain_limit_replacing_does_not_evict(jar: CookieJar) -> None:
    for i in range(MAX_COOKIES_PER_DOMAIN):
        set_cookie(jar, "http://h.test/", f"c{i}=1")
    set_cookie(jar, "http://h.test/", "c0=2", "c1=2")
    assert len(jar.cookies("h.test")) == MAX_COOKIES_PER_DOMAIN


def test_expired_cookies_are_evicted_before_live_ones(jar: CookieJar, clock: FakeClock) -> None:
    set_cookie(jar, "http://h.test/", "live=1")
    for i in range(MAX_COOKIES_PER_DOMAIN - 1):
        set_cookie(jar, "http://h.test/", f"short{i}=1; Max-Age=10")
    clock.advance(60)
    set_cookie(jar, "http://h.test/", "new=1")
    assert [c.name for c in jar.cookies("h.test")] == ["live", "new"]


def test_total_limit_evicts_oldest(jar: CookieJar, clock: FakeClock) -> None:
    for i in range(MAX_COOKIES_TOTAL + 10):
        set_cookie(jar, f"http://d{i}.test/", "a=1")
        clock.advance(1)
    assert len(jar) == MAX_COOKIES_TOTAL
    assert jar.cookies("d0.test") == []
    assert jar.cookies("d9.test") == []
    assert len(jar.cookies("d10.test")) == 1
    assert len(jar.cookies(f"d{MAX_COOKIES_TOTAL + 9}.test")) == 1


def test_manager_upsert_respects_limit_and_keeps_the_new_cookie(jar: CookieJar) -> None:
    for i in range(MAX_COOKIES_PER_DOMAIN + 1):
        jar.upsert(CookieData(name=f"c{i}", value="1", domain="h.test"))  # same created_at
    names = [c.name for c in jar.cookies("h.test")]
    assert len(names) == MAX_COOKIES_PER_DOMAIN
    assert f"c{MAX_COOKIES_PER_DOMAIN}" in names


def test_constructor_normalises_and_skips_unusable_entries(clock: FakeClock) -> None:
    jar = CookieJar(
        [
            CookieData(name="a", value="1", domain=".Example.COM", path="x"),
            CookieData(name="", value="1", domain="example.com"),
            CookieData(name="b", value="1", domain=""),
        ],
        clock=clock.now,
    )
    assert [(c.name, c.domain, c.path) for c in jar.cookies()] == [("a", "example.com", "/")]
    assert jar.cookie_header_for("http://example.com/") == "a=1"
    assert not jar.dirty
