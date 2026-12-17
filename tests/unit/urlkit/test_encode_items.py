"""Component encoders used for structured URL pieces (query rows, path variable values)."""

import pytest

from requester.core.urlkit import (
    encode,
    encode_path_segment,
    encode_query_key,
    encode_query_value,
    encode_variants,
    parse,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("plain", "plain"),
        ("a b", "a%20b"),
        ("x#y", "x%23y"),
        ("a&b=c", "a%26b=c"),
        ("a/b?c", "a/b?c"),
        ("100% sure", "100%25%20sure"),
        ("keep%20this", "keep%20this"),
        ("a+b", "a+b"),
        ("é😀", "%C3%A9%F0%9F%98%80"),
        ("{{var}} x", "{{var}}%20x"),
    ],
)
def test_encode_query_value(text: str, expected: str) -> None:
    assert encode_query_value(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a=b", "a%3Db"),
        ("a&b", "a%26b"),
        ("k#", "k%23"),
        ("k y", "k%20y"),
        ("ключ", "%D0%BA%D0%BB%D1%8E%D1%87"),
    ],
)
def test_encode_query_key(text: str, expected: str) -> None:
    assert encode_query_key(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a/b", "a%2Fb"),
        ("a?b=1#c", "a%3Fb=1%23c"),
        ("pv id", "pv%20id"),
        ("100%", "100%25"),
        ("a%2Fb", "a%2Fb"),
        ("{{v}}/x", "{{v}}%2Fx"),
    ],
)
def test_encode_path_segment(text: str, expected: str) -> None:
    assert encode_path_segment(text) == expected


@pytest.mark.parametrize(
    "encoder", [encode_query_key, encode_query_value, encode_path_segment], ids=str
)
@pytest.mark.parametrize("text", ["a b/c", "p@ss word", "100% sure/ok", "tok/en+x==é", "x#y&z=1?"])
def test_encoders_are_idempotent_and_survive_whole_url_encoding(encoder, text: str) -> None:  # type: ignore[no-untyped-def]
    once = encoder(text)
    assert encoder(once) == once
    assert encode(f"http://h/{once}") == f"http://h/{once}"


def test_encoded_pieces_do_not_change_url_structure() -> None:
    value = encode_query_value("x#y&z=1 ?/")
    parts = parse(f"http://h/p?k={value}&z=2")
    assert parts.fragment is None
    assert [(i.key, i.value) for i in parts.query or []][1] == ("z", "2")
    assert len(parts.query or []) == 2


def test_encode_variants_cover_every_context() -> None:
    forms = encode_variants("p@ss word/x")
    assert "p%40ss%20word%2Fx" in forms  # user info
    assert "p@ss%20word%2Fx" in forms  # path segment
    assert "p@ss%20word/x" in forms  # path / query value
    assert "p@ss word/x" not in forms  # the plain text is not a variant


def test_encode_variants_of_plain_text_is_empty() -> None:
    assert encode_variants("plain") == []
