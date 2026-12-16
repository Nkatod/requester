"""File model of ``.local/state.json`` (docs/DATA_MODEL.md section 3, 4.1)."""

from typing import ClassVar, Literal

from pydantic import Field

from ..models.base import RequesterModel

__all__ = ["LOCAL_STATE_FILE", "LOCAL_STATE_KIND", "LocalState"]

LOCAL_STATE_FILE = "state.json"
LOCAL_STATE_KIND = "local-state"


class LocalState(RequesterModel):
    """Content of ``state.json``: everything that is local to this machine.

    ``current_values`` maps a scope key (``globals``, ``environment:<id>``, ``collection:<id>``)
    to ``{variable name: current value}``. Values of secret variables are never written here:
    ``secret_current`` only lists their *names* (the values live in the ``SecretStore``).
    """

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset({"schema_"})

    schema_: Literal["requester.local-state/1"] = Field(
        default="requester.local-state/1", alias="schema"
    )
    active_environment_id: str | None = None
    current_values: dict[str, dict[str, str]] = Field(default_factory=dict)
    secret_current: dict[str, list[str]] = Field(default_factory=dict)
    tree_expanded: list[str] = Field(default_factory=list)
    cookie_allowlist: list[str] = Field(default_factory=list)
