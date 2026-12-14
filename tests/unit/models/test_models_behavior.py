"""Validation behaviour of the base model and of individual fields."""

import pytest
from pydantic import ValidationError as PydanticValidationError

from requester.core.models import (
    Collection,
    Folder,
    Request,
    Url,
    new_collection,
    new_folder,
    new_request,
)


def test_extra_fields_forbidden() -> None:
    with pytest.raises(PydanticValidationError):
        Request.model_validate({"id": "1", "name": "n", "url": {"raw": ""}, "bogus": 1})


def test_validate_assignment() -> None:
    r = new_request()
    with pytest.raises(PydanticValidationError):
        r.settings.max_redirects = -1
    with pytest.raises(PydanticValidationError):
        r.body.mode = "nonsense"  # type: ignore[assignment]


def test_method_is_uppercased() -> None:
    r = new_request()
    r.method = "post"
    assert r.method == "POST"
    assert Request(id="1", name="n", method=" purge ", url=Url(raw="")).method == "PURGE"


def test_disabled_auto_headers_lowercased() -> None:
    r = Request(id="1", name="n", url=Url(raw=""), disabled_auto_headers=["Host", " User-Agent"])
    assert r.disabled_auto_headers == ["host", "user-agent"]


def test_discriminator_picks_model_by_kind() -> None:
    c = Collection.model_validate(
        {
            "id": "c",
            "name": "c",
            "items": [
                {"kind": "folder", "id": "f", "name": "f"},
                {"kind": "request", "id": "r", "name": "r", "url": {"raw": ""}},
            ],
        }
    )
    assert isinstance(c.items[0], Folder)
    assert isinstance(c.items[1], Request)


def test_unknown_kind_rejected() -> None:
    with pytest.raises(PydanticValidationError):
        Collection.model_validate({"id": "c", "name": "c", "items": [{"kind": "x", "id": "1"}]})


def test_schema_key_alias() -> None:
    c = Collection.model_validate({"schema": "requester.collection/1", "id": "c", "name": "c"})
    assert c.schema_ == "requester.collection/1"
    assert Collection(id="c", name="c").model_dump()["schema"] == "requester.collection/1"
    with pytest.raises(PydanticValidationError):
        Collection.model_validate({"schema": "requester.collection/2", "id": "c", "name": "c"})


def test_deep_copy_is_independent() -> None:
    c = new_collection("c")
    f = new_folder("f")
    c.items.append(f)
    copy = c.model_copy(deep=True)
    assert isinstance(copy.items[0], Folder)
    copy.items[0].name = "changed"
    assert f.name == "f"


def test_query_value_none_differs_from_empty() -> None:
    a = Url.model_validate({"raw": "x?a", "query": [{"key": "a", "value": None}]})
    b = Url.model_validate({"raw": "x?a=", "query": [{"key": "a", "value": ""}]})
    assert a.query[0].value is None
    assert b.query[0].value == ""
