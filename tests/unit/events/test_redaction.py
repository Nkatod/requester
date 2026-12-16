"""Masking of secrets (docs/ARCHITECTURE.md section 9)."""

import pytest

from requester.core.events import MASK, is_sensitive_header, redact_headers, redact_url


@pytest.mark.parametrize(
    "name",
    ["Authorization", "authorization", "PROXY-AUTHORIZATION", "Cookie", "Set-Cookie", " cookie "],
)
def test_sensitive_headers(name: str) -> None:
    assert is_sensitive_header(name)


@pytest.mark.parametrize("name", ["Content-Type", "X-Request-Id", "Accept"])
def test_plain_headers(name: str) -> None:
    assert not is_sensitive_header(name)


def test_redact_headers_keeps_order_names_and_duplicates() -> None:
    src = [
        ("Accept", "*/*"),
        ("Authorization", "Bearer s3cret"),
        ("Set-Cookie", "a=1"),
        ("set-cookie", "b=2"),
        ("Cookie", "sid=zzz"),
    ]
    assert redact_headers(src) == [
        ("Accept", "*/*"),
        ("Authorization", MASK),
        ("Set-Cookie", MASK),
        ("set-cookie", MASK),
        ("Cookie", MASK),
    ]
    assert src[1][1] == "Bearer s3cret"  # the source is not changed


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://h/p?a=1", "https://h/p?a=1"),
        ("https://h/p", "https://h/p"),
        ("https://h/p?token=abc&a=1", f"https://h/p?token={MASK}&a=1"),
        ("https://h/p?a=1&ACCESS_TOKEN=abc", f"https://h/p?a=1&ACCESS_TOKEN={MASK}"),
        (
            "https://h/p?client_secret=x&password=y",
            f"https://h/p?client_secret={MASK}&password={MASK}",
        ),
        ("https://h/p?token=abc#frag", f"https://h/p?token={MASK}#frag"),
        ("https://h/p?tok%65n=abc", f"https://h/p?tok%65n={MASK}"),
        ("https://h/p?token", "https://h/p?token"),
        ("{{base}}/x?token={{t}}&q=1", f"{{{{base}}}}/x?token={MASK}&q=1"),
        ("https://user:pw@h/p", f"https://user:{MASK}@h/p"),
        ("https://user@h/p", "https://user@h/p"),
    ],
)
def test_redact_url(url: str, expected: str) -> None:
    assert redact_url(url) == expected
