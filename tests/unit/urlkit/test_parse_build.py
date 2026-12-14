"""parse/build: tables of URL shapes, ``{{variables}}`` and round-trips (T-010)."""

import random

import pytest

from requester.core.urlkit import QueryItem, UrlParts, build, build_query, parse, parse_query

Q = QueryItem

PARSE_CASES: list[tuple[str, UrlParts]] = [
    # --- plain URLs ---
    ("", UrlParts()),
    ("http://example.com", UrlParts("http", None, "example.com")),
    ("https://example.com/", UrlParts("https", None, "example.com", None, [""])),
    ("https://example.com/a/b", UrlParts("https", None, "example.com", None, ["a", "b"])),
    ("https://example.com/a/b/", UrlParts("https", None, "example.com", None, ["a", "b", ""])),
    ("https://example.com//a", UrlParts("https", None, "example.com", None, ["", "a"])),
    ("http://localhost:8080", UrlParts("http", None, "localhost", "8080")),
    ("http://localhost:8080/x", UrlParts("http", None, "localhost", "8080", ["x"])),
    ("http://localhost:/x", UrlParts("http", None, "localhost", "", ["x"])),
    (
        "http://127.0.0.1:3000/a?b=1",
        UrlParts("http", None, "127.0.0.1", "3000", ["a"], [Q("b", "1")]),
    ),
    # --- no scheme ---
    ("localhost:8080/x", UrlParts(None, None, "localhost", "8080", ["x"])),
    ("example.com/a", UrlParts(None, None, "example.com", None, ["a"])),
    ("example.com", UrlParts(None, None, "example.com")),
    ("/only/path", UrlParts(None, None, "", None, ["only", "path"])),
    ("?a=1", UrlParts(None, None, "", None, [], [Q("a", "1")])),
    ("#top", UrlParts(None, None, "", None, [], None, "top")),
    # --- user info ---
    ("http://user:pw@host/p", UrlParts("http", "user:pw", "host", None, ["p"])),
    ("http://user@host:81", UrlParts("http", "user", "host", "81")),
    ("http://u:p@ss@host", UrlParts("http", "u:p@ss", "host")),
    ("http://@host", UrlParts("http", "", "host")),
    # --- IPv6 ---
    ("http://[::1]/x", UrlParts("http", None, "[::1]", None, ["x"])),
    ("http://[::1]:8080/x", UrlParts("http", None, "[::1]", "8080", ["x"])),
    ("http://[2001:db8::1]:80", UrlParts("http", None, "[2001:db8::1]", "80")),
    ("[::1]:9000", UrlParts(None, None, "[::1]", "9000")),
    # --- query shapes ---
    ("http://h?a", UrlParts("http", None, "h", None, [], [Q("a", None)])),
    ("http://h?a=", UrlParts("http", None, "h", None, [], [Q("a", "")])),
    ("http://h?=b", UrlParts("http", None, "h", None, [], [Q("", "b")])),
    ("http://h?=", UrlParts("http", None, "h", None, [], [Q("", "")])),
    ("http://h?", UrlParts("http", None, "h", None, [], [Q("", None)])),
    (
        "http://h?a=1&&b=2",
        UrlParts("http", None, "h", None, [], [Q("a", "1"), Q("", None), Q("b", "2")]),
    ),
    ("http://h?a=1&", UrlParts("http", None, "h", None, [], [Q("a", "1"), Q("", None)])),
    ("http://h?&&", UrlParts("http", None, "h", None, [], [Q("", None)] * 3)),
    ("http://h?a=b=c", UrlParts("http", None, "h", None, [], [Q("a", "b=c")])),
    (
        "http://h?a=1&a=2&a",
        UrlParts("http", None, "h", None, [], [Q("a", "1"), Q("a", "2"), Q("a", None)]),
    ),
    ("http://h?q=a+b", UrlParts("http", None, "h", None, [], [Q("q", "a+b")])),
    ("http://h?a=1?b=2", UrlParts("http", None, "h", None, [], [Q("a", "1?b=2")])),
    ("http://h/p?x=/y", UrlParts("http", None, "h", None, ["p"], [Q("x", "/y")])),
    # --- fragment ---
    ("http://h#frag", UrlParts("http", None, "h", None, [], None, "frag")),
    ("http://h#", UrlParts("http", None, "h", None, [], None, "")),
    ("http://h/p?a=1#f", UrlParts("http", None, "h", None, ["p"], [Q("a", "1")], "f")),
    ("http://h/p#f?a=1", UrlParts("http", None, "h", None, ["p"], None, "f?a=1")),
    ("http://h/p#a#b", UrlParts("http", None, "h", None, ["p"], None, "a#b")),
    # --- unicode (kept as typed) ---
    (
        "http://h/путь/é?ключ=значение",
        UrlParts("http", None, "h", None, ["путь", "é"], [Q("ключ", "значение")]),
    ),
    ("https://münchen.de/ü", UrlParts("https", None, "münchen.de", None, ["ü"])),
    # --- variables ---
    ("{{baseUrl}}", UrlParts(None, None, "{{baseUrl}}")),
    ("{{baseUrl}}/users", UrlParts(None, None, "{{baseUrl}}", None, ["users"])),
    (
        "{{baseUrl}}/users/:id?a=1",
        UrlParts(None, None, "{{baseUrl}}", None, ["users", ":id"], [Q("a", "1")]),
    ),
    (
        "{{scheme}}://{{host}}:{{port}}/x",
        UrlParts("{{scheme}}", None, "{{host}}", "{{port}}", ["x"]),
    ),
    ("https://{{host}}:8080/x", UrlParts("https", None, "{{host}}", "8080", ["x"])),
    ("{{host}}:8080", UrlParts(None, None, "{{host}}", "8080")),
    ("http://{{user}}:{{pass}}@h", UrlParts("http", "{{user}}:{{pass}}", "h")),
    ("http://h/{{a/b}}/c", UrlParts("http", None, "h", None, ["{{a/b}}", "c"])),
    ("http://h/{{a?b#c}}", UrlParts("http", None, "h", None, ["{{a?b#c}}"])),
    (
        "http://h?k={{v?x&y=z}}&n=1",
        UrlParts("http", None, "h", None, [], [Q("k", "{{v?x&y=z}}"), Q("n", "1")]),
    ),
    ("http://h?{{k=v}}", UrlParts("http", None, "h", None, [], [Q("{{k=v}}", None)])),
    ("http://h?{{k}}={{v}}", UrlParts("http", None, "h", None, [], [Q("{{k}}", "{{v}}")])),
    ("http://h#{{frag}}", UrlParts("http", None, "h", None, [], None, "{{frag}}")),
    ("http://h?a=1#{{x#y}}", UrlParts("http", None, "h", None, [], [Q("a", "1")], "{{x#y}}")),
    (
        "{{base}}/redirect?u=http://x.com/y",
        UrlParts(None, None, "{{base}}", None, ["redirect"], [Q("u", "http://x.com/y")]),
    ),
    ("{{x://y}}/z", UrlParts(None, None, "{{x://y}}", None, ["z"])),
    ("http://h/{{ spaced name }}", UrlParts("http", None, "h", None, ["{{ spaced name }}"])),
    ("http://h/{{$randomInt}}", UrlParts("http", None, "h", None, ["{{$randomInt}}"])),
    # --- ports vs path variables ---
    ("http://h:8080/:id", UrlParts("http", None, "h", "8080", [":id"])),
    ("http://h/:8080", UrlParts("http", None, "h", None, [":8080"])),
    ("http://h:abc/x", UrlParts("http", None, "h:abc", None, ["x"])),
    ("a:b:c/x", UrlParts(None, None, "a:b:c", None, ["x"])),
    # --- malformed input still parses ---
    ("{{unclosed/x", UrlParts(None, None, "{{unclosed", None, ["x"])),
    ("http://h/{a}/b", UrlParts("http", None, "h", None, ["{a}", "b"])),
    ("://h", UrlParts(None, None, "", "", ["", "h"])),
    ("http:///p", UrlParts("http", None, "", None, ["p"])),
    ("[::1", UrlParts(None, None, "[::1")),
]


