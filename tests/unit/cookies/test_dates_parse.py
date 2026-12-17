"""Cookie date parsing and Set-Cookie / cookie-string parsing (T-016)."""

from datetime import UTC, datetime, timedelta

import pytest

from requester.core.cookies import (
    merge_cookie_headers,
    parse_cookie_header,
    parse_cookie_string,
    parse_set_cookie,
    to_cookie_string,
)
from requester.core.cookies._dates import format_cookie_date, parse_cookie_date
from requester.core.errors import ValidationError

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Wed, 09 Jun 2027 10:18:14 GMT", datetime(2027, 6, 9, 10, 18, 14, tzinfo=UTC)),
        ("Wednesday, 09-Jun-27 10:18:14 GMT", datetime(2027, 6, 9, 10, 18, 14, tzinfo=UTC)),
        ("Wed Jun  9 10:18:14 2027", datetime(2027, 6, 9, 10, 18, 14, tzinfo=UTC)),
        ("09 jun 1999 1:2:3", datetime(1999, 6, 9, 1, 2, 3, tzinfo=UTC)),  # 2-digit/1-digit forms
        ("1 Jan 70 00:00:00", datetime(1970, 1, 1, tzinfo=UTC)),
        ("1 Jan 69 00:00:00", datetime(2069, 1, 1, tzinfo=UTC)),
    ],
)
def test_parse_cookie_date_ok(text: str, expected: datetime) -> None:
    assert parse_cookie_date(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "tomorrow",
        "Wed, 09 Jun 2027",  # no time
        "Wed, 32 Jun 2027 10:18:14 GMT",
        "Wed, 30 Feb 2027 10:18:14 GMT",
        "Wed, 09 Jun 2027 24:00:00 GMT",
        "Wed, 09 Jun 1600 10:18:14 GMT",
        "Wed, 09 Foo 2027 10:18:14 GMT",
    ],
)
def test_parse_cookie_date_invalid(text: str) -> None:
    assert parse_cookie_date(text) is None


def test_format_cookie_date_roundtrip() -> None:
    text = format_cookie_date(datetime(2027, 1, 1, tzinfo=UTC))
    assert text == "Fri, 01 Jan 2027 00:00:00 GMT"
    assert parse_cookie_date(text) == datetime(2027, 1, 1, tzinfo=UTC)


def test_set_cookie_basic_defaults() -> None:
    c = parse_set_cookie("sid=abc", "example.com", "/a/b/c", NOW)
    assert c is not None
    assert (c.name, c.value, c.domain, c.host_only) == ("sid", "abc", "example.com", True)
    assert c.path == "/a/b"  # default-path
    assert c.expires is None
    assert not c.secure
    assert not c.http_only
    assert c.same_site is None
    assert c.created_at == NOW


@pytest.mark.parametrize(
    ("request_path", "expected"),
    [("", "/"), ("/", "/"), ("/a", "/"), ("/a/", "/a"), ("/a/b", "/a"), ("x/y", "/")],
)
def test_default_path(request_path: str, expected: str) -> None:
    c = parse_set_cookie("a=1", "h.test", request_path, NOW)
    assert c is not None
    assert c.path == expected


def test_set_cookie_all_attributes() -> None:
    header = (
        "sid=abc; Domain=.Example.COM; Path=/x; Expires=Fri, 01 Jan 2027 00:00:00 GMT; "
        "Secure; HttpOnly; SameSite=strict; Priority=High"
    )
    c = parse_set_cookie(header, "www.example.com", "/", NOW)
    assert c is not None
    assert (c.domain, c.host_only, c.path) == ("example.com", False, "/x")
    assert c.expires == datetime(2027, 1, 1, tzinfo=UTC)
    assert c.secure
    assert c.http_only
    assert c.same_site == "Strict"


def test_set_cookie_value_keeps_equals_quotes_and_spaces_trimmed() -> None:
    c = parse_set_cookie('  tok = "a=b=c"  ; Path=/', "h.test", "/", NOW)
    assert c is not None
    assert (c.name, c.value) == ("tok", '"a=b=c"')


def test_set_cookie_empty_value_is_allowed() -> None:
    c = parse_set_cookie("a=", "h.test", "/", NOW)
    assert c is not None
    assert c.value == ""


@pytest.mark.parametrize(
    "header",
    ["", "novalue", "=v", "  =v; Path=/", "a=b\x00c", "a=" + "x" * 5000],
)
def test_set_cookie_ignored(header: str) -> None:
    assert parse_set_cookie(header, "h.test", "/", NOW) is None


def test_max_age_wins_over_expires_in_any_order() -> None:
    far = "Expires=Fri, 01 Jan 2100 00:00:00 GMT"
    for header in (f"a=1; Max-Age=60; {far}", f"a=1; {far}; Max-Age=60"):
        c = parse_set_cookie(header, "h.test", "/", NOW)
        assert c is not None
        assert c.expires == NOW + timedelta(seconds=60)


@pytest.mark.parametrize("age", ["0", "-5"])
def test_max_age_non_positive_expires_in_the_past(age: str) -> None:
    c = parse_set_cookie(f"a=1; Max-Age={age}", "h.test", "/", NOW)
    assert c is not None
    assert c.expires is not None
    assert c.expires < NOW


