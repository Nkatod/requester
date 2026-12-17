"""``effective_auth`` and ``auth_chain``: inheritance request -> folders -> collection."""

import pytest

from requester.core.models import Auth, Collection, Folder, Request, Url
from requester.core.prepare import auth_chain, effective_auth, source_label


def bearer(token: str) -> Auth:
    return Auth(type="bearer", configs={"bearer": {"token": token}})


def tree(
    collection_auth: Auth, *folder_auths: Auth, request_auth: Auth | None = None
) -> tuple[Request, Collection, list[Collection | Folder]]:
    """Collection > folders (nested, outermost first) > request."""
    request = Request(
        id="r", name="Req", url=Url(raw="x"), auth=request_auth or Auth(type="inherit")
    )
    inner: Folder | Request = request
    folders: list[Folder] = []
    for index, auth in reversed(list(enumerate(folder_auths))):
        inner = Folder(id=f"f{index}", name=f"F{index}", auth=auth, items=[inner])
        folders.append(inner)
    collection = Collection(id="c", name="Petstore", auth=collection_auth, items=[inner])
    chain = auth_chain(collection, "r")
    assert chain is not None
    return request, collection, list(chain)


def test_five_levels_nearest_non_inherit_wins() -> None:
    inherit = Auth(type="inherit")
    request, _, chain = tree(bearer("coll"), inherit, bearer("mid"), inherit)
    assert len(chain) == 4  # collection + 3 folders -> with the request, 5 levels
    auth, label = effective_auth(request, chain)
    assert auth.configs["bearer"]["token"] == "mid"
    assert label == "Folder 'F1'"


@pytest.mark.parametrize(
    ("winner", "expected"),
    [(0, "Collection 'Petstore'"), (1, "Folder 'F0'"), (2, "Folder 'F1'"), (3, "Folder 'F2'")],
)
def test_each_of_the_four_ancestors_can_be_the_source(winner: int, expected: str) -> None:
    levels = [Auth(type="inherit")] * 4
    levels[winner] = bearer(f"L{winner}")
    request, _, chain = tree(levels[0], *levels[1:])
    auth, label = effective_auth(request, chain)
    assert auth.configs["bearer"]["token"] == f"L{winner}"
    assert label == expected


def test_request_own_auth_wins_over_everything() -> None:
    request, _, chain = tree(bearer("c"), bearer("f"), request_auth=bearer("own"))
    auth, label = effective_auth(request, chain)
    assert auth.configs["bearer"]["token"] == "own"
    assert label == "Request 'Req'"


def test_innermost_folder_beats_outer_ones() -> None:
    request, _, chain = tree(bearer("c"), bearer("outer"), bearer("inner"))
    auth, label = effective_auth(request, chain)
    assert auth.configs["bearer"]["token"] == "inner"
    assert label == "Folder 'F1'"


def test_noauth_stops_the_search() -> None:
    request, _, chain = tree(bearer("c"), Auth(type="noauth"), Auth(type="inherit"))
    auth, label = effective_auth(request, chain)
    assert auth.type == "noauth"
    assert label == "Folder 'F0'"


def test_request_noauth_ignores_collection_auth() -> None:
    request, _, chain = tree(bearer("c"), request_auth=Auth(type="noauth"))
    auth, label = effective_auth(request, chain)
    assert (auth.type, label) == ("noauth", "Request 'Req'")


def test_all_inherit_gives_noauth_labelled_with_the_outermost_level() -> None:
    request, _, chain = tree(Auth(type="inherit"), Auth(type="inherit"))
    auth, label = effective_auth(request, chain)
    assert auth.type == "noauth"
    assert label == "Collection 'Petstore'"


def test_empty_chain_inherit_is_noauth_from_the_request() -> None:
    request = Request(id="r", name="Solo", url=Url(raw="x"))
    auth, label = effective_auth(request, [])
    assert (auth.type, label) == ("noauth", "Request 'Solo'")


def test_collection_default_is_noauth() -> None:
    request, collection, chain = tree(Auth(type="noauth"))
    assert collection.auth.type == "noauth"
    assert effective_auth(request, chain)[0].type == "noauth"


def test_unsupported_auth_is_returned_as_is() -> None:
    unsupported = Auth(type="unsupported", raw_postman={"type": "hawk"})
    request, _, chain = tree(unsupported)
    auth, label = effective_auth(request, chain)
    assert auth.type == "unsupported"
    assert label == "Collection 'Petstore'"


def test_auth_chain_is_collection_first_and_none_for_unknown_id() -> None:
    _, collection, chain = tree(bearer("c"), Auth(type="inherit"), Auth(type="inherit"))
    assert [node.name for node in chain] == ["Petstore", "F0", "F1"]
    assert auth_chain(collection, "missing") is None


def test_source_label_quotes_the_name() -> None:
    assert source_label(Folder(id="f", name="It's")) == "Folder 'It's'"
