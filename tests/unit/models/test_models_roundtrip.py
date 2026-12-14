"""Round-trip from_json(to_json(x)) == x for every persisted model."""

from typing import Any

import pytest

from requester.core.models import (
    Auth,
    Body,
    Collection,
    Environment,
    Example,
    ExampleRequest,
    ExampleResponse,
    Folder,
    FormField,
    Globals,
    Header,
    KeyValue,
    PathVariable,
    QueryParam,
    Request,
    RequesterModel,
    RequestSettings,
    Script,
    Url,
    Variable,
    from_json,
    new_collection,
    new_environment,
    new_folder,
    new_request,
    to_json,
)

URL = Url(
    raw="{{baseUrl}}/pets/:id?limit=10&flag",
    query=[
        QueryParam(key="limit", value="10", description="page size"),
        QueryParam(key="flag", value=None),
        QueryParam(key="empty", value=""),
        QueryParam(key="debug", value="1", enabled=False),
    ],
    path_variables=[PathVariable(key="id", value="42", description="pet id")],
)
BODY = Body(
    mode="formdata",
    raw='{"a": 1}',
    raw_language="xml",
    urlencoded=[KeyValue(key="k", value="v", description="d", enabled=False)],
    formdata=[
        FormField(key="t", value="text"),
        FormField(key="f", type="file", src=["a.bin", "b.bin"], content_type="image/png"),
    ],
    binary_src="data/file.bin",
)
AUTH = Auth(
    type="oauth2",
    configs={
        "oauth2": {"grant_type": "client_credentials", "use_browser": True, "port": 8080},
        "basic": {"username": "u", "password": "{{pw}}"},
    },
)
SCRIPTS = [
    Script(event="prerequest", language="python", code="pm.variables.set('a', 1)"),
    Script(event="postresponse", language="javascript", code="// x", enabled=False),
]
SETTINGS = RequestSettings(
    http_version="http2",
    verify_ssl=False,
    follow_redirects=True,
    follow_original_method=True,
    follow_authorization_header=True,
    remove_referer_on_redirect=True,
    encode_url=False,
    disable_cookie_jar=True,
    max_redirects=0,
    timeout_ms=0,
)
HEADERS = [Header(key="Accept", value="*/*"), Header(key="X", value="", enabled=False)]
VARS = [
    Variable(key="a", value="1"),
    Variable(key="s", value="secret", type="secret", enabled=False, description="d"),
]
EXAMPLE = Example(
    id="e1",
    name="ok",
    request=ExampleRequest(method="POST", url=URL, headers=HEADERS, body=BODY),
    response=ExampleResponse(
        status=201, reason="Created", headers=HEADERS, body="{}", body_language="json"
    ),
)
EXTRAS: dict[str, Any] = {"event": [{"listen": "x"}], "n": 1, "nested": {"a": [None, True, 1.5]}}


def full_request() -> Request:
    return Request(
        id="r1",
        name="Full",
        description="# md",
        method="post",
        url=URL,
        headers=HEADERS,
        disabled_auto_headers=["host"],
        body=BODY,
        auth=AUTH,
        scripts=SCRIPTS,
        settings=SETTINGS,
        examples=[EXAMPLE],
        extras=EXTRAS,
    )


def full_folder() -> Folder:
    return Folder(
        id="f1",
        name="F",
        description="d",
        auth=Auth(type="noauth"),
        scripts=SCRIPTS,
        items=[full_request(), Folder(id="f2", name="inner", items=[new_request("x")])],
        extras=EXTRAS,
    )


def full_collection() -> Collection:
    return Collection(
        id="c1",
        name="C",
        description="d",
        auth=AUTH,
        scripts=SCRIPTS,
        variables=VARS,
        items=[full_folder(), full_request()],
        extras=EXTRAS,
    )


CASES: list[tuple[type[RequesterModel], RequesterModel]] = [
    (Collection, new_collection("minimal")),
    (Collection, full_collection()),
    (Folder, new_folder("minimal")),
    (Folder, full_folder()),
    (Request, new_request()),
    (Request, full_request()),
    (Url, URL),
    (Url, Url(raw="")),
    (QueryParam, QueryParam(key="a", value=None, description="d", enabled=False)),
    (PathVariable, PathVariable(key="id", value="1", description="d")),
    (Header, HEADERS[1]),
    (Body, BODY),
    (Body, Body()),
    (KeyValue, KeyValue(key="a", value="b", description="d", enabled=False)),
    (FormField, FormField(key="f", type="file", src=["x"], content_type="a/b", enabled=False)),
    (Auth, AUTH),
    (Auth, Auth(type="unsupported", raw_postman={"type": "hawk", "hawk": [{"key": "id"}]})),
    (Auth, Auth(type="inherit")),
    (Script, SCRIPTS[1]),
    (Variable, VARS[1]),
    (Environment, new_environment("minimal")),
    (Environment, Environment(id="e", name="E", variables=VARS, extras=EXTRAS)),
    (Globals, Globals()),
    (Globals, Globals(variables=VARS)),
    (RequestSettings, SETTINGS),
    (RequestSettings, RequestSettings()),
    (Example, EXAMPLE),
    (ExampleRequest, EXAMPLE.request),
    (ExampleResponse, EXAMPLE.response),
]


@pytest.mark.parametrize(("model_type", "model"), CASES)
def test_roundtrip_with_explicit_type(model_type: type[RequesterModel], model: Any) -> None:
    text = to_json(model)
    again = from_json(text, model_type)
    assert isinstance(again, model_type)
    assert again == model
    assert to_json(again) == text  # idempotent


@pytest.mark.parametrize(
    "model",
    [
        new_collection("c"),
        full_collection(),
        new_folder("f"),
        full_folder(),
        new_request(),
        full_request(),
        new_environment("e"),
        Globals(variables=VARS),
    ],
)
def test_roundtrip_with_detected_type(model: RequesterModel) -> None:
    assert from_json(to_json(model)) == model


def test_roundtrip_preserves_item_order_and_types() -> None:
    c = full_collection()
    again = from_json(to_json(c), Collection)
    assert [type(i) for i in again.items] == [Folder, Request]
    assert [i.id for i in again.items] == ["f1", "r1"]


def test_roundtrip_bytes_and_unicode() -> None:
    r = new_request("Запрос 日本語 \U0001f600")
    text = to_json(r)
    assert "Запрос" in text  # not escaped
    assert from_json(text.encode("utf-8"), Request) == r