def test_max_age_invalid_is_ignored_and_huge_is_clamped() -> None:
    c = parse_set_cookie("a=1; Max-Age=abc", "h.test", "/", NOW)
    assert c is not None
    assert c.expires is None
    huge = parse_set_cookie(f"a=1; Max-Age={10**18}", "h.test", "/", NOW)
    assert huge is not None
    assert huge.expires is not None
    assert huge.expires.year == 9999


def test_invalid_expires_makes_session_cookie() -> None:
    c = parse_set_cookie("a=1; Expires=soon", "h.test", "/", NOW)
    assert c is not None
    assert c.expires is None


def test_path_without_slash_falls_back_to_default() -> None:
    c = parse_set_cookie("a=1; Path=foo", "h.test", "/dir/page", NOW)
    assert c is not None
    assert c.path == "/dir"


@pytest.mark.parametrize(("value", "expected"), [("Lax", "Lax"), ("NONE", "None"), ("bogus", None)])
def test_same_site_values(value: str, expected: str | None) -> None:
    c = parse_set_cookie(f"a=1; SameSite={value}", "h.test", "/", NOW)
    assert c is not None
    assert c.same_site == expected


@pytest.mark.parametrize(
    ("host", "domain", "ok"),
    [
        ("www.example.com", "example.com", True),
        ("example.com", "example.com", True),
        ("a.b.example.com", "b.example.com", True),
        ("example.com", "www.example.com", False),  # parent cannot set for child
        ("example.com", "other.com", False),
        ("notexample.com", "example.com", False),  # no label boundary
        ("www.example.com", "com", False),  # public suffix
        ("www.example.co.uk", "co.uk", False),
        ("www.example.co.uk", "example.co.uk", True),
        ("10.0.0.1", "0.0.1", False),  # IP: exact only
    ],
)
def test_domain_attribute_validation(host: str, domain: str, ok: bool) -> None:
    c = parse_set_cookie(f"a=1; Domain={domain}", host, "/", NOW)
    assert (c is not None) == ok


def test_domain_equal_to_host_public_suffix_becomes_host_only() -> None:
    c = parse_set_cookie("a=1; Domain=localhost", "localhost", "/", NOW)
    assert c is not None
    assert (c.domain, c.host_only) == ("localhost", True)
    ip = parse_set_cookie("a=1; Domain=10.0.0.1", "10.0.0.1", "/", NOW)
    assert ip is not None
    assert ip.host_only


# ------------------------------------------------------------------ manager string


def test_cookie_string_host_only_by_default() -> None:
    c = parse_cookie_string("a=1; Path=/api; Secure", "Example.com", NOW)
    assert (c.name, c.domain, c.host_only, c.path, c.secure) == (
        "a",
        "example.com",
        True,
        "/api",
        True,
    )


def test_cookie_string_default_path_is_root() -> None:
    assert parse_cookie_string("a=1", "example.com", NOW).path == "/"


def test_cookie_string_with_domain_attribute_is_suffix_cookie() -> None:
    c = parse_cookie_string("a=1; Domain=example.com", "api.example.com", NOW)
    assert (c.domain, c.host_only) == ("example.com", False)


@pytest.mark.parametrize(
    ("text", "domain"),
    [("novalue", "example.com"), ("=x", "example.com"), ("a=1; Domain=other.com", "example.com")],
)
def test_cookie_string_invalid_raises_without_leaking_value(text: str, domain: str) -> None:
    with pytest.raises(ValidationError) as info:
        parse_cookie_string(text + "; secret=hunter2", domain, NOW)
    assert "hunter2" not in str(info.value)
    assert "hunter2" not in info.value.user_message
    assert info.value.user_message


def test_cookie_string_empty_domain() -> None:
    with pytest.raises(ValidationError):
        parse_cookie_string("a=1", "  ", NOW)


@pytest.mark.parametrize(
    "line",
    [
        "a=1",
        "a=1; Path=/x; Secure; HttpOnly; SameSite=Lax",
        "a=1; Domain=example.com; Expires=Fri, 01 Jan 2027 00:00:00 GMT",
        "a=; SameSite=None; Secure",
    ],
)
def test_cookie_string_roundtrip(line: str) -> None:
    first = parse_cookie_string(line, "example.com", NOW)
    again = parse_cookie_string(to_cookie_string(first), first.domain, NOW)
    assert again == first


# ------------------------------------------------------------------ Cookie header


def test_parse_cookie_header() -> None:
    assert parse_cookie_header("a=1; b = 2 ;c=x=y;;noeq; =v") == [
        ("a", "1"),
        ("b", "2"),
        ("c", "x=y"),
    ]


def test_merge_user_values_win_and_order() -> None:
    assert (
        merge_cookie_headers("sid=mine; x=1", "sid=jar; theme=dark") == "sid=mine; x=1; theme=dark"
    )


@pytest.mark.parametrize(
    ("user", "jar", "expected"),
    [
        (None, None, None),
        ("", "", None),
        ("a=1", None, "a=1"),
        (None, "b=2", "b=2"),
        ("junk", "b=2", "b=2"),
    ],
)
def test_merge_edges(user: str | None, jar: str | None, expected: str | None) -> None:
    assert merge_cookie_headers(user, jar) == expected
