"""Postman variable lists -> ``Variable`` (shared by environments, globals and collections).

Postman writes variables as ``{key, value, type, enabled | disabled, description}``. Old
collection exports (v2.0) use ``id`` instead of ``key``. ``type: secret`` becomes a secret
variable, every other type an ordinary one. Reports mention keys and list positions, never
values.
"""

import json
from typing import Final

from pydantic import JsonValue

from ...models import Variable, VariableType
from ..report import ImportCode, ImportReport

__all__ = ["convert_variables", "description_text", "value_to_str"]

# Postman types that mean "ordinary variable"; ``secret`` is handled separately.
_PLAIN_TYPES: Final = frozenset({"default", "any", "string", "text", "number", "boolean"})


def convert_variables(
    values: JsonValue,
    report: ImportReport,
    *,
    list_name: str = "values",
    id_as_key: bool = False,
    prefix: str = "",
) -> list[Variable]:
    """Convert a Postman variable list.

    Args:
        values: the ``values`` / ``variable`` array (anything else gives an empty list).
        report: receives warnings; locations look like ``values[3]`` (``prefix`` is put in
            front, e.g. a folder path).
        list_name: name of the array in the source, used in locations.
        id_as_key: accept ``id`` as the variable name when ``key`` is missing (v2.0).
    """
    variables: list[Variable] = []
    seen: set[str] = set()
    for index, entry in enumerate(values if isinstance(values, list) else []):
        location = f"{prefix}{list_name}[{index}]"
        if not isinstance(entry, dict):
            report.warn(ImportCode.INVALID_ENTRY, "A variable entry is not an object", location)
            continue
        key = entry.get("key")
        if id_as_key and not isinstance(key, str):
            key = entry.get("id")
        if not isinstance(key, str) or not key.strip():
            report.warn(
                ImportCode.SKIPPED_VARIABLE, "A variable without a key was skipped", location
            )
            continue
        located = f"{location}: key {key!r}"
        if key in seen:
            report.warn(ImportCode.DUPLICATE_VARIABLE, "Duplicate variable key", located)
        seen.add(key)

        value, converted = value_to_str(entry.get("value"))
        if converted:
            report.warn(
                ImportCode.VALUE_CONVERTED,
                "The variable value is not a string and was converted to text",
                located,
            )
        variables.append(
            Variable(
                key=key,
                value=value,
                type=_variable_type(entry.get("type"), located, report),
                enabled=_is_enabled(entry),
                description=description_text(entry.get("description")),
            )
        )
    return variables


def value_to_str(value: JsonValue) -> tuple[str, bool]:
    """Return ``(text, was_converted)``. ``null`` becomes an empty string without a warning."""
    if value is None:
        return "", False
    if isinstance(value, str):
        return value, False
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")), True


def description_text(raw: JsonValue) -> str:
    """Postman descriptions are a string or ``{content, type}``; anything else is empty."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("content"), str):
        return str(raw["content"])
    return ""


def _variable_type(raw: JsonValue, location: str, report: ImportReport) -> VariableType:
    if raw == "secret":
        return "secret"
    if raw is None or (isinstance(raw, str) and raw in _PLAIN_TYPES):
        return "default"
    report.warn(
        ImportCode.UNKNOWN_VARIABLE_TYPE,
        "Unknown variable type; imported as a regular variable",
        location,
    )
    return "default"


def _is_enabled(entry: dict[str, JsonValue]) -> bool:
    return entry.get("enabled") is not False and entry.get("disabled") is not True
