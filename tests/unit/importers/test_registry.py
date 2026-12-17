"""Registry dispatch, safe JSON loading and error handling of importers."""

import codecs
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import JsonValue

from requester.core.errors import ImportError_
from requester.core.importers import (
    MAX_IMPORT_BYTES,
    ImporterRegistry,
    ImportReport,
    ImportResult,
    default_registry,
    import_bytes,
    import_file,
    parse_json_bytes,
)
from requester.core.models import new_collection


class FakeImporter:
    """Minimal importer used to prove that formats plug in without registry changes."""

    def __init__(self, importer_id: str, confidence: float, *, raises: Exception | None = None):
        self.id = importer_id
        self.label = importer_id
        self._confidence = confidence
        self._raises = raises
        self.calls: list[str] = []

    def detect(self, data: JsonValue) -> float:
        if isinstance(self._raises, KeyError):
            raise self._raises
        return self._confidence

    def import_(self, data: JsonValue, *, source_name: str = "") -> ImportResult:
        self.calls.append(source_name)
        if self._raises is not None:
            raise self._raises
        return ImportResult(collections=[new_collection(self.id)])


def test_best_confidence_wins_and_ties_prefer_first_registered() -> None:
    low, high, tie = FakeImporter("low", 0.3), FakeImporter("high", 0.9), FakeImporter("tie", 0.9)
    registry = ImporterRegistry([low, high, tie])
    assert [d.importer.id for d in registry.detect({})] == ["high", "tie", "low"]
    assert registry.import_data({}, source_name="x.json").collections[0].name == "high"
    assert high.calls == ["x.json"] and low.calls == []


def test_zero_confidence_is_not_a_match_and_unknown_format_is_import_error() -> None:
    registry = ImporterRegistry([FakeImporter("none", 0.0)])
    assert registry.detect({}) == []
    with pytest.raises(ImportError_) as caught:
        registry.import_data({"a": 1})
    assert "not recognized" in caught.value.user_message


def test_confidence_is_clamped_and_detect_failures_are_ignored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry = ImporterRegistry(
        [FakeImporter("bad", 1, raises=KeyError("k")), FakeImporter("big", 7)]
    )
    with caplog.at_level(logging.WARNING):
        found = registry.detect({})
    assert [(d.importer.id, d.confidence) for d in found] == [("big", 1.0)]
    assert "bad" in caplog.text


def test_register_duplicate_and_get() -> None:
    registry = ImporterRegistry()
    first = FakeImporter("a", 1)
    registry.register(first)
    assert registry.get("a") is first and registry.get("b") is None
    with pytest.raises(ValueError, match="already registered"):
        registry.register(FakeImporter("a", 1))
    assert registry.importers == (first,)


def test_explicit_importer_id() -> None:
    registry = ImporterRegistry([FakeImporter("a", 0.0), FakeImporter("b", 1)])
    assert registry.import_data({}, importer_id="a").collections[0].name == "a"
    with pytest.raises(ImportError_):
        registry.import_data({}, importer_id="missing")


def test_report_is_filled_with_importer_and_source() -> None:
    result = ImporterRegistry([FakeImporter("a", 1)]).import_data({}, source_name="s.json")
    assert (result.report.importer_id, result.report.source_name) == ("a", "s.json")


def test_late_registration_needs_no_registry_changes(load_fixture: Callable[[str], Any]) -> None:
    """A new format is added by registering its importer (as T-021b did for collections)."""
    registry = ImporterRegistry(default_registry().importers)
    late = FakeImporter("late.format", 1.0)
    registry.register(late)
    env = load_fixture("dev.postman_environment.json")
    assert registry.import_data(env).environments  # ties go to the earlier importer
    collection = load_fixture("basic.postman_collection.json")
    assert registry.import_data(collection).collections[0].name == "Petstore API"
    assert late.calls == []
    assert registry.import_data({}, importer_id="late.format").collections[0].name == "late.format"


def test_importer_crash_becomes_import_error(caplog: pytest.LogCaptureFixture) -> None:
    registry = ImporterRegistry([FakeImporter("boom", 1, raises=RuntimeError("secret-value"))])
    with pytest.raises(ImportError_) as caught, caplog.at_level(logging.DEBUG):
        registry.import_data({})
    text = f"{caught.value} {caught.value.user_message} {caught.value.details} {caplog.text}"
    assert "secret-value" not in text


def test_requester_errors_pass_through() -> None:
    error = ImportError_("mine", user_message="Mine.")
    registry = ImporterRegistry([FakeImporter("x", 1, raises=error)])
    with pytest.raises(ImportError_) as caught:
        registry.import_data({})
    assert caught.value is error


