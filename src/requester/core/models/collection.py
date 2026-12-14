"""Collection, folders and requests (docs/DATA_MODEL.md section 2.1)."""

from typing import Annotated, ClassVar, Literal

from pydantic import Field, JsonValue, field_validator

from .auth import Auth
from .base import RequesterModel
from .body import Body
from .example import Example
from .request_settings import RequestSettings
from .scripts import Script
from .url import Header, Url
from .variables import Variable

__all__ = ["Collection", "Folder", "Item", "Request"]


class Folder(RequesterModel):
    """A folder: groups requests and subfolders and carries inheritable auth/scripts."""

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset({"kind", "id", "name"})

    kind: Literal["folder"] = "folder"
    id: str
    name: str
    description: str = ""
    auth: Auth = Field(default_factory=lambda: Auth(type="inherit"))
    scripts: list[Script] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    extras: dict[str, JsonValue] = Field(default_factory=dict)


class Request(RequesterModel):
    """An HTTP request."""

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset({"kind", "id", "name"})

    kind: Literal["request"] = "request"
    id: str
    name: str
    description: str = ""
    method: str = "GET"
    url: Url
    headers: list[Header] = Field(default_factory=list)
    disabled_auto_headers: list[str] = Field(default_factory=list)
    body: Body = Field(default_factory=Body)
    auth: Auth = Field(default_factory=lambda: Auth(type="inherit"))
    scripts: list[Script] = Field(default_factory=list)
    settings: RequestSettings = Field(default_factory=RequestSettings)
    examples: list[Example] = Field(default_factory=list)
    extras: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("method")
    @classmethod
    def _upper_method(cls, value: str) -> str:
        """Methods are stored in upper case; arbitrary method names are allowed."""
        return value.strip().upper()

    @field_validator("disabled_auto_headers")
    @classmethod
    def _lower_header_names(cls, value: list[str]) -> list[str]:
        return [name.strip().lower() for name in value]


type Item = Annotated[Folder | Request, Field(discriminator="kind")]


class Collection(RequesterModel):
    """A collection: the top-level container stored as one file."""

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset({"schema_", "id", "name"})

    schema_: Literal["requester.collection/1"] = Field(
        default="requester.collection/1", alias="schema"
    )
    id: str
    name: str
    description: str = ""
    auth: Auth = Field(default_factory=lambda: Auth(type="noauth"))
    scripts: list[Script] = Field(default_factory=list)
    variables: list[Variable] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    extras: dict[str, JsonValue] = Field(default_factory=dict)


Folder.model_rebuild()
Request.model_rebuild()
Collection.model_rebuild()
