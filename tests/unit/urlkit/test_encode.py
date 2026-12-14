"""encode / ensure_scheme / to_ascii_host (T-010)."""

import pytest

from requester.core.urlkit import encode, ensure_scheme, parse, to_ascii_host

ENCODE_CASES = [
    # nothing to do
    ("http://h/a/b?x=1&y=2#f", "http://h/a/b?x=1&y=2#f"),
    ("", ""),
    # spaces and quotes
    ("http://h/a b", "http://h/a%20b"),
    ("http://h/a?q=hello world", "http://h/a?q=hello%20world"),
    ('http://h/a?q=a"b', "http://h/a?q=a%22b"),
    ("http://h/<x>", "http://h/%3Cx%3E"),
    ("http://h/a`b", "http://h/a%60b"),
    ("http://h/a{b}", "http://h/a%7Bb%7D"),
    ("http://h/a#f g", "http://h/a#f%20g"),
    ('http://h/a#f<>"`', "http://h/a#f%3C%3E%22%60"),
    ("http://h/a?q='x'", "http://h/a?q=%27x%27"),
    # already encoded stays
    ("http://h/a%20b?q=a%2Fb", "http://h/a%20b?q=a%2Fb"),
    ("http://h/%e4%bd%a0", "http://h/%e4%bd%a0"),
    # lone percent
    ("http://h/100%", "http://h/100%25"),
    ("http://h/a%zz", "http://h/a%25zz"),
    ("http://h/a?q=5%&r=%4", "http://h/a?q=5%25&r=%254"),
    # plus is not touched
    ("http://h/a+b?q=1+2", "http://h/a+b?q=1+2"),
    # unicode as utf-8
    ("http://h/путь", "http://h/%D0%BF%D1%83%D1%82%D1%8C"),
    ("http://h/a?k=é&é=1", "http://h/a?k=%C3%A9&%C3%A9=1"),
    ("http://h/a#é", "http://h/a#%C3%A9"),
    ("http://h/😀", "http://h/%F0%9F%98%80"),
    # query structure is preserved
    ("http://h?a", "http://h?a"),
    ("http://h?a=", "http://h?a="),
    ("http://h?=b", "http://h?=b"),
    ("http://h?a=1&&b", "http://h?a=1&&b"),
    ("http://h?a=b=c", "http://h?a=b=c"),
    ("http://h?a b=c d", "http://h?a%20b=c%20d"),
    ("http://h?", "http://h?"),
    # variables are never encoded
    ("{{baseUrl}}/a b/{{x y}}", "{{baseUrl}}/a%20b/{{x y}}"),
    ("http://h/{{a/b?c d}}", "http://h/{{a/b?c d}}"),
    ("http://h?k={{v w}}&x=y z", "http://h?k={{v w}}&x=y%20z"),
    ("http://h/{{ü}}/ü", "http://h/{{ü}}/%C3%BC"),
    ("http://h#{{a b}}", "http://h#{{a b}}"),
    ("{{h}}:{{p}}/x", "{{h}}:{{p}}/x"),
    ("http://h/{x}", "http://h/%7Bx%7D"),
    ("http://h/{{unclosed", "http://h/%7B%7Bunclosed"),
    # path variables stay recognisable
    ("http://h/users/:id/x y", "http://h/users/:id/x%20y"),
    # user info
    ("http://us er:p@ss@h/x", "http://us%20er:p%40ss@h/x"),
    ("http://{{u}}:{{p}}@h", "http://{{u}}:{{p}}@h"),
    # IDN host and IPv6
    ("https://münchen.de/ü", "https://xn--mnchen-3ya.de/%C3%BC"),
    ("http://[::1]:8080/a b", "http://[::1]:8080/a%20b"),
    ("http://127.0.0.1:80/", "http://127.0.0.1:80/"),
    # no scheme: parts are still recognised
    ("localhost:8080/a b", "localhost:8080/a%20b"),
]


@pytest.mark.parametrize(
    ("raw", "expected"), ENCODE_CASES, ids=[c[0] or "<empty>" for c in ENCODE_CASES]
)
def test_encode_auto(raw: str, expected: str) -> None:
    assert encode(raw) == expected
    assert encode(raw, "auto") == expected


@pytest.mark.parametrize(
    ("raw", "expected"), ENCODE_CASES, ids=[c[0] or "<empty>" for c in ENCODE_CASES]
)
def test_encode_is_idempotent(raw: str, expected: str) -> None:
    assert encode(expected) == expected


@pytest.mark.parametrize(
    "raw",
    ["http://h/a b?q=é#f g", "http://h/%zz", "http://münchen.de/{x}", "", "{{a b}}/ü"],
)
def test_encode_none_returns_as_is(raw: str) -> None:
    assert encode(raw, "none") == raw


def test_encode_keeps_structure() -> None:
    before = parse("http://h/a b?x=1 2&y#f g")
    after = parse(encode("http://h/a b?x=1 2&y#f g"))
    assert len(after.path_segments) == len(before.path_segments)
    assert after.query is not None and before.query is not None
    assert [v is None for _, v in after.query] == [v is None for _, v in before.query]


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("example.com", "example.com"),
        ("münchen.de", "xn--mnchen-3ya.de"),
        ("пример.рф", "xn--e1afmkfd.xn--p1ai"),
        ("sub.bücher.example", "sub.xn--bcher-kva.example"),
        ("{{h}}.münchen.de", "{{h}}.xn--mnchen-3ya.de"),
        ("mün{{x}}.de", "mün{{x}}.de"),
        ("[::1]", "[::1]"),
        ("", ""),
    ],
)
def test_to_ascii_host(host: str, expected: str) -> None:
    assert to_ascii_host(host) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("example.com", "http://example.com"),
        ("localhost:8080/x", "http://localhost:8080/x"),
        ("  example.com/x  ", "http://example.com/x"),
        ("https://example.com", "https://example.com"),
        ("http://a", "http://a"),
        ("{{scheme}}://h", "{{scheme}}://h"),
        ("{{baseUrl}}/x", "http://{{baseUrl}}/x"),
        ("", ""),
        ("   ", ""),
        ("[::1]:80", "http://[::1]:80"),
        ("/just/path", "http:///just/path"),
    ],
)
def test_ensure_scheme(raw: str, expected: str) -> None:
    assert ensure_scheme(raw) == expected


def test_ensure_scheme_custom_default() -> None:
    assert ensure_scheme("h/x", "https") == "https://h/x"