@pytest.mark.parametrize(
    ("raw", "expected"), PARSE_CASES, ids=[c[0] or "<empty>" for c in PARSE_CASES]
)
def test_parse(raw: str, expected: UrlParts) -> None:
    assert parse(raw) == expected


@pytest.mark.parametrize(("raw", "_"), PARSE_CASES, ids=[c[0] or "<empty>" for c in PARSE_CASES])
def test_build_inverts_parse(raw: str, _: UrlParts) -> None:
    assert build(parse(raw)) == raw


def test_build_from_parts() -> None:
    parts = UrlParts("https", "u:p", "h", "1", ["a", "b"], [Q("x", None), Q("y", "")], "f")
    assert build(parts) == "https://u:p@h:1/a/b?x&y=#f"


def test_path_property() -> None:
    assert parse("http://h").path == ""
    assert parse("http://h/").path == "/"
    assert parse("http://h/a/b/").path == "/a/b/"


@pytest.mark.parametrize(
    ("query", "items"),
    [
        ("", [Q("", None)]),
        ("a", [Q("a", None)]),
        ("a=", [Q("a", "")]),
        ("a=1&b=2", [Q("a", "1"), Q("b", "2")]),
        ("{{x&y}}=1", [Q("{{x&y}}", "1")]),
    ],
)
def test_parse_and_build_query(query: str, items: list[QueryItem]) -> None:
    assert parse_query(query) == items
    assert build_query(items) == query


def test_pairs_are_plain_tuples() -> None:
    assert parse("http://h?a=1").query == [("a", "1")]


# --- round-trip on arbitrary text -------------------------------------------------------------

_ALPHABET = [
    "{{",
    "}}",
    "{",
    "}",
    "?",
    "&",
    "=",
    "#",
    ":",
    "/",
    "@",
    "[",
    "]",
    "%",
    "+",
    " ",
    "a",
    "b",
    "1",
    "é",
    "://",
]


def test_roundtrip_random_strings() -> None:
    rng = random.Random(20261214)
    for _ in range(3000):
        raw = "".join(rng.choice(_ALPHABET) for _ in range(rng.randint(0, 14)))
        assert build(parse(raw)) == raw, raw


def test_variable_content_never_splits() -> None:
    """Replacing a variable's contents with arbitrary delimiters keeps the structure."""
    rng = random.Random(7)
    delims = list("?&=#:/@[]% .")
    for _ in range(300):
        inner = "".join(rng.choice(delims) for _ in range(rng.randint(0, 6)))
        var = "{{" + inner + "}}"
        template = "http://USER:PASS@HOST:8080/SEG/p?KEY=VAL&k2#FRAG"
        subst = {
            "USER": var,
            "PASS": var,
            "HOST": var,
            "SEG": var,
            "KEY": var,
            "VAL": var,
            "FRAG": var,
        }
        raw = template
        for name, value in subst.items():
            raw = raw.replace(name, value)
        parts = parse(raw)
        assert parts == UrlParts(
            "http", f"{var}:{var}", var, "8080", [var, "p"], [Q(var, var), Q("k2", None)], var
        )
