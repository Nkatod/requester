"""Postman environments and globals: golden tests on the fixtures and edge cases."""

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from requester.core.errors import ImportError_
from requester.core.importers import ImportReport, ImportResult, default_registry, import_data
from requester.core.importers.postman import (
    PostmanEnvironmentImporter,
    PostmanGlobalsImporter,
)
from requester.core.models import Environment, from_json, to_json

ENV = PostmanEnvironmentImporter()
GLOBALS = PostmanGlobalsImporter()


def _env_doc(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "id": "8b12aa03-4c5d-4e6f-8a7b-9c0d1e2f3a07",
        "name": "E",
        "values": [],
        "_postman_variable_scope": "environment",
    }
    doc.update(overrides)
    return doc


# ----------------------------------------------------------------------- golden


def test_dev_environment_golden(
    load_fixture: Callable[[str], Any],
    golden: Callable[[str, str], None],
    report_json: Callable[[ImportReport], str],
) -> None:
    result = import_data(load_fixture("dev.postman_environment.json"), source_name="dev.json")
    assert result.collections == [] and result.globals is None
    (environment,) = result.environments
    golden("dev.environment.json", to_json(environment))
    golden("dev.environment.report.json", report_json(result.report))


def test_workspace_globals_golden(
    load_fixture: Callable[[str], Any],
    golden: Callable[[str, str], None],
    report_json: Callable[[ImportReport], str],
) -> None:
    result = import_data(load_fixture("workspace.postman_globals.json"), source_name="g.json")
    assert result.collections == [] and result.environments == []
    assert result.globals is not None
    golden("workspace.globals.json", to_json(result.globals))
    golden("workspace.globals.report.json", report_json(result.report))


def test_dev_environment_semantics(load_fixture: Callable[[str], Any]) -> None:
    (env,) = import_data(load_fixture("dev.postman_environment.json")).environments
    by_key = {v.key: v for v in env.variables}
    assert [v.key for v in env.variables] == [
        "baseUrl",
        "user",
        "apiToken",
        "legacyFlag",
        "oldHost",
    ]
    assert by_key["apiToken"].type == "secret"
    assert by_key["apiToken"].value == "dev-secret-token"  # the model keeps the initial value
    assert by_key["legacyFlag"].type == "default"  # "any"
    assert by_key["oldHost"].enabled is False
    assert env.id == "8b12aa03-4c5d-4e6f-8a7b-9c0d1e2f3a07"


def test_globals_semantics(load_fixture: Callable[[str], Any]) -> None:
    result = import_data(load_fixture("workspace.postman_globals.json"))
    assert result.globals is not None
    by_key = {v.key: v for v in result.globals.variables}
    assert by_key["globalSecret"].type == "secret"
    assert by_key["userId"].value == "7"
    assert by_key["disabledGlobal"].enabled is False


def test_extras_are_kept_in_json(load_fixture: Callable[[str], Any]) -> None:
    (env,) = import_data(load_fixture("dev.postman_environment.json")).environments
    assert env.extras["_postman_exported_at"] == "2026-01-15T10:20:30.000Z"
    assert env.extras["_postman_variable_scope"] == "environment"
    dumped = json.loads(to_json(env))
    assert dumped["extras"]["_postman_exported_using"] == "Postman/11.0.0"
    assert from_json(to_json(env), Environment) == env


# ----------------------------------------------------------------------- detect


def test_detect_distinguishes_environment_and_globals(load_fixture: Callable[[str], Any]) -> None:
    env = load_fixture("dev.postman_environment.json")
    glob = load_fixture("workspace.postman_globals.json")
    assert ENV.detect(env) == 1.0 and GLOBALS.detect(env) == 0.0
    assert GLOBALS.detect(glob) == 1.0 and ENV.detect(glob) == 0.0


@pytest.mark.parametrize(
    "name",
    [
        "basic.postman_collection.json",
        "legacy.postman_collection.json",
        "broken_schema.postman_collection.json",
    ],
)
def test_detect_ignores_collections(load_fixture: Callable[[str], Any], name: str) -> None:
    data = load_fixture(name)
    assert ENV.detect(data) == 0.0
    assert GLOBALS.detect(data) == 0.0


@pytest.mark.parametrize("data", [None, 1, "x", [], {}, {"values": 5}, {"values": {}}])
def test_detect_ignores_other_data(data: Any) -> None:
    assert ENV.detect(data) == 0.0
    assert GLOBALS.detect(data) == 0.0


