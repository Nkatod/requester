"""Postman fixtures are valid against the collection JSON Schema (v2.1 / v2.0) and well-formed."""

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft7Validator

POSTMAN_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "postman"
SCHEMA_DIR = POSTMAN_DIR / "schema"
SCHEMA_URL = "https://schema.getpostman.com/json/collection/v{}/collection.json"
SCHEMAS = {
    SCHEMA_URL.format("2.1.0"): "collection-v2.1.0.json",
    SCHEMA_URL.format("2.0.0"): "collection-v2.0.0.json",
}
COLLECTIONS = sorted(POSTMAN_DIR.glob("*.postman_collection.json"))
VALID_COLLECTIONS = [p for p in COLLECTIONS if not p.name.startswith("broken")]


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _validator(schema_file: str) -> Draft7Validator:
    schema = _load(SCHEMA_DIR / schema_file)
    Draft7Validator.check_schema(schema)
    return Draft7Validator(schema)


def _walk(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for entry in items:
        out.append(entry)
        out.extend(_walk(entry.get("item", [])))
    return out


def test_expected_fixture_files_exist() -> None:
    expected = {
        "basic.postman_collection.json",
        "bodies.postman_collection.json",
        "auth.postman_collection.json",
        "scripts.postman_collection.json",
        "examples.postman_collection.json",
        "legacy.postman_collection.json",
        "dev.postman_environment.json",
        "workspace.postman_globals.json",
        "broken.json",
    }
    assert expected <= {p.name for p in POSTMAN_DIR.iterdir()}


@pytest.mark.parametrize("path", VALID_COLLECTIONS, ids=lambda p: p.name)
def test_collection_matches_its_schema(path: Path) -> None:
    data = _load(path)
    schema_url = data["info"]["schema"]
    assert schema_url in SCHEMAS
    errors = sorted(_validator(SCHEMAS[schema_url]).iter_errors(data), key=lambda e: list(e.path))
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors[:5])


def test_legacy_collection_is_v20() -> None:
    assert _load(POSTMAN_DIR / "legacy.postman_collection.json")["info"]["schema"].endswith(
        "/v2.0.0/collection.json"
    )
    assert all(
        _load(p)["info"]["schema"].endswith("/v2.1.0/collection.json")
        for p in VALID_COLLECTIONS
        if p.name != "legacy.postman_collection.json"
    )


def test_schema_rejects_broken_collection() -> None:
    path = POSTMAN_DIR / "broken_schema.postman_collection.json"
    errors = list(_validator("collection-v2.1.0.json").iter_errors(_load(path)))
    assert errors


def test_schema_rejects_graphql_mode_in_v20() -> None:
    data = _load(POSTMAN_DIR / "legacy.postman_collection.json")
    data["item"][0]["item"][0]["request"]["body"] = {"mode": "graphql", "graphql": {}}
    assert list(_validator("collection-v2.0.0.json").iter_errors(data))


def test_broken_json_is_not_parseable() -> None:
    with pytest.raises(json.JSONDecodeError):
        _load(POSTMAN_DIR / "broken.json")


def test_basic_collection_has_three_folder_levels_and_all_methods() -> None:
    data = _load(POSTMAN_DIR / "basic.postman_collection.json")

    def depth(items: list[dict[str, Any]]) -> int:
        return max((1 + depth(i["item"]) for i in items if "item" in i), default=0)

    assert depth(data["item"]) >= 3
    methods = {e["request"]["method"] for e in _walk(data["item"]) if "request" in e}
    assert methods >= {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
    assert any(v.get("disabled") for v in data["variable"])


def test_bodies_collection_covers_every_mode() -> None:
    data = _load(POSTMAN_DIR / "bodies.postman_collection.json")
    bodies = [e["request"]["body"] for e in _walk(data["item"]) if "body" in e.get("request", {})]
    assert {b["mode"] for b in bodies} == {"raw", "urlencoded", "formdata", "file", "graphql"}
    assert any(b.get("disabled") for b in bodies)
    formdata = next(b["formdata"] for b in bodies if b["mode"] == "formdata")
    assert any("contentType" in f for f in formdata)
    assert any(isinstance(f.get("src"), list) for f in formdata)
    assert any(f.get("disabled") for f in formdata)


def test_auth_collection_covers_every_type() -> None:
    data = _load(POSTMAN_DIR / "auth.postman_collection.json")
    types = {data["auth"]["type"]}
    for entry in _walk(data["item"]):
        types.add(entry.get("auth", {}).get("type", "") if "auth" in entry else "")
        request = entry.get("request")
        if isinstance(request, dict) and "auth" in request:
            types.add(request["auth"]["type"])
    assert types >= {
        "noauth",
        "basic",
        "bearer",
        "apikey",
        "digest",
        "oauth2",
        "awsv4",
        "hawk",
    }
    apikey_auths = [
        e["request"]["auth"]
        for e in _walk(data["item"])
        if isinstance(e.get("request"), dict)
        and e["request"].get("auth", {}).get("type") == "apikey"
    ]
    assert {a["value"] for auth in apikey_auths for a in auth["apikey"] if a["key"] == "in"} == {
        "header",
        "query",
    }


def test_scripts_collection_has_scripts_on_every_level() -> None:
    data = _load(POSTMAN_DIR / "scripts.postman_collection.json")
    assert {e["listen"] for e in data["event"]} == {"prerequest", "test"}
    entries = _walk(data["item"])
    assert any("item" in e and e.get("event") for e in entries)  # folder level
    assert any("request" in e and e.get("event") for e in entries)  # request level


def test_examples_collection_has_responses_and_profile_behavior() -> None:
    entries = _walk(_load(POSTMAN_DIR / "examples.postman_collection.json")["item"])
    assert any(e.get("response") for e in entries)
    assert any("protocolProfileBehavior" in e for e in entries)


def test_legacy_collection_uses_string_urls_and_headers() -> None:
    data = _load(POSTMAN_DIR / "legacy.postman_collection.json")
    requests = [e["request"] for e in _walk(data["item"]) if "request" in e]
    assert any(isinstance(r, str) for r in requests)
    assert any(isinstance(r, dict) and isinstance(r.get("url"), str) for r in requests)
    assert any(isinstance(r, dict) and isinstance(r.get("header"), str) for r in requests)


def test_environment_and_globals_shape() -> None:
    env = _load(POSTMAN_DIR / "dev.postman_environment.json")
    glob = _load(POSTMAN_DIR / "workspace.postman_globals.json")
    assert env["_postman_variable_scope"] == "environment"
    assert glob["_postman_variable_scope"] == "globals"
    for data in (env, glob):
        assert {v["type"] for v in data["values"]} >= {"default", "secret"}
        assert any(v["enabled"] is False for v in data["values"])
        assert all({"key", "value", "type", "enabled"} <= v.keys() for v in data["values"])
