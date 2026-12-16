"""File names ``<slug>--<short id>.json``."""

import pytest

from requester.core.storage.naming import candidate_names, slugify


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Petstore API", "petstore-api"),
        ("  Hello,   World!  ", "hello-world"),
        ("a/b\\c:d*e?f", "a-b-c-d-e-f"),
        ("Мои запросы", "мои-запросы"),
        ("", "untitled"),
        ("***", "untitled"),
        ("snake_case_name", "snake-case-name"),
        ("CON", "con"),
    ],
)
def test_slugify(name: str, slug: str) -> None:
    assert slugify(name) == slug


def test_slugify_is_limited_and_has_no_trailing_dash() -> None:
    slug = slugify("word " * 40)
    assert len(slug) <= 50
    assert not slug.endswith("-")


def test_candidates_start_with_8_char_short_id_and_grow() -> None:
    entity_id = "3f2a9c1e-5b7d-4c1a-9a51-0d7f3e2b8c10"
    names = list(candidate_names("Petstore API", entity_id))
    assert names[0] == "petstore-api--3f2a9c1e.json"
    assert names[1] == "petstore-api--3f2a9c1e5b7d.json"
    assert len(names) == len(set(names))
    assert names[-1] == "petstore-api--3f2a9c1e5b7d4c1a9a510d7f3e2b8c10.json"


def test_candidates_for_odd_ids() -> None:
    assert list(candidate_names("x", "ab")) == ["x--ab.json"]
    assert list(candidate_names("x", "---")) == ["x--0.json"]