def test_detect_unmarked_files() -> None:
    named = {"name": "X", "values": []}
    anonymous = {"values": [{"key": "a", "value": "1"}]}
    assert ENV.detect(named) == pytest.approx(0.6) and GLOBALS.detect(named) == 0.0
    assert GLOBALS.detect(anonymous) == pytest.approx(0.4) and ENV.detect(anonymous) == 0.0


def test_default_registry_picks_environment_and_globals(
    load_fixture: Callable[[str], Any],
) -> None:
    registry = default_registry()
    env = registry.detect(load_fixture("dev.postman_environment.json"))
    glob = registry.detect(load_fixture("workspace.postman_globals.json"))
    assert [d.importer.id for d in env] == ["postman.environment"]
    assert [d.importer.id for d in glob] == ["postman.globals"]


# ----------------------------------------------------------------------- edge cases


def test_missing_name_uses_file_name() -> None:
    result = ENV.import_(_env_doc(name=None), source_name="Staging.postman_environment.json")
    assert result.environments[0].name == "Staging"
    assert "missing_name" in result.report.codes()
    assert ENV.import_({"values": []}).environments[0].name == "Imported environment"


def test_invalid_id_is_replaced_and_kept_in_extras() -> None:
    result = ENV.import_(_env_doc(id="not-a-uuid"))
    env = result.environments[0]
    assert env.id != "not-a-uuid" and len(env.id) == 36
    assert env.extras["id"] == "not-a-uuid"
    assert "invalid_id" in result.report.codes()


def test_missing_id_gets_new_id_without_warning() -> None:
    doc = _env_doc()
    del doc["id"]
    result = ENV.import_(doc)
    assert len(result.environments[0].id) == 36
    assert "id" not in result.environments[0].extras
    assert result.report.warning_count == 0


def test_invalid_entries_are_skipped_with_warnings() -> None:
    values = ["junk", {"value": "no key"}, {"key": "  "}, {"key": "ok", "value": "1"}]
    result = ENV.import_(_env_doc(values=values))
    assert [v.key for v in result.environments[0].variables] == ["ok"]
    assert [i.code for i in result.report.warnings] == [
        "invalid_entry",
        "skipped_variable",
        "skipped_variable",
    ]
    assert [i.location for i in result.report.warnings] == ["values[0]", "values[1]", "values[2]"]


def test_non_string_values_are_converted() -> None:
    values = [
        {"key": "n", "value": 5},
        {"key": "b", "value": True},
        {"key": "o", "value": {"a": [1, "é"]}},
        {"key": "z", "value": None},
    ]
    result = ENV.import_(_env_doc(values=values))
    by_key = {v.key: v.value for v in result.environments[0].variables}
    assert by_key == {"n": "5", "b": "true", "o": '{"a":[1,"é"]}', "z": ""}
    assert [i.location for i in result.report.warnings] == [
        "values[0]: key 'n'",
        "values[1]: key 'b'",
        "values[2]: key 'o'",
    ]


def test_unknown_type_duplicate_and_description() -> None:
    values = [
        {"key": "a", "value": "1", "type": "weird", "description": "plain"},
        {"key": "a", "value": "2", "type": "string", "description": {"content": "rich"}},
        {"key": "c", "disabled": True},
    ]
    result = ENV.import_(_env_doc(values=values))
    a1, a2, c = result.environments[0].variables
    assert (a1.description, a2.description) == ("plain", "rich")
    assert a2.type == "default" and c.enabled is False
    assert result.report.codes() == {"unknown_variable_type", "duplicate_variable"}


def test_values_null_is_empty_and_non_list_is_error() -> None:
    assert ENV.import_(_env_doc(values=None)).environments[0].variables == []
    with pytest.raises(ImportError_):
        ENV.import_(_env_doc(values="x"))


@pytest.mark.parametrize("data", [[], "text", 3, None, {"info": {}, "item": [], "values": []}])
def test_import_rejects_non_environment_data(data: Any) -> None:
    for importer in (ENV, GLOBALS):
        with pytest.raises(ImportError_) as caught:
            importer.import_(data)
        assert caught.value.user_message


def test_many_warnings_are_capped() -> None:
    values = [{"value": "x"}] * 2000
    report = ENV.import_(_env_doc(values=values)).report
    assert len(report.warnings) == 500
    assert report.warning_count == 2000 and report.suppressed_warnings == 1500


