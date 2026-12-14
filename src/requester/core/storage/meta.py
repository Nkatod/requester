"""Workspace metadata file ``requester.workspace.json`` (docs/DATA_MODEL.md section 3)."""

from datetime import UTC, datetime
from typing import ClassVar, Literal

from pydantic import Field

from ..models.base import RequesterModel

__all__ = ["WORKSPACE_FILE", "WorkspaceInfo", "utc_now_iso"]

WORKSPACE_FILE = "requester.workspace.json"


def utc_now_iso() -> str:
    """Current time as ISO 8601 UTC with a ``Z`` suffix (seconds precision)."""
    return datetime.now(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


class WorkspaceInfo(RequesterModel):
    """Content of ``requester.workspace.json``: identity and the order of the sidebar lists."""

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset({"schema_", "id", "name"})

    schema_: Literal["requester.workspace/1"] = Field(
        default="requester.workspace/1", alias="schema"
    )
    id: str
    name: str
    created_at: str
    collections_order: list[str] = Field(default_factory=list)
    environments_order: list[str] = Field(default_factory=list)
