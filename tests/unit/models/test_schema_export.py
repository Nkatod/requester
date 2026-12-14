"""JSON Schema export (``python -m requester.core.models.schema``)."""

import json
import subprocess
import sys
from pathlib import Path

from requester.core.models.schema import (
    SCHEMA_MODELS,
    default_output_dir,
    export_schemas,
    model_schema,
)


def test_export_writes_one_valid_json_file_per_model(tmp_path: Path) -> None:
    paths = export_schemas(tmp_path)
    assert {p.name for p in paths} == {f"{name}.json" for name in SCHEMA_MODELS}
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert text.endswith("\n")
        assert "\r" not in text
        assert isinstance(json.loads(text), dict)


def test_schema_uses_json_aliases_and_forbids_extras() -> None:
    schema = model_schema(SCHEMA_MODELS["settings"])
    assert "schema" in schema["properties"]  # type: ignore[operator]
    assert "schema_" not in schema["properties"]  # type: ignore[operator]
    assert schema["additionalProperties"] is False
    execution = json.dumps(model_schema(SCHEMA_MODELS["execution_result"]))
    assert "TransportError" not in execution  # live exception, not part of the schema
    assert '"globals"' in execution


def test_committed_schemas_are_up_to_date(tmp_path: Path) -> None:
    committed = default_output_dir()
    for path in export_schemas(tmp_path):
        existing = committed / path.name
        assert existing.exists(), f"{existing} missing: run python -m requester.core.models.schema"
        assert existing.read_text(encoding="utf-8") == path.read_text(encoding="utf-8"), (
            f"{existing.name} is stale: run python -m requester.core.models.schema"
        )


def test_module_runs_as_script(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "requester.core.models.schema", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "collection.json").is_file()
    assert len(result.stdout.splitlines()) == len(SCHEMA_MODELS)
