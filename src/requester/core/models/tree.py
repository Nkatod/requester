"""Helpers for walking the collection tree."""

from collections.abc import Iterator, Sequence

from .collection import Collection, Folder, Request

__all__ = ["find_item", "iter_items", "path_names"]


def iter_items(container: Collection | Folder) -> Iterator[Folder | Request]:
    """Yield all descendants of a collection/folder depth-first, parents before children."""
    for item in container.items:
        yield item
        if isinstance(item, Folder):
            yield from iter_items(item)


def find_item(collection: Collection, item_id: str) -> tuple[Folder | Request, list[Folder]] | None:
    """Find an item by id.

    Returns ``(item, parent_chain)`` where ``parent_chain`` lists the folders from the
    top level down to the direct parent (empty for a top-level item; the collection
    itself is not included), or ``None`` if there is no such item.
    """
    return _find(collection.items, item_id, [])


def _find(
    items: Sequence[Folder | Request], item_id: str, chain: list[Folder]
) -> tuple[Folder | Request, list[Folder]] | None:
    for item in items:
        if item.id == item_id:
            return item, chain
        if isinstance(item, Folder):
            found = _find(item.items, item_id, [*chain, item])
            if found is not None:
                return found
    return None


def path_names(collection: Collection, item: Folder | Request | str) -> list[str] | None:
    """Return the names from the top level down to the item (the collection name excluded).

    ``item`` may be an item or its id. Returns ``None`` if it is not in the collection.
    """
    item_id = item if isinstance(item, str) else item.id
    found = find_item(collection, item_id)
    if found is None:
        return None
    target, chain = found
    return [*(folder.name for folder in chain), target.name]
