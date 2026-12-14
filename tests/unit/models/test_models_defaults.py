"""Defaults must match Postman / docs/DATA_MODEL.md."""

from requester.core.models import (
    Auth,
    Body,
    Collection,
    Folder,
    RequestSettings,
    Script,
    Variable,
    new_collection,
    new_environment,
    new_folder,
    new_request,
)


def test_request_settings_defaults() -> None:
    s = RequestSettings()
    assert s.http_version == "auto"
    assert s.verify_ssl is None  # None = take from application settings
    assert s.follow_redirects is None
    assert s.max_redirects == 10
    assert s.encode_url is True
    assert s.follow_original_method is False
    assert s.follow_authorization_header is False
    assert s.remove_referer_on_redirect is False
    assert s.disable_cookie_jar is False
    assert s.timeout_ms is None


def test_auth_defaults_per_level() -> None:
    assert new_collection("c").auth == Auth(type="noauth")
    assert new_folder("f").auth == Auth(type="inherit")
    assert new_request().auth == Auth(type="inherit")


def test_auth_defaults_are_not_shared() -> None:
    a, b = new_request(), new_request()
    a.auth.configs["basic"] = {"username": "u"}
    assert b.auth.configs == {}


def test_new_request_defaults() -> None:
    r = new_request()
    assert r.name == "Untitled Request"
    assert r.method == "GET"
    assert r.kind == "request"
    assert r.url.raw == ""
    assert r.body == Body()
    assert r.body.mode == "none"
    assert r.body.raw_language == "json"
    assert r.headers == []
    assert r.settings == RequestSettings()


def test_factories_generate_unique_uuids() -> None:
    ids = {new_request().id for _ in range(50)}
    ids |= {new_folder("f").id, new_collection("c").id, new_environment("e").id}
    assert len(ids) == 53
    assert all(len(i) == 36 and i[14] == "4" for i in ids)  # UUID v4


def test_factories_names() -> None:
    assert new_request("X").name == "X"
    assert new_folder("F").name == "F"
    assert new_collection("C").name == "C"
    assert new_environment("E").name == "E"


def test_schema_constants() -> None:
    assert new_collection("c").schema_ == "requester.collection/1"
    assert new_environment("e").schema_ == "requester.environment/1"


def test_misc_defaults() -> None:
    assert Variable(key="k").type == "default"
    assert Variable(key="k").enabled is True
    s = Script(event="prerequest", language="python")
    assert s.enabled is True
    assert s.code == ""
    assert Collection(id="i", name="n").items == []
    assert Folder(id="i", name="n").kind == "folder"
