"""JSON (de)serialization of persisted models (docs/DATA_MODEL.md section 1).

Output is deterministic: keys in model field order, fields equal to their default are
omitted (except ``schema``, ``id``, ``name``, ``kind``), indent of 2 spaces, UTF-8 and a
trailing newline, so that git diffs stay clean.
"""

import json
from typing import overload

from pydantic import ValidationError as PydanticValidationError

from ..errors import ValidationError
from .app_settings import AppSettings
from .base import RequesterModel
from .collection import Collection, Folder, Request
from .variables import Environment, Globals

__all__ = ["from_json", "to_json"]

_BY_SCHEMA: dict[str, type[RequesterModel]] = {
    "requester.collection/1": Collection,
    "requester.environment/1": Environment,
    "requester.globals/1": Globals,
    "requester.settings/1": AppSettings,
}
_BY_KIND: dict[str, type[RequesterModel]] = {"folder": Folder, "request": Request}


def to_json(model: RequesterModel) -> str:
    """Serialize a model to the canonical JSON text (ends with a newline)."""
    return model.model_dump_json(indent=2, exclude_defaults=True) + "\n"


@overload
def from_json(text: str | bytes) -> RequesterModel: ...
@overload
def from_json[T: RequesterModel](text: str | bytes, model_type: type[T]) -> T: ...
def from_json(text: str | bytes, model_type: type[RequesterModel] | None = None) -> RequesterModel:
    """Parse JSON text into a model.

    Without ``model_type`` the type is detected from the top-level ``schema`` key
    (``Collection``, ``Environment``, ``Globals``) or ``kind`` key (``Folder``,
    ``Request``); other models need an explicit ``model_type``.

    Raises:
        ValidationError: the text is not valid JSON, the type cannot be detected, or the
            data does not match the model. ``details`` lists the offending fields
            without echoing their values.
    """
    if model_type is None:
        model_type = _detect_type(text)
    try:
        return model_type.model_validate_json(text)
    except PydanticValidationError as exc:
        # ``from None``: the chained pydantic error carries ``input_value`` (may be a secret)
        # and would end up in tracebacks written by logging / excepthook.
        raise _convert(exc, model_type) from None


def _detect_type(text: str | bytes) -> type[RequesterModel]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValidationError(
            "Invalid JSON", user_message="The file is not valid JSON.", details=str(exc)
        ) from None
    if isinstance(data, dict):
        for key, registry in (("schema", _BY_SCHEMA), ("kind", _BY_KIND)):
            marker = data.get(key)
            if isinstance(marker, str) and marker in registry:
                return registry[marker]
    raise ValidationError(
        "Cannot detect model type", user_message="Unknown or missing data format."
    )


def _convert(exc: PydanticValidationError, model_type: type[RequesterModel]) -> ValidationError:
    errors = exc.errors(include_input=False, include_url=False)
    lines = [
        f"{'.'.join(str(part) for part in err['loc']) or '<root>'}: {err['msg']}" for err in errors
    ]
    first = lines[0] if lines else "invalid data"
    return ValidationError(
        f"Invalid {model_type.__name__}: {first}",
        user_message=f"The data is not valid: {first}",
        details="\n".join(lines),
    )