def test_large_environment_is_imported() -> None:
    values = [{"key": f"k{i}", "value": "v" * 100} for i in range(20_000)]
    result = ENV.import_(_env_doc(values=values))
    assert result.report.counts.variables == 20_000


def test_unicode_and_extras_roundtrip() -> None:
    doc = _env_doc(name="Окружение", values=[{"key": "ключ", "value": "значение"}], custom={"a": 1})
    env = ENV.import_(doc).environments[0]
    assert env.name == "Окружение" and env.variables[0].key == "ключ"
    assert env.extras["custom"] == {"a": 1}


# ----------------------------------------------------------------------- secrets


SECRET = "s3cr3t-Value-42"


def _secret_doc() -> dict[str, Any]:
    return _env_doc(
        values=[
            {"key": "tok", "value": SECRET, "type": "secret"},
            {"key": "bad", "value": SECRET, "type": "weird"},
            {"key": "num", "value": {"x": SECRET}},
            {"key": "tok", "value": SECRET, "type": "secret"},
            "junk",
            {"value": SECRET},
        ]
    )


def _all_text(result: ImportResult) -> str:
    report = result.report
    parts = [report.summary(), repr(report)]
    parts += [str(i) for i in (*report.warnings, *report.errors)]
    return "\n".join(parts)


def test_secret_type_and_value_are_kept_in_the_model_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG, logger="requester"):
        result = ENV.import_(_secret_doc())
        glob = GLOBALS.import_(_secret_doc())
    first = result.environments[0].variables[0]
    assert first.type == "secret" and first.value == SECRET
    assert result.report.counts.secret_variables == 2
    assert SECRET not in _all_text(result)
    assert SECRET not in _all_text(glob)
    assert SECRET not in caplog.text


def test_secret_not_in_error_messages() -> None:
    doc = _secret_doc()
    doc["values"] = SECRET  # wrong shape: error must not echo it
    with pytest.raises(ImportError_) as caught:
        ENV.import_(doc)
    assert SECRET not in f"{caught.value} {caught.value.user_message} {caught.value.details}"


def test_import_from_file_end_to_end(tmp_path: Path, load_fixture: Callable[[str], Any]) -> None:
    from requester.core.importers import import_file

    path = tmp_path / "dev.postman_environment.json"
    path.write_text(json.dumps(load_fixture("dev.postman_environment.json")), encoding="utf-8")
    result = import_file(path)
    assert result.environments[0].name == "Dev"
    assert result.report.source_name == path.name
    assert result.report.importer_id == "postman.environment"


# ----------------------------------------------------------------------- T-021a review follow-ups


def test_text_type_is_an_ordinary_variable() -> None:
    result = ENV.import_(_env_doc(values=[{"key": "a", "value": "1", "type": "text"}]))
    assert result.report.warning_count == 0


def test_scope_marker_without_values_is_detected() -> None:
    env = {"name": "E", "_postman_variable_scope": "environment"}
    glob = {"_postman_variable_scope": "globals", "values": "oops"}
    assert ENV.detect(env) == 1.0 and GLOBALS.detect(env) == 0.0
    assert GLOBALS.detect(glob) == 1.0 and ENV.detect(glob) == 0.0
    assert ENV.import_(env).environments[0].variables == []
    with pytest.raises(ImportError_):
        GLOBALS.import_(glob)
    assert [d.importer.id for d in default_registry().detect(env)] == ["postman.environment"]


def test_duplicate_and_unknown_type_locations_use_the_index() -> None:
    values = [{"key": "a"}, {"key": "a", "type": "weird"}]
    locations = [i.location for i in ENV.import_(_env_doc(values=values)).report.warnings]
    assert locations == ["values[1]: key 'a'", "values[1]: key 'a'"]


def test_lone_surrogates_are_replaced() -> None:
    doc = _env_doc(
        name="n\ud800",
        values=[{"key": "k\udc00", "value": "v\ud800"}],
        extra="\ud800",
    )
    for importer in (ENV, GLOBALS):
        result = importer.import_(doc)
        variables = (result.environments[0] if result.environments else result.globals).variables  # type: ignore[union-attr]
        assert (variables[0].key, variables[0].value) == ("k�", "v�")
        assert {i.code for i in result.report.warnings} == {"value_converted"}
    env = ENV.import_(doc).environments[0]
    assert env.name == "n�" and env.extras["extra"] == "�"
    assert from_json(to_json(env), Environment) == env  # serializable
