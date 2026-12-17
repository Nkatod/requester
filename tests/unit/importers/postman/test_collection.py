"""Postman collections v2.0 / v2.1: golden tests on the fixtures and edge cases."""

import copy
import json
import logging
import uuid
from collections.abc import Callable
from itertools import count
from typing import Any

import pytest

from requester.core.errors import ImportError_
from requester.core.importers import ImportReport, ImportResult, default_registry, import_data
from requester.core.importers.postman import MAX_FOLDER_DEPTH, PostmanCollectionImporter
from requester.core.models import (
    Collection,
    Folder,
    Request,
    from_json,
    iter_items,
    to_json,
)

SCHEMA_21 = "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"
SCHEMA_20 = "https://schema.getpostman.com/json/collection/v2.0.0/collection.json"


def make_importer() -> PostmanCollectionImporter:
    """Importer with deterministic generated ids (``00000000-0000-4000-8000-00000000000N``)."""
    counter = count(1)
    return PostmanCollectionImporter(
        id_factory=lambda: str(uuid.UUID(int=(4 << 76) | (2 << 62) | next(counter)))
    )


def convert(doc: Any, **kwargs: Any) -> ImportResult:
    return make_importer().import_(doc, **kwargs)


def collection_doc(items: list[Any] | None = None, **extra: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {"info": {"name": "C", "schema": SCHEMA_21}, "item": items or []}
    doc.update(extra)
    return doc


def request_item(name: str = "R", request: Any = None, **extra: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "name": name,
        "request": {"method": "GET", "url": "http://h/p"} if request is None else request,
    }
    item.update(extra)
    return item


def single_request(request: Any = None, **extra: Any) -> tuple[Request, ImportResult]:
    result = convert(collection_doc([request_item(request=request, **extra)]))
    (item,) = result.collections[0].items
    assert isinstance(item, Request)
    return item, result


# ----------------------------------------------------------------------- golden


@pytest.mark.parametrize(
    "stem",
    ["basic", "bodies", "auth", "scripts", "examples", "legacy"],
)
def test_collection_fixtures_golden(
    stem: str,
    load_fixture: Callable[[str], Any],
    golden: Callable[[str, str], None],
    report_json: Callable[[ImportReport], str],
) -> None:
    data = load_fixture(f"{stem}.postman_collection.json")
    result = make_importer().import_(data, source_name=f"{stem}.json")
    assert result.environments == [] and result.globals is None
    (collection,) = result.collections
    text = to_json(collection)
    golden(f"{stem}.collection.json", text)
    golden(f"{stem}.collection.report.json", report_json(result.report))
    assert from_json(text, Collection) == collection  # the saved file loads back unchanged
    assert result.report.ok


def test_golden_is_deterministic(load_fixture: Callable[[str], Any]) -> None:
    data = load_fixture("basic.postman_collection.json")
    assert to_json(convert(data).collections[0]) == to_json(convert(data).collections[0])


def test_default_registry_picks_collection_importer(load_fixture: Callable[[str], Any]) -> None:
    data = load_fixture("basic.postman_collection.json")
    assert [d.importer.id for d in default_registry().detect(data)] == ["postman.collection"]
    result = import_data(data, source_name="basic.json")
    assert result.report.importer_id == "postman.collection"
    assert result.collections[0].name == "Petstore API"


# ----------------------------------------------------------------------- broken input


def test_broken_schema_fixture_is_a_clear_import_error(
    load_fixture: Callable[[str], Any],
) -> None:
    data = load_fixture("broken_schema.postman_collection.json")
    with pytest.raises(ImportError_) as caught:
        import_data(data)
    assert "'item' must be a list" in caught.value.user_message


def test_broken_json_fixture_is_import_error(postman_dir: Any) -> None:
    from requester.core.importers import import_file

    with pytest.raises(ImportError_) as caught:
        import_file(postman_dir / "broken.json")
    assert "line" in caught.value.user_message
    assert " at at " not in caught.value.message


@pytest.mark.parametrize("data", [[], "x", 5, None])
def test_non_object_is_rejected(data: Any) -> None:
    with pytest.raises(ImportError_) as caught:
        convert(data)
    assert caught.value.user_message


def test_collection_v1_is_rejected_with_advice() -> None:
    v1 = {"id": "x", "name": "Old", "order": [], "requests": []}
    detector = PostmanCollectionImporter()
    assert 0 < detector.detect(v1) < 0.5
    with pytest.raises(ImportError_) as caught:
        convert(v1)
    assert "v2.1" in caught.value.user_message
    with pytest.raises(ImportError_):
        convert({"info": {"name": "x", "schema": "https://x/collection/v1.0.0/c.json"}, "item": []})


def test_item_must_be_a_list_and_info_an_object() -> None:
    with pytest.raises(ImportError_):
        convert({"info": {"name": "x"}, "item": "no"})
    with pytest.raises(ImportError_):
        convert({"info": 3, "item": []})


def test_missing_sections_are_warnings() -> None:
    result = convert({"item": [request_item()]}, source_name="My.postman_collection.json")
    assert result.collections[0].name == "My"
    assert {"other", "missing_name"} <= result.report.codes()
    empty = convert({"info": {"name": "E", "schema": SCHEMA_21}})
    assert empty.collections[0].items == [] and "other" in empty.report.codes()


@pytest.mark.parametrize(
    ("schema", "warned"),
    [
        (SCHEMA_20, False),
        (SCHEMA_21, False),
        ("https://x/collection/v2.9.0/c.json", True),
        (None, True),
    ],
)
def test_schema_versions(schema: str | None, warned: bool) -> None:
    info: dict[str, Any] = {"name": "x"}
    if schema:
        info["schema"] = schema
    result = convert({"info": info, "item": []})
    assert ("other" in result.report.codes()) is warned


def test_detect() -> None:
    importer = PostmanCollectionImporter()
    assert importer.detect({"info": {"schema": SCHEMA_21}, "item": []}) == 1.0
    assert importer.detect({"info": {"name": "n"}, "item": []}) == pytest.approx(0.9)
    assert importer.detect({"info": {}, "item": []}) == pytest.approx(0.7)
    for data in (None, 1, [], {}, {"info": {"title": "openapi"}}, {"values": []}):
        assert importer.detect(data) == 0.0


# ----------------------------------------------------------------------- tree


def test_basic_tree_and_counts(load_fixture: Callable[[str], Any]) -> None:
    result = convert(load_fixture("basic.postman_collection.json"))
    collection = result.collections[0]
    counts = result.report.counts
    assert (counts.collections, counts.folders, counts.requests, counts.variables) == (1, 3, 9, 3)
    assert collection.id == "5f6c1e0a-3d2b-4e8a-9c41-7b0a2d9e1f01"
    assert collection.description.startswith("Demo collection")
    pets, health = collection.items
    assert isinstance(pets, Folder) and isinstance(health, Request)
    assert pets.description == "Everything about **pets**."
    admin = pets.items[2]
    assert isinstance(admin, Folder) and [i.name for i in admin.items][:2] == [
        "Create pet",
        "Replace pet",
    ]
    methods = [i.method for i in iter_items(collection) if isinstance(i, Request)]
    assert methods == ["GET", "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "GET"]
    by_key = {v.key: v for v in collection.variables}
    assert (
        by_key["unusedVar"].enabled is False and by_key["apiVersion"].description == "API version"
    )


def test_query_url_and_path_variables(load_fixture: Callable[[str], Any]) -> None:
    collection = convert(load_fixture("basic.postman_collection.json")).collections[0]
    items = {i.name: i for i in iter_items(collection) if isinstance(i, Request)}
    listing = items["List pets"]
    assert listing.url.raw == "{{baseUrl}}/echo?limit=10&offset=0"  # disabled param not in raw
    assert [(p.key, p.value, p.enabled, p.description) for p in listing.url.query] == [
        ("limit", "10", True, "Page size"),
        ("offset", "0", True, ""),
        ("debug", "true", False, ""),
    ]
    get = items["Get pet"]
    assert [(v.key, v.value, v.description) for v in get.url.path_variables] == [
        ("petId", "42", "Pet id")
    ]
    assert items["Replace pet"].headers[1].enabled is False


def test_url_assembled_from_parts_and_flags() -> None:
    url = {
        "protocol": "https",
        "host": ["api", "example", "com"],
        "port": "8443",
        "path": ["v1", {"type": "string", "value": "users"}, ":id"],
        "query": [{"key": "a", "value": None}, {"key": "b", "value": None, "equals": True}],
        "hash": "top",
        "variable": [{"key": "id", "value": "7"}, {"key": "unused", "value": "x"}],
    }
    request, _ = single_request({"method": "get", "url": url})
    assert request.method == "GET"
    assert request.url.raw == "https://api.example.com:8443/v1/users/:id?a&b=#top"
    assert [(p.key, p.value) for p in request.url.query] == [("a", None), ("b", "")]
    assert [(v.key, v.value) for v in request.url.path_variables] == [("id", "7")]


def test_url_edge_cases() -> None:
    cases: list[tuple[Any, str]] = [
        (None, ""),
        ("http://h/x?a=1&b", "http://h/x?a=1&b"),
        ({"raw": "http://h/x?a=1"}, "http://h/x?a=1"),
        (
            {"raw": "http://h/x", "query": [{"key": "k", "value": "v", "disabled": True}]},
            "http://h/x",
        ),
        ({"host": "{{base}}", "path": "/a/b"}, "{{base}}/a/b"),
        ({"query": "a=1&b=2", "raw": "http://h"}, "http://h?a=1&b=2"),
        (42, ""),
    ]
    for url, expected in cases:
        request, _ = single_request({"method": "GET", "url": url})
        assert request.url.raw == expected, url


def test_unknown_url_keys_go_to_extras() -> None:
    request, _ = single_request({"url": {"raw": "http://h", "auth": {"user": "u"}}})
    assert request.extras["request"]["url"] == {"auth": {"user": "u"}}


def test_legacy_v20_fixture(load_fixture: Callable[[str], Any]) -> None:
    collection = convert(load_fixture("legacy.postman_collection.json")).collections[0]
    folder, string_only = collection.items
    assert isinstance(folder, Folder) and isinstance(string_only, Request)
    assert folder.description == "plain string description"
    first = folder.items[0]
    assert isinstance(first, Request)
    assert first.url.raw == "http://127.0.0.1:8765/echo?a=1&b=two"
    assert [(h.key, h.value) for h in first.headers] == [
        ("Accept", "application/json"),
        ("X-Legacy", "yes"),
    ]
    assert first.description == "headers as one string"
    assert (string_only.method, string_only.url.raw) == ("GET", "http://127.0.0.1:8765/status/200")
    third = folder.items[2]
    assert isinstance(third, Request) and third.body.urlencoded[1].enabled is False


def test_header_forms() -> None:
    headers = [
        "A: 1",
        "no-colon",
        "",
        {"key": "B", "value": 2, "disabled": True, "description": {"content": "d"}},
        {"value": "no key"},
        5,
    ]
    request, result = single_request({"url": "http://h", "header": headers})
    assert [(h.key, h.value, h.enabled) for h in request.headers] == [
        ("A", "1", True),
        ("no-colon", "", True),
        ("B", "2", False),
    ]
    assert request.headers[2].description == "d"
    assert [i.code for i in result.report.warnings] == ["invalid_entry", "invalid_entry"]


# ----------------------------------------------------------------------- bodies


def _bodies(load_fixture: Callable[[str], Any]) -> tuple[dict[str, Request], ImportResult]:
    result = convert(load_fixture("bodies.postman_collection.json"))
    return {i.name: i for i in iter_items(result.collections[0]) if isinstance(i, Request)}, result


def test_body_modes(load_fixture: Callable[[str], Any]) -> None:
    requests, _ = _bodies(load_fixture)
    assert requests["Raw JSON"].body.raw_language == "json"
    assert requests["Raw text"].body.raw_language == "text"
    assert requests["Raw XML"].body.raw_language == "xml"
    assert requests["Raw HTML"].body.raw_language == "html"
    assert requests["Raw JavaScript"].body.raw_language == "javascript"
    urlenc = requests["Urlencoded"].body
    assert urlenc.mode == "urlencoded"
    assert [(r.key, r.enabled, r.description) for r in urlenc.urlencoded] == [
        ("grant_type", True, ""),
        ("username", True, "Login"),
        ("scope", True, ""),
        ("debug", False, ""),
    ]
    assert requests["Binary file"].body.mode == "binary"
    assert requests["Binary file"].body.binary_src == "data/payload.bin"
    assert requests["Empty body"].body.mode == "none"


def test_formdata_files_and_content_type(load_fixture: Callable[[str], Any]) -> None:
    requests, result = _bodies(load_fixture)
    fields = requests["Form-data with files"].body.formdata
    assert [(f.key, f.type, f.src, f.content_type, f.enabled) for f in fields] == [
        ("title", "text", [], None, True),
        ("meta", "text", [], "application/json", True),
        ("document", "file", ["data/report.pdf"], None, True),
        ("attachments", "file", ["data/one.txt", "data/two.txt"], None, True),
        ("empty_file", "file", [], None, True),
        ("skipped", "text", [], None, False),
    ]
    missing = [i for i in result.report.warnings if i.code == "missing_file"]
    assert [i.location for i in missing] == ["Form-data with files: field 'empty_file'"]


def test_graphql_body(load_fixture: Callable[[str], Any]) -> None:
    requests, result = _bodies(load_fixture)
    gql = requests["GraphQL"]
    assert gql.body.mode == "raw" and gql.body.raw_language == "json"
    payload = json.loads(gql.body.raw)
    assert payload["variables"] == {"id": "42"} and "pet(id: $id)" in payload["query"]
    assert gql.extras["request"]["body"]["graphql"]["variables"] == '{"id": "42"}'
    assert gql.extras["request"]["body"]["mode"] == "graphql"
    assert [i.code for i in result.report.warnings if i.code == "graphql_body"] == ["graphql_body"]


def test_graphql_variants() -> None:
    def body(graphql: Any) -> dict[str, Any]:
        request, _ = single_request({"url": "u", "body": {"mode": "graphql", "graphql": graphql}})
        return json.loads(request.body.raw)  # type: ignore[no-any-return]

    assert body({"query": "{a}"}) == {"query": "{a}"}
    assert body({"query": "{a}", "variables": "  "}) == {"query": "{a}"}
    assert body({"query": "{a}", "variables": "{oops"}) == {"query": "{a}", "variables": "{oops"}
    assert body({"query": "{a}", "variables": {"x": 1}})["variables"] == {"x": 1}
    assert body(None) == {"query": ""}


def test_disabled_and_unknown_body_modes() -> None:
    disabled, _ = single_request(
        {"url": "u", "body": {"mode": "raw", "raw": "keep", "disabled": True}}
    )
    assert disabled.body.mode == "none" and disabled.body.raw == "keep"
    assert disabled.extras["request"]["body"] == {"disabled": True, "mode": "raw"}
    unknown, result = single_request({"url": "u", "body": {"mode": "weird", "x": 1}})
    assert unknown.body.mode == "none"
    assert unknown.extras["request"]["body"] == {"mode": "weird", "x": 1}
    assert "value_converted" in result.report.codes()
    lang, result = single_request(
        {"url": "u", "body": {"mode": "raw", "raw": "x", "options": {"raw": {"language": "yaml"}}}}
    )
    assert lang.body.raw_language == "text"
    assert lang.extras["request"]["body"]["options"] == {"raw": {"language": "yaml"}}


def test_body_file_without_path_and_other_shapes() -> None:
    _, result = single_request({"url": "u", "body": {"mode": "file", "file": {}}})
    assert "missing_file" in result.report.codes()
    request, _ = single_request(
        {"url": "u", "body": {"mode": "file", "file": {"src": "a.bin", "content": "x"}}}
    )
    assert request.body.binary_src == "a.bin"
    assert request.extras["request"]["body"] == {"file": {"content": "x"}}
    _, result = single_request({"url": "u", "body": "text"})
    assert "invalid_entry" in result.report.codes()


# ----------------------------------------------------------------------- auth


def _auth_requests(load_fixture: Callable[[str], Any]) -> tuple[Collection, ImportResult]:
    result = convert(load_fixture("auth.postman_collection.json"))
    return result.collections[0], result


def test_auth_inheritance_and_levels(load_fixture: Callable[[str], Any]) -> None:
    collection, _ = _auth_requests(load_fixture)
    assert collection.auth.type == "bearer"
    assert collection.auth.configs["bearer"] == {"token": "{{token}}"}
    inherits, folder, per_request = collection.items
    assert isinstance(inherits, Request) and inherits.auth.type == "inherit"
    assert isinstance(folder, Folder) and folder.auth.type == "basic"
    assert folder.auth.configs["basic"] == {"username": "alice", "password": "s3cret"}
    assert isinstance(per_request, Folder) and per_request.auth.type == "inherit"
    inner, no_auth = folder.items
    assert isinstance(inner, Request) and inner.auth.type == "inherit"
    assert isinstance(no_auth, Request) and no_auth.auth.type == "noauth"


def test_auth_types(load_fixture: Callable[[str], Any]) -> None:
    collection, result = _auth_requests(load_fixture)
    items = {i.name: i for i in iter_items(collection) if isinstance(i, Request)}
    assert items["API key in header"].auth.configs["apikey"] == {
        "key": "X-Api-Key",
        "value": "{{apiKey}}",
        "in": "header",
    }
    assert items["API key in query"].auth.configs["apikey"]["in"] == "query"
    digest = items["Digest"].auth.configs["digest"]
    assert digest["nonce_count"] == "" and digest["disable_retry"] is False
    assert digest["algorithm"] == "MD5" and "disableRetryRequest" not in digest
    oauth = items["OAuth 2.0"].auth
    assert oauth.type == "oauth2"
    assert oauth.configs["oauth2"] == {
        "grant_type": "client_credentials",
        "access_token_url": "{{baseUrl}}/oauth2/token",
        "client_id": "my-client",
        "client_secret": "{{clientSecret}}",
        "scope": "read",
        "token_name": "My token",
        "add_token_to": "header",
        "client_authentication": "header",
    }
    for name in ("AWS Signature", "Hawk (unsupported)"):
        auth = items[name].auth
        assert auth.type == "unsupported" and auth.raw_postman is not None
        assert auth.raw_postman["type"] in ("awsv4", "hawk")
    messages = [(i.code, i.location) for i in result.report.warnings]
    assert messages == [
        ("unsupported_auth", "Per-request types / AWS Signature"),
        ("unsupported_auth", "Per-request types / Hawk (unsupported)"),
    ]


def test_oauth2_value_mapping() -> None:
    auth = {
        "type": "oauth2",
        "oauth2": [
            {"key": "grant_type", "value": "authorization_code_with_pkce"},
            {"key": "addTokenTo", "value": "queryParams"},
            {"key": "redirect_uri", "value": "http://cb"},
            {"key": "tokenRequestParams", "value": [{"key": "a", "value": "b"}]},
            {"key": "useBrowser", "value": True},
            {"key": "expires", "value": 5},
            {"key": "ratio", "value": 1.5},
            {"key": "nothing", "value": None},
        ],
    }
    request, _ = single_request({"url": "u", "auth": auth})
    config = request.auth.configs["oauth2"]
    assert config["grant_type"] == "authorization_code_pkce"
    assert config["add_token_to"] == "url" and config["callback_url"] == "http://cb"
    assert config["extra_token_params"] == '[{"key":"a","value":"b"}]'
    assert config["use_browser"] is True and config["expires"] == 5
    assert config["ratio"] == "1.5" and config["nothing"] == ""
    assert all(isinstance(v, str | bool | int) for v in config.values())  # fits ``AuthConfigValue``


def test_auth_edge_cases() -> None:
    dict_form, _ = single_request(
        {"url": "u", "auth": {"type": "basic", "basic": {"username": "u"}}}
    )
    assert dict_form.auth.configs["basic"] == {"username": "u"}
    other, _ = single_request(
        {"url": "u", "auth": {"type": "bearer", "bearer": [], "hawk": [{"key": "k", "value": "v"}]}}
    )
    assert other.auth.type == "bearer" and other.extras["request"]["auth"] == {
        "hawk": [{"key": "k", "value": "v"}]
    }
    weird, result = single_request({"url": "u", "auth": {"type": "not a plain name!"}})
    assert weird.auth.type == "unsupported"
    assert "not a plain name" not in str(result.report.warnings[0])
    not_str, _ = single_request({"url": "u", "auth": {"type": 5}})
    assert not_str.auth.type == "unsupported"
    bad, result = single_request({"url": "u", "auth": "bearer"})
    assert bad.auth.type == "inherit" and "invalid_entry" in result.report.codes()
    collection = convert(collection_doc(auth={"type": "noauth"})).collections[0]
    assert collection.auth.type == "noauth"
    assert convert(collection_doc()).collections[0].auth.type == "noauth"


# ----------------------------------------------------------------------- scripts


def test_scripts_fixture(load_fixture: Callable[[str], Any]) -> None:
    result = convert(load_fixture("scripts.postman_collection.json"))
    collection = result.collections[0]
    assert [(s.event, s.language, s.enabled) for s in collection.scripts] == [
        ("prerequest", "javascript", False),
        ("postresponse", "javascript", False),
    ]
    assert collection.scripts[0].code.startswith("console.log('collection pre-request');\n")
    folder = collection.items[0]
    assert isinstance(folder, Folder) and len(folder.scripts) == 2
    signed = folder.items[0]
    assert isinstance(signed, Request)
    assert "CryptoJS.HmacSHA256" in signed.scripts[0].code
    disabled = folder.items[1]
    assert isinstance(disabled, Request)
    assert disabled.extras["event"] == [
        {"listen": "prerequest", "script": {"type": "text/javascript"}, "disabled": True}
    ]
    assert "event" not in signed.extras  # nothing beyond listen + exec
    assert [i.code for i in result.report.warnings] == ["script_disabled"] * 8


def test_script_shapes() -> None:
    events = [
        {"listen": "test", "script": {"exec": "a\nb"}},
        {"listen": "prerequest", "script": "single"},
        {"listen": "prerequest", "script": {"src": "http://x/y.js"}},
        {"listen": "weird", "script": {"exec": ["x"]}},
        "junk",
    ]
    request, result = single_request({"url": "u"}, event=events)
    assert [(s.event, s.code) for s in request.scripts] == [
        ("postresponse", "a\nb"),
        ("prerequest", "single"),
        ("prerequest", ""),
    ]
    assert len(request.extras["event"]) == 5
    assert request.extras["event"][3] == events[3] and request.extras["event"][4] == "junk"
    assert "invalid_entry" in result.report.codes()


def test_python_marker_is_restored_but_disabled() -> None:
    exec_ = ["// [requester-python]", "// import os", "//", "print('x')"]
    request, result = single_request(
        {"url": "u"}, event=[{"listen": "prerequest", "script": {"exec": exec_}}]
    )
    (script,) = request.scripts
    assert script.language == "python" and script.enabled is False
    assert script.code == "import os\n\nprint('x')"
    assert [i.code for i in result.report.warnings] == ["script_disabled"]


# ----------------------------------------------------------------------- examples & settings


def test_examples_fixture(load_fixture: Callable[[str], Any]) -> None:
    result = convert(load_fixture("examples.postman_collection.json"))
    assert result.report.counts.examples == 3
    first = result.collections[0].items[0]
    assert isinstance(first, Request)
    ok, missing, empty = first.examples
    assert (ok.name, ok.response.status, ok.response.reason) == ("OK", 200, "OK")
    assert ok.response.body_language == "json" and ok.response.body.startswith("{")
    assert [(h.key, h.value) for h in ok.response.headers][1] == ("X-Request-Id", "r-1")
    assert ok.request.url.raw == "{{baseUrl}}/echo?id=1" and ok.request.headers[0].key == "Accept"
    assert missing.response.status == 404 and empty.response.status == 204
    assert empty.response.body_language == "text" and empty.response.body == ""
    assert first.extras["response"][0]["cookie"][0]["name"] == "sid"
    assert len({e.id for e in first.examples}) == 3


def test_example_defaults() -> None:
    responses = [
        {"name": "", "code": 201},
        {"status": "404"},
        {"status": "weird", "body": None, "_postman_previewlanguage": "raw", "id": "bad"},
        "junk",
    ]
    request, result = single_request({"method": "POST", "url": "http://h/x"}, response=responses)
    first, second, third = request.examples
    assert first.name == "Example" and first.response.status == 201
    assert first.request.method == "POST" and first.request.url.raw == "http://h/x"
    assert (second.response.status, second.response.reason) == (404, "")
    assert third.response.status == 0 and third.response.body_language == "text"
    assert request.extras["response"][2] == {"id": "bad"}
    assert request.extras["response"][3] == "junk"
    assert {i.code for i in result.report.warnings} == {"invalid_entry", "invalid_id"}


def test_protocol_profile_behavior(load_fixture: Callable[[str], Any]) -> None:
    collection = convert(load_fixture("examples.postman_collection.json")).collections[0]
    _, no_redirects, strict = collection.items
    assert isinstance(no_redirects, Request) and isinstance(strict, Request)
    settings = no_redirects.settings
    assert settings.follow_redirects is False and settings.follow_original_method is True
    assert settings.follow_authorization_header is True and settings.verify_ssl is False
    assert settings.max_redirects == 3 and settings.encode_url is False
    assert settings.disable_cookie_jar is True and settings.remove_referer_on_redirect is True
    assert no_redirects.extras["protocolProfileBehavior"] == {"disableBodyPruning": True}
    assert strict.settings.verify_ssl is False and strict.settings.follow_redirects is None
    assert "protocolProfileBehavior" not in strict.extras


def test_protocol_profile_behavior_bad_values_are_kept() -> None:
    ppb = {"maxRedirects": -1, "followRedirects": "yes", "strictSSL": True}
    request, _ = single_request({"url": "u"}, protocolProfileBehavior=ppb)
    assert request.settings.verify_ssl is True and request.settings.max_redirects == 10
    assert request.extras["protocolProfileBehavior"] == {
        "maxRedirects": -1,
        "followRedirects": "yes",
    }
    request, result = single_request({"url": "u"}, protocolProfileBehavior=5)
    assert request.extras["protocolProfileBehavior"] == {"_invalid": 5}
    assert "invalid_entry" in result.report.codes()


# ----------------------------------------------------------------------- extras, ids, names


def test_extras_survive_to_json() -> None:
    doc = collection_doc(
        [
            {
                "name": "F",
                "id": "not-a-uuid",
                "_postman_isSubFolder": True,
                "variable": [{"key": "fv", "value": "1"}],
                "protocolProfileBehavior": {"x": 1},
                "item": [
                    request_item(
                        "R",
                        {"method": "GET", "url": "u", "certificate": {"name": "c"}},
                        customKey={"deep": [1, 2]},
                    )
                ],
            }
        ],
        protocolProfileBehavior={"followRedirects": True},
        customTop="top",
    )
    doc["info"].update({"version": {"major": 1}, "_exporter_id": "123", "_postman_id": "bad"})
    result = convert(doc)
    collection = result.collections[0]
    text = to_json(collection)
    dumped = json.loads(text)
    assert dumped["extras"]["customTop"] == "top"
    assert dumped["extras"]["protocolProfileBehavior"] == {"followRedirects": True}
    assert dumped["extras"]["info"] == {
        "schema": SCHEMA_21,
        "version": {"major": 1},
        "_exporter_id": "123",
        "_postman_id": "bad",
    }
    folder = dumped["items"][0]
    assert (
        folder["extras"]["id"] == "not-a-uuid" and folder["extras"]["_postman_isSubFolder"] is True
    )
    assert folder["extras"]["variable"] == [{"key": "fv", "value": "1"}]
    request = folder["items"][0]
    assert request["extras"]["customKey"] == {"deep": [1, 2]}
    assert request["extras"]["request"]["certificate"] == {"name": "c"}
    assert from_json(text, Collection) == collection
    assert {"invalid_id", "other"} <= result.report.codes()  # folder variables are warned about


def test_ids_invalid_duplicate_and_missing() -> None:
    same = "11111111-2222-4333-8444-555555555555"
    doc = collection_doc(
        [
            request_item("a", id=same),
            request_item("b", id=same.upper()),
            request_item("c", id=7),
            request_item("d"),
            request_item("e", id=None),
        ]
    )
    doc["info"]["_postman_id"] = same
    result = convert(doc)
    collection = result.collections[0]
    ids = [collection.id, *(i.id for i in collection.items)]
    assert collection.id == same
    assert len(set(ids)) == len(ids) == 6
    assert all(len(i) == 36 for i in ids)
    assert [i.code for i in result.report.warnings] == ["invalid_id"] * 3
    assert (
        collection.items[1].extras["id"] == same.upper() and collection.items[2].extras["id"] == 7
    )
    assert "id" not in collection.items[3].extras


def test_empty_and_missing_names() -> None:
    doc = collection_doc(
        [
            {"name": "", "item": [request_item("")]},
            {"item": []},
            {"request": {"url": "u"}},
        ]
    )
    doc["info"]["name"] = "  "
    result = convert(doc, source_name="x.json")
    collection = result.collections[0]
    assert collection.name == "x"
    assert [i.name for i in collection.items] == [
        "Untitled folder",
        "Untitled folder",
        "Untitled request",
    ]
    assert result.report.codes() == {"missing_name"}
    assert [i.location for i in result.report.warnings] == [
        "info",
        "item[0]",
        "Untitled folder: item[0]",
        "item[1]",
        "item[2]",
    ]


def test_invalid_entries_are_skipped_with_warnings() -> None:
    doc = collection_doc([5, {"name": "nothing"}, {"name": "f", "item": "x"}, request_item("ok")])
    result = convert(doc)
    names = [i.name for i in result.collections[0].items]
    assert names == ["f", "ok"]
    assert [i.code for i in result.report.warnings] == ["invalid_entry"] * 3
    bad_request, result = single_request(5)
    assert bad_request.method == "GET" and "invalid_entry" in result.report.codes()


def test_variable_forms() -> None:
    doc = collection_doc(
        variable=[
            {"id": "legacy", "value": "1"},
            {"key": "n", "value": 5, "type": "number"},
            {"key": "s", "value": "x", "type": "secret"},
            {"value": "no key"},
            "junk",
        ]
    )
    result = convert(doc)
    variables = {v.key: v for v in result.collections[0].variables}
    assert list(variables) == ["legacy", "n", "s"]
    assert variables["n"].value == "5" and variables["s"].type == "secret"
    assert result.report.counts.variables == 3 and result.report.counts.secret_variables == 1
    assert [i.location for i in result.report.warnings] == [
        "variable[1]: key 'n'",
        "variable[3]",
        "variable[4]",
    ]


def test_description_forms() -> None:
    doc = collection_doc([request_item("r", description="item level")])
    doc["info"]["description"] = {"content": "rich", "type": "text/markdown"}
    collection = convert(doc).collections[0]
    assert collection.description == "rich"
    assert collection.items[0].description == "item level"
    assert convert(collection_doc()).collections[0].description == ""


# ----------------------------------------------------------------------- limits and hygiene


def _nested(depth: int) -> dict[str, Any]:
    node: dict[str, Any] = request_item("leaf")
    for i in range(depth):
        node = {"name": f"f{i}", "item": [node]}
    return collection_doc([node])


def test_deep_nesting_up_to_the_limit_is_saved_and_loaded() -> None:
    collection = convert(_nested(MAX_FOLDER_DEPTH)).collections[0]
    assert from_json(to_json(collection), Collection) == collection


def test_too_deep_nesting_is_an_import_error() -> None:
    with pytest.raises(ImportError_) as caught:
        convert(_nested(MAX_FOLDER_DEPTH + 1))
    assert str(MAX_FOLDER_DEPTH) in caught.value.user_message


def test_very_deep_raw_json_does_not_crash() -> None:
    node: Any = {"name": "leaf", "request": {"url": "u"}}
    for _ in range(3000):
        node = {"name": "f", "item": [node]}
    with pytest.raises(ImportError_):
        convert(collection_doc([node]))


def test_wide_collection_and_report_cap() -> None:
    items = [request_item(f"r{i}", {"url": "u", "body": {"mode": "graphql"}}) for i in range(3000)]
    result = convert(collection_doc(items))
    assert result.report.counts.requests == 3000
    assert len(result.report.warnings) == 500
    assert result.report.warning_count == 3000 and result.report.suppressed_warnings == 2500


def test_input_is_not_modified(load_fixture: Callable[[str], Any]) -> None:
    for name in ("basic", "bodies", "auth", "scripts", "examples", "legacy"):
        data = load_fixture(f"{name}.postman_collection.json")
        before = copy.deepcopy(data)
        convert(data)
        assert data == before


def test_lone_surrogates_are_replaced_and_serializable() -> None:
    doc = collection_doc(
        [
            request_item(
                "bad\ud800name",
                {"url": "http://h/\udc00", "header": [{"key": "K", "value": "v\ud800"}]},
                **{"k\ud800": "extra"},
            )
        ],
        variable=[{"key": "v", "value": "\ud83d"}],
    )
    result = convert(doc)
    collection = result.collections[0]
    text = to_json(collection)  # would raise on a lone surrogate
    assert text.encode("utf-8")
    assert collection.items[0].name == "bad�name"
    assert collection.variables[0].value == "�"
    assert "k�" in collection.items[0].extras
    assert {i.code for i in result.report.warnings} == {"value_converted"}
    assert "\ud800" not in " ".join(i.location for i in result.report.warnings)


def test_valid_surrogate_pair_text_is_untouched() -> None:
    doc = collection_doc([request_item("emoji \U0001f600")])
    result = convert(doc)
    assert result.collections[0].items[0].name == "emoji \U0001f600"
    assert result.report.warning_count == 0


# ----------------------------------------------------------------------- secrets


SECRET = "S3cr3t-Value-99"


def _secret_collection() -> dict[str, Any]:
    return collection_doc(
        [
            {
                "name": "f",
                "auth": {"type": "bearer", "bearer": [{"key": "token", "value": SECRET}]},
                "item": [
                    request_item(
                        "r",
                        {
                            "url": f"http://h/?t={SECRET}",
                            "header": [{"key": "Authorization", "value": SECRET}, 7],
                            "auth": {"type": "hawk", "hawk": [{"key": "authKey", "value": SECRET}]},
                            "body": {
                                "mode": "formdata",
                                "formdata": [{"key": "f", "type": "file", "src": None}],
                                "graphql": {"query": SECRET},
                            },
                        },
                        event=[{"listen": "test", "script": {"exec": [SECRET]}}],
                    )
                ],
            }
        ],
        variable=[{"key": "tok", "value": SECRET, "type": "secret"}, {"key": 5, "value": SECRET}],
    )


def test_values_never_reach_report_logs_or_errors(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger="requester"):
        result = convert(_secret_collection())
    report = result.report
    text = "\n".join([report.summary(), repr(report), *(str(i) for i in report.warnings)])
    assert report.warning_count >= 4  # hawk, script, missing file, invalid header ...
    assert SECRET not in text and SECRET not in caplog.text
    assert SECRET in to_json(result.collections[0])  # it is data, so it stays in the model

    broken = _secret_collection()
    broken["item"] = SECRET
    with pytest.raises(ImportError_) as caught:
        convert(broken)
    assert SECRET not in f"{caught.value} {caught.value.user_message} {caught.value.details}"


def test_unexpected_errors_are_not_leaked_by_the_registry() -> None:
    class Exploding(PostmanCollectionImporter):
        def _convert_tree(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError(SECRET)

    from requester.core.importers import ImporterRegistry

    with pytest.raises(ImportError_) as caught:
        ImporterRegistry([Exploding()]).import_data(_secret_collection())
    assert SECRET not in f"{caught.value} {caught.value.user_message} {caught.value.details}"
