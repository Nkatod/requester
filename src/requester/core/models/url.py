"""URL, query/path parameters and headers (docs/DATA_MODEL.md section 2.2)."""

from pydantic import Field

from .base import RequesterModel

__all__ = ["Header", "PathVariable", "QueryParam", "Url"]


class QueryParam(RequesterModel):
    """A query parameter. ``value=None`` means ``?flag`` without ``=``."""

    key: str
    value: str | None
    description: str = ""
    enabled: bool = True


class PathVariable(RequesterModel):
    """A ``:name`` path variable and its value."""

    key: str
    value: str = ""
    description: str = ""


class Header(RequesterModel):
    """A request/response header."""

    key: str
    value: str
    description: str = ""
    enabled: bool = True


class Url(RequesterModel):
    """A request URL.

    ``raw`` is the URL as typed (with ``{{vars}}``) and contains only enabled query
    parameters; ``query`` is the source of truth for query parameters including disabled
    ones. Keeping them in sync is the job of ``core.urlkit`` (T-010).
    """

    raw: str
    query: list[QueryParam] = Field(default_factory=list)
    path_variables: list[PathVariable] = Field(default_factory=list)
