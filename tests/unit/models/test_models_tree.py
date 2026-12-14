"""Tree traversal helpers."""

from requester.core.models import (
    Collection,
    find_item,
    iter_items,
    new_collection,
    new_folder,
    new_request,
    path_names,
)


def build() -> tuple[Collection, dict[str, str]]:
    c = new_collection("API")
    top = new_request("top")
    a = new_folder("a")
    b = new_folder("b")
    deep = new_request("deep")
    sibling = new_request("sibling")
    b.items.append(deep)
    a.items.extend([b, sibling])
    c.items.extend([top, a])
    ids = {x.name: x.id for x in (top, a, b, deep, sibling)}
    return c, ids


def test_iter_items_depth_first_parents_first() -> None:
    c, _ = build()
    assert [i.name for i in iter_items(c)] == ["top", "a", "b", "deep", "sibling"]


def test_iter_items_on_folder_and_empty() -> None:
    c, ids = build()
    found = find_item(c, ids["a"])
    assert found is not None
    folder, _ = found
    assert [i.name for i in iter_items(new_collection("x"))] == []
    assert [i.name for i in iter_items(folder)] == ["b", "deep", "sibling"]


def test_find_item_returns_parent_chain() -> None:
    c, ids = build()
    top = find_item(c, ids["top"])
    assert top is not None and top[0].name == "top" and top[1] == []
    deep = find_item(c, ids["deep"])
    assert deep is not None
    item, chain = deep
    assert item.name == "deep"
    assert [f.name for f in chain] == ["a", "b"]


def test_find_item_is_identity_not_copy() -> None:
    c, ids = build()
    found = find_item(c, ids["deep"])
    assert found is not None
    found[0].name = "renamed"
    assert [i.name for i in iter_items(c)][3] == "renamed"


def test_find_item_missing() -> None:
    c, _ = build()
    assert find_item(c, "nope") is None


def test_path_names() -> None:
    c, ids = build()
    assert path_names(c, ids["top"]) == ["top"]
    assert path_names(c, ids["deep"]) == ["a", "b", "deep"]
    assert path_names(c, ids["b"]) == ["a", "b"]
    found = find_item(c, ids["sibling"])
    assert found is not None
    assert path_names(c, found[0]) == ["a", "sibling"]
    assert path_names(c, "nope") is None