def test_pydantic_validation_error_does_not_echo_input() -> None:
    from requester.core.models import Variable

    class Invalid(FakeImporter):
        def import_(self, data: JsonValue, *, source_name: str = "") -> ImportResult:
            Variable(key="k", value=12345678)  # type: ignore[arg-type]
            return ImportResult()

    with pytest.raises(ImportError_) as caught:
        ImporterRegistry([Invalid("v", 1)]).import_data({})
    assert "12345678" not in f"{caught.value} {caught.value.details}"


def test_recursion_error_becomes_import_error() -> None:
    registry = ImporterRegistry([FakeImporter("deep", 1, raises=RecursionError())])
    with pytest.raises(ImportError_):
        registry.import_data({})


# ----------------------------------------------------------------------- parsing


def test_broken_fixture_gives_understandable_import_error(postman_dir: Path) -> None:
    with pytest.raises(ImportError_) as caught:
        import_file(postman_dir / "broken.json")
    message = caught.value.user_message
    assert "broken.json" in message and "not valid JSON" in message and "line" in message


def test_broken_schema_collection_is_not_a_crash(postman_dir: Path) -> None:
    # Without a collection importer (T-021b) it is simply an unrecognized format.
    with pytest.raises(ImportError_):
        import_file(postman_dir / "broken_schema.postman_collection.json")


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"   \n",
        b"{",
        b"\xff\xfe\xfa not utf8 \x80",
        b"[1, 2",
        b'{"a": NaN}',
        b'{"a": Infinity}',
        b"[" * 100_000,
        b'{"a": ' + b"9" * 6000 + b"}",
        b"\x00\x01\x02",
    ],
)
def test_garbage_input_gives_import_error(raw: bytes) -> None:
    with pytest.raises(ImportError_) as caught:
        import_bytes(raw, source_name="x.json")
    assert caught.value.user_message


@pytest.mark.parametrize("data", ["[]", "3", '"text"', "null", '{"unknown": true}'])
def test_valid_json_of_unknown_shape_is_unrecognized(data: str) -> None:
    with pytest.raises(ImportError_) as caught:
        import_bytes(data.encode())
    assert "not recognized" in caught.value.user_message


def test_syntax_error_does_not_quote_content() -> None:
    with pytest.raises(ImportError_) as caught:
        parse_json_bytes(b'{"token": "abc-secret" oops}', source_name="a.json")
    assert "abc-secret" not in f"{caught.value} {caught.value.user_message}"


@pytest.mark.parametrize(
    ("bom", "encoding"),
    [
        (codecs.BOM_UTF8, "utf-8"),
        (b"", "utf-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
        (codecs.BOM_UTF32_LE, "utf-32-le"),
    ],
)
def test_encodings_with_bom(bom: bytes, encoding: str) -> None:
    text = json.dumps({"name": "Окружение", "values": []}, ensure_ascii=False)
    assert parse_json_bytes(bom + text.encode(encoding)) == {"name": "Окружение", "values": []}


def test_bom_environment_is_imported() -> None:
    doc = {
        "name": "Дев",
        "values": [{"key": "k", "value": "v"}],
        "_postman_variable_scope": "environment",
    }
    raw = codecs.BOM_UTF8 + json.dumps(doc, ensure_ascii=False).encode()
    assert import_bytes(raw).environments[0].name == "Дев"


def test_too_large_bytes_and_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("requester.core.importers.registry.MAX_IMPORT_BYTES", 10)
    with pytest.raises(ImportError_) as caught:
        parse_json_bytes(b"[" + b" " * 20 + b"]")
    assert "larger than" in caught.value.user_message
    big = tmp_path / "big.json"
    big.write_text("[" + " " * 20 + "]", encoding="utf-8")
    with pytest.raises(ImportError_):
        import_file(big)


def test_default_limit_is_64_mib() -> None:
    assert MAX_IMPORT_BYTES == 64 * 1024 * 1024


def test_missing_file_and_directory(tmp_path: Path) -> None:
    for path in (tmp_path / "nope.json", tmp_path):
        with pytest.raises(ImportError_) as caught:
            import_file(path)
        assert "Could not read" in caught.value.user_message


def test_import_result_defaults_are_independent() -> None:
    a, b = ImportResult(), ImportResult()
    a.collections.append(new_collection("x"))
    assert b.collections == [] and b.globals is None and isinstance(b.report, ImportReport)
