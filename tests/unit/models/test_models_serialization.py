"""Canonical JSON form (docs/DATA_MODEL.md section 1) and error conversion."""

import json
import traceback
from typing import Any

import pytest

from requester.core.errors import RequesterError
from requester.core.errors import ValidationError as CoreValidationError
from requester.core.models import (
    Auth,
    Collection,
    Environment,
    Globals,
    Request,
    Url,
    Variable,
    from_json,
    new_collection,
    new_environment,
    new_folder,
    new_request,
    to_json,
)


def test_trailing_newline_and_indent_2() -> None:
    text = to_json(new_collection("c"))
    assert text.endswith("}\n") and not text.endswith("\n\n")
    assert '\n  "schema": "requester.collection/1",\n' in text
    assert not text.startswith("﻿")


def test_minimal_collection_writes_only_mandatory_fields() -> None:
    c = new_collection("c")
    assert json.loads(to_json(c)) == {"schema": "requester.collection/1", "id": c.id, "name": "c"}


def test_minimal_environment_and_globals() -> None:
    e = new_environment("e")
    assert json.loads(to_json(e)) == {"schema": "requester.environment/1", "id": e.id, "name": "e"}
    assert json.loads(to_json(Globals())) == {"schema": "requester.globals/1"}


def test_minimal_items_keep_kind_id_name() -> None:
    f = new_folder("f")
    r = new_request("r")
    assert json.loads(to_json(f)) == {"kind": "folder", "id": f.id, "name": "f"}
    assert json.loads(to_json(r)) == {
        "kind": "request",
        "id": r.id,
        "name": "r",
        "url": {"raw": ""},
    }


def test_mandatory_fields_survive_nested_in_collection() -> None:
    c = new_collection("c")
    f = new_folder("f")
    f.items.append(new_request("r"))
    c.items.append(f)
    data = json.loads(to_json(c))
    assert data["items"][0]["kind"] == "folder"
    assert data["items"][0]["items"][0]["kind"] == "request"


def test_defaults_are_omitted_but_changes_are_written() -> None:
    r = new_request("r")
    r.method = "POST"
    r.settings.max_redirects = 5
    r.auth = Auth(type="noauth")
    data = json.loads(to_json(r))
    assert data["method"] == "POST"
    assert data["settings"] == {"max_redirects": 5}
    assert data["auth"] == {"type": "noauth"}
    for omitted in ("description", "headers", "body", "scripts", "examples", "extras"):
        assert omitted not in data


def test_inherit_auth_on_collection_is_written_noauth_is_not() -> None:
    c = new_collection("c")
    assert "auth" not in json.loads(to_json(c))
    c.auth = Auth(type="inherit")
    assert json.loads(to_json(c))["auth"] == {"type": "inherit"}


def test_key_order_follows_model_fields() -> None:
    r = new_request("r")
    r.description = "d"
    r.method = "PUT"
    r.extras = {"z": 1, "a": 2}
    r.headers = []
    keys = list(json.loads(to_json(r)))
    assert keys == ["kind", "id", "name", "description", "method", "url", "extras"]
    assert list(json.loads(to_json(r))["extras"]) == ["z", "a"]  # extras order is preserved
    c = new_collection("c")
    c.description = "d"
    assert list(json.loads(to_json(c))) == ["schema", "id", "name", "description"]


def test_output_is_deterministic() -> None:
    c = new_collection("c")
    c.items.append(new_request("r"))
    assert to_json(c) == to_json(c.model_copy(deep=True))


def test_extras_roundtrip_without_loss() -> None:
    extras: dict[str, Any] = {"event": [{"listen": "test", "script": {"exec": ["a"]}}], "x": None}
    r = Request(id="1", name="n", url=Url(raw=""), extras=extras)
    assert from_json(to_json(r), Request).extras == extras
    assert json.loads(to_json(r))["extras"] == extras


def test_secret_variable_type_written() -> None:
    v = Variable(key="k", value="v", type="secret")
    assert json.loads(to_json(v)) == {"key": "k", "value": "v", "type": "secret"}


def test_detect_type_errors() -> None:
    with pytest.raises(CoreValidationError):
        from_json("not json")
    with pytest.raises(CoreValidationError):
        from_json('{"key": "value"}')
    with pytest.raises(CoreValidationError):
        from_json("[1]")
    with pytest.raises(CoreValidationError):
        from_json('{"schema": "requester.unknown/1"}')


def test_validation_error_is_core_error_without_echoing_values() -> None:
    bad = {
        "schema": "requester.collection/1",
        "id": "c",
        "name": "c",
        "auth": {"type": "bearer", "configs": {"bearer": {"token": ["SECRET-TOKEN"]}}},
    }
    with pytest.raises(CoreValidationError) as info:
        from_json(json.dumps(bad), Collection)
    err = info.value
    assert isinstance(err, RequesterError)
    assert "auth.configs.bearer.token" in err.details
    assert "SECRET-TOKEN" not in err.details
    assert "SECRET-TOKEN" not in err.user_message
    assert "SECRET-TOKEN" not in str(err)
    # The chained pydantic error (with input_value) must not leak via tracebacks either.
    assert err.__cause__ is None
    assert "SECRET-TOKEN" not in "".join(traceback.format_exception(err))


def test_invalid_json_with_explicit_type() -> None:
    with pytest.raises(CoreValidationError):
        from_json("{", Environment)


def test_unknown_field_in_file_is_rejected() -> None:
    with pytest.raises(CoreValidationError):
        from_json('{"schema": "requester.globals/1", "oops": 1}', Globals)
