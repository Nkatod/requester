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

import logging
import uuid
from typing import Final

from pydantic import JsonValue

from ...errors import ImportError_
from ...models import Environment, Globals, Variable, new_id
from .._text import replace_surrogates
from ..registry import ImportResult
from ..report import ImportCode, ImportReport
from .variables import convert_variables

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
_SCOPES: Final = frozenset({"environment", "globals"})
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
        report = ImportReport(importer_id=self.id, source_name=source_name)
        document = _require_variable_file(replace_surrogates(data, report), "environment")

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

        variables = convert_variables(document.get("values"), report)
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
        report = ImportReport(importer_id=self.id, source_name=source_name)
        document = _require_variable_file(replace_surrogates(data, report), "globals")
        variables = convert_variables(document.get("values"), report)
        report.counts.globals = 1
        _count_variables(report, variables)
        log.info("imported Postman globals: %d variables", len(variables))
        return ImportResult(globals=Globals(variables=variables), report=report)


# ----------------------------------------------------------------------------- helpers


def _variable_file(data: JsonValue) -> dict[str, JsonValue] | None:
    """``data`` if it is a JSON object without collection keys that has a ``values`` list or an
    explicit environment / globals scope marker (then a missing or malformed ``values`` is
    reported by ``import_`` instead of the file being "not recognized")."""
    if not isinstance(data, dict) or "info" in data or "item" in data:
        return None
    if isinstance(data.get("values"), list) or data.get(_SCOPE_KEY) in _SCOPES:
        return data
    return None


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


def _count_variables(report: ImportReport, variables: list[Variable]) -> None:
    report.counts.variables += len(variables)
    report.counts.secret_variables += sum(1 for v in variables if v.type == "secret")
