"""Base class for all persisted Requester models and the id helper."""

import uuid
from typing import Any, ClassVar

from pydantic import (
    BaseModel,
    ConfigDict,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    model_serializer,
)

__all__ = ["RequesterModel", "new_id"]


def new_id() -> str:
    """Return a new UUID v4 as a string (the identifier format of all entities)."""
    return str(uuid.uuid4())


class RequesterModel(BaseModel):
    """Base of all persisted models (docs/DATA_MODEL.md section 1).

    * ``extra="forbid"``: our own files never carry unknown keys (imported unknown data
      goes to the explicit ``extras`` field of the model that has one);
    * ``validate_assignment=True``: the UI edits copies in place and stays valid;
    * ``serialize_by_alias``: fields named ``schema_`` are written as ``schema``.

    With ``exclude_defaults=True`` (what :func:`~requester.core.models.serialization.to_json`
    uses) fields equal to their default are omitted, except the names listed in
    ``ALWAYS_DUMP`` which are always written.
    """

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset()

    @model_serializer(mode="wrap")
    def _dump_with_mandatory_fields(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if not info.exclude_defaults or not self.ALWAYS_DUMP:
            return data
        by_alias = info.by_alias is not False
        result: dict[str, Any] = {}
        for name, field in type(self).model_fields.items():
            key = (field.serialization_alias or field.alias or name) if by_alias else name
            if key in data:
                result[key] = data[key]
            elif name in self.ALWAYS_DUMP:
                result[key] = getattr(self, name)
        return result
