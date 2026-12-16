"""Postman environments and globals -> ``Environment`` / ``Globals`` (docs/DATA_MODEL.md section 8).

Environment ``{id, name, values[{key, value, type, enabled}], _postman_variable_scope}``:

* ``type: secret`` -> ``secret``; ``any`` / ``default`` (and anything else) -> ``default``;
* ``enabled: false`` -> ``enabled=False`` (``disabled: true`` is understood too);
* ``id`` is kept when it is a valid UUID, otherwise a new id is generated and the original
  value is kept in ``extras["id"]``;
* every other top-level key (``_postman_exported_at`` ...) goes to ``Environment.extras``.

``Globals`` has no id, name or extras, so these parts of a globals file are dropped.

Values of variables (secret or not) are copied to the models only; reports, log records
and error messages mention variable keys and positions, never values.
"""

import json
import logging
import uuid
from typing import Final

from pydantic import JsonValue

from ...errors import ImportError_
from ...models import Environment, Globals, Variable, VariableType, new_id
from ..registry import ImportResult
from ..report import ImportCode, ImportReport

__all__ = [
    "ENVIRONMENT_IMPORTER_ID",
    "GLOBALS_IMPORTER_ID",
    "PostmanEnvironmentImporter",
    "PostmanGlobalsImporter",
]

log = logging.getLogger(__name__)

ENVIRONMENT_IMPORTER_ID: Final = "postman.environment"
GLOBALS_IMPORTER_ID: Final = "postman.globals"

_SCOPE_KEY: Final = "_postman_variable_scope"
# Postman types that mean "ordinary variable"; ``secret`` is handled separately.
_PLAIN_TYPES: Final = frozenset({"default", "any", "string", "number", "boolean"})
_CONSUMED_KEYS: Final = frozenset({"id", "name", "values"})
_FILE_SUFFIXES: Final = (".json", ".postman_environment", ".postman_globals")


class PostmanEnvironmentImporter:
    """Importer of Postman environment exports."""

    id = ENVIRONMENT_IMPORTER_ID
    label = "Postman environment"

    def detect(self, data: JsonValue) -> float:
        """1.0 for ``_postman_variable_scope == "environment"``; 0.6 for an unmarked file with
        ``name`` and ``values``; 0 for collections, globals and everything else."""
        document = _variable_file(data)
        if document is None:
            return 0.0
        scope = document.get(_SCOPE_KEY)
        if scope == "environment":
            return 1.0
        if scope is None and isinstance(document.get("name"), str):
            return 0.6
        return 0.0

    def import_(self, data: JsonValue, *, source_name: str = "") -> ImportResult:
        """Convert an environment export. Raises ``ImportError_`` if ``data`` is not one."""
        document = _require_variable_file(data, "environment")
        report = ImportReport(importer_id=self.id, source_name=source_name)

        name = document.get("name")
        if not isinstance(name, str) or not name.strip():
            name = _name_from_source(source_name, "Imported environment")
            report.warn(
                ImportCode.MISSING_NAME,
                "The environment has no name; a name was generated",
            )
        env_id, raw_id = _environment_id(document.get("id"))
        if raw_id is not None:
            report.warn(
                ImportCode.INVALID_ID,
                "The environment id is not a valid UUID; a new id was generated",
            )

        variables = _convert_values(document.get("values"), report)
        extras = {k: v for k, v in document.items() if k not in _CONSUMED_KEYS}
        if raw_id is not None:
            extras["id"] = raw_id
        environment = Environment(id=env_id, name=name, variables=variables, extras=extras)

        report.counts.environments = 1
        _count_variables(report, variables)
        log.info("imported Postman environment: %d variables", len(variables))
        return ImportResult(environments=[environment], report=report)


class PostmanGlobalsImporter:
    """Importer of Postman globals exports."""

    id = GLOBALS_IMPORTER_ID
    label = "Postman globals"

    def detect(self, data: JsonValue) -> float:
        """1.0 for ``_postman_variable_scope == "globals"``; 0.4 for an unmarked file with
        ``values`` and no ``name``; 0 for collections, environments and everything else."""
        document = _variable_file(data)
        if document is None:
            return 0.0
        scope = document.get(_SCOPE_KEY)
        if scope == "globals":
            return 1.0
        if scope is None and "name" not in document:
            return 0.4
        return 0.0

    def import_(self, data: JsonValue, *, source_name: str = "") -> ImportResult:
        """Convert a globals export. Raises ``ImportError_`` if ``data`` is not one."""
        document = _require_variable_file(data, "globals")
        report = ImportReport(importer_id=self.id, source_name=source_name)
        variables = _convert_values(document.get("values"), report)
        report.counts.globals = 1
        _count_variables(report, variables)
        log.info("imported Postman globals: %d variables", len(variables))
        return ImportResult(globals=Globals(variables=variables), report=report)


