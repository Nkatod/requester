"""Saved examples of a request (docs/DATA_MODEL.md section 2.8)."""

from typing import ClassVar

from pydantic import Field, field_validator

from .base import RequesterModel
from .body import Body, RawLanguage
from .url import Header, Url

__all__ = ["Example", "ExampleRequest", "ExampleResponse"]


class ExampleRequest(RequesterModel):
    """Snapshot of the request an example was made for."""

    method: str = "GET"
    url: Url
    headers: list[Header] = Field(default_factory=list)
    body: Body = Field(default_factory=Body)

    @field_validator("method")
    @classmethod
    def _upper_method(cls, value: str) -> str:
        return value.strip().upper()


class ExampleResponse(RequesterModel):
    """Snapshot of a response."""

    status: int = Field(ge=0)
    reason: str = ""
    headers: list[Header] = Field(default_factory=list)
    body: str = ""
    body_language: RawLanguage = "text"


class Example(RequesterModel):
    """A named request/response pair saved with a request."""

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset({"id", "name"})

    id: str
    name: str
    request: ExampleRequest
    response: ExampleResponse
