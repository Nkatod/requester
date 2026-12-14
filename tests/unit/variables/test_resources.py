"""The word lists in resources/dynamic are well-formed (T-011)."""

import json
from importlib import resources

import pytest

from requester.core.variables import _dictionaries as d


def _files() -> list[str]:
    root = resources.files("requester").joinpath("resources", "dynamic")
    return sorted(p.name for p in root.iterdir() if p.name.endswith(".json"))


def test_files_are_present() -> None:
    assert {"names.json", "words.json", "lorem.json", "places.json", "tech.json"} <= set(_files())


@pytest.mark.parametrize("file", _files())
def test_every_list_is_non_empty_and_clean(file: str) -> None:
    text = resources.files("requester").joinpath("resources", "dynamic", file).read_text("utf-8")
    data = json.loads(text)
    assert data
    for key in data:
        values = data[key]
        assert values, f"{file}:{key} is empty"
        flat = [s for item in values for s in ([item] if isinstance(item, str) else item)]
        assert all(isinstance(s, str) and s.strip() == s and s for s in flat), f"{file}:{key}"
        assert len(set(map(str, values))) == len(values), f"duplicates in {file}:{key}"


def test_names_are_ascii_so_emails_are_valid() -> None:
    for key in ("first_names", "last_names"):
        assert all(n.isascii() and n.isalpha() for n in d.strings("names.json", key))


def test_loader_rejects_wrong_shape() -> None:
    with pytest.raises(KeyError):
        d.strings("names.json", "missing")
    with pytest.raises(ValueError):
        d.strings("places.json", "countries")
    with pytest.raises(ValueError):
        d.pairs("names.json", "first_names")