# ----------------------------------------------------------------------------- helpers


def _variable_file(data: JsonValue) -> dict[str, JsonValue] | None:
    """``data`` if it is a JSON object with a ``values`` list and no collection keys."""
    if not isinstance(data, dict) or "info" in data or "item" in data:
        return None
    return data if isinstance(data.get("values"), list) else None


def _require_variable_file(data: JsonValue, what: str) -> dict[str, JsonValue]:
    if not isinstance(data, dict):
        raise ImportError_(
            f"Postman {what}: top level is not an object",
            user_message=f"The file is not a Postman {what} export.",
        )
    if "info" in data or "item" in data:
        raise ImportError_(
            f"Postman {what}: data looks like a collection",
            user_message=f"The file is a collection, not a Postman {what} export.",
        )
    values = data.get("values")
    if values is not None and not isinstance(values, list):
        raise ImportError_(
            f"Postman {what}: 'values' is not a list",
            user_message=f"The file is not a valid Postman {what} export: 'values' must be a list.",
        )
    return data


def _name_from_source(source_name: str, fallback: str) -> str:
    """File name without the Postman suffixes (``dev.postman_environment.json`` -> ``dev``)."""
    name = source_name.strip()
    changed = True
    while changed:
        changed = False
        for suffix in _FILE_SUFFIXES:
            if name.lower().endswith(suffix) and len(name) > len(suffix):
                name = name[: -len(suffix)]
                changed = True
    return name or fallback


def _environment_id(raw: JsonValue) -> tuple[str, JsonValue | None]:
    """Return ``(id, invalid_original)``; the second item is ``None`` for a valid or absent id."""
    if raw is None:
        return new_id(), None
    if isinstance(raw, str):
        try:
            return str(uuid.UUID(raw)), None
        except ValueError:
            pass
    return new_id(), raw


def _convert_values(values: JsonValue, report: ImportReport) -> list[Variable]:
    variables: list[Variable] = []
    seen: set[str] = set()
    for index, entry in enumerate(values if isinstance(values, list) else []):
        location = f"values[{index}]"
        if not isinstance(entry, dict):
            report.warn(ImportCode.INVALID_ENTRY, "A variable entry is not an object", location)
            continue
        key = entry.get("key")
        if not isinstance(key, str) or not key.strip():
            report.warn(
                ImportCode.SKIPPED_VARIABLE, "A variable without a key was skipped", location
            )
            continue
        if key in seen:
            report.warn(ImportCode.DUPLICATE_VARIABLE, "Duplicate variable key", f"key {key!r}")
        seen.add(key)

        value, converted = _value_to_str(entry.get("value"))
        if converted:
            report.warn(
                ImportCode.VALUE_CONVERTED,
                "The variable value is not a string and was converted to text",
                f"key {key!r}",
            )
        var_type = _variable_type(entry.get("type"), key, report)
        variables.append(
            Variable(
                key=key,
                value=value,
                type=var_type,
                enabled=_is_enabled(entry),
                description=_description(entry.get("description")),
            )
        )
    return variables


def _value_to_str(value: JsonValue) -> tuple[str, bool]:
    """Return ``(text, was_converted)``. ``null`` becomes an empty string without a warning."""
    if value is None:
        return "", False
    if isinstance(value, str):
        return value, False
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")), True


def _variable_type(raw: JsonValue, key: str, report: ImportReport) -> VariableType:
    if raw == "secret":
        return "secret"
    if raw is None or (isinstance(raw, str) and raw in _PLAIN_TYPES):
        return "default"
    report.warn(
        ImportCode.UNKNOWN_VARIABLE_TYPE,
        "Unknown variable type; imported as a regular variable",
        f"key {key!r}",
    )
    return "default"


def _is_enabled(entry: dict[str, JsonValue]) -> bool:
    return entry.get("enabled") is not False and entry.get("disabled") is not True


def _description(raw: JsonValue) -> str:
    """Postman descriptions are a string or ``{content, type}``."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("content"), str):
        return str(raw["content"])
    return ""


def _count_variables(report: ImportReport, variables: list[Variable]) -> None:
    report.counts.variables += len(variables)
    report.counts.secret_variables += sum(1 for v in variables if v.type == "secret")
