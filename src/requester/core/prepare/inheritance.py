"""Auth inheritance: request -> folders -> collection (docs/ARCHITECTURE.md section 4, step 3)."""

from collections.abc import Sequence

from ..models import Auth, Collection, Folder, Request, find_item

__all__ = ["AuthChain", "auth_chain", "effective_auth", "source_label"]

type AuthChain = Sequence[Collection | Folder]
"""Ancestors of a request ordered from the outside in: the collection, then the folders."""


def source_label(node: Collection | Folder | Request) -> str:
    """Label of an auth source: Collection 'Petstore', Folder 'Users', Request 'x'."""
    match node:
        case Collection():
            kind = "Collection"
        case Folder():
            kind = "Folder"
        case Request():
            kind = "Request"
    return f"{kind} '{node.name}'"


def effective_auth(request: Request, chain: AuthChain) -> tuple[Auth, str | None]:
    """Find the auth that applies to ``request`` and say where it comes from.

    The request is asked first, then its folders from the nearest outwards, then the collection
    (``chain`` is ordered collection-first, as :func:`auth_chain` returns it). The first level
    whose type is not ``inherit`` wins; ``noauth`` is a real answer and stops the search. If
    every level inherits (an empty chain, or a collection set to ``inherit``) nothing defines
    auth: the result is ``noauth`` and the label is ``None``. The returned :class:`Auth` is the
    model of that level, not a copy: do not modify it.
    """
    if request.auth.type != "inherit":
        return request.auth, source_label(request)
    for node in reversed(chain):
        if node.auth.type != "inherit":
            return node.auth, source_label(node)
    return Auth(type="noauth"), None


def auth_chain(collection: Collection, item_id: str) -> AuthChain | None:
    """Ancestors of the item `item_id`, collection first (None if it is not there)."""
    found = find_item(collection, item_id)
    if found is None:
        return None
    _, folders = found
    return [collection, *folders]
