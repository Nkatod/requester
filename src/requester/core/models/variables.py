"""Variables, environments and globals (docs/DATA_MODEL.md section 2.6).

Only initial values live here; current values are stored in ``.local/state.json`` and
the keyring (DATA_MODEL.md section 4).
"""

from typing import ClassVar, Literal

from pydantic import Field, JsonValue

from .base import RequesterModel

__all__ = ["Environment", "Globals", "Variable", "VariableType"]

type VariableType = Literal["default", "secret"]


class Variable(RequesterModel):
    """A variable with its initial value."""

    key: str
    value: str = ""
    type: VariableType = "default"
    enabled: bool = True
    description: str = ""


class Environment(RequesterModel):
    """A named set of variables."""

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset({"schema_", "id", "name"})

    schema_: Literal["requester.environment/1"] = Field(
        default="requester.environment/1", alias="schema"
    )
    id: str
    name: str
    variables: list[Variable] = Field(default_factory=list)
    extras: dict[str, JsonValue] = Field(default_factory=dict)


class Globals(RequesterModel):
    """Global variables of the workspace."""

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset({"schema_"})

    schema_: Literal["requester.globals/1"] = Field(default="requester.globals/1", alias="schema")
    variables: list[Variable] = Field(default_factory=list)
