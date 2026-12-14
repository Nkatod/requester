"""Request body (docs/DATA_MODEL.md section 2.3).

Data of all modes is stored simultaneously: switching the mode does not lose it.
"""

from typing import Literal

from pydantic import Field

from .base import RequesterModel

__all__ = ["Body", "BodyMode", "FormField", "KeyValue", "RawLanguage"]

type BodyMode = Literal["none", "raw", "urlencoded", "formdata", "binary"]
type RawLanguage = Literal["text", "json", "xml", "html", "javascript"]


class KeyValue(RequesterModel):
    """A key/value row of an urlencoded body."""

    key: str
    value: str
    description: str = ""
    enabled: bool = True


class FormField(RequesterModel):
    """A multipart/form-data field: text (``value``) or file (``src`` paths)."""

    key: str
    type: Literal["text", "file"] = "text"
    value: str = ""
    src: list[str] = Field(default_factory=list)
    content_type: str | None = None
    description: str = ""
    enabled: bool = True


class Body(RequesterModel):
    """Request body with data for every mode."""

    mode: BodyMode = "none"
    raw: str = ""
    raw_language: RawLanguage = "json"
    urlencoded: list[KeyValue] = Field(default_factory=list)
    formdata: list[FormField] = Field(default_factory=list)
    binary_src: str | None = None
