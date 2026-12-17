"""Variable scopes and the context a string is resolved against (DATA_MODEL.md section 4.1)."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Self

from ..models.variables import Variable
from .dynamic import DynamicSource

__all__ = ["MASK", "PRIORITY", "VarEntry", "VarRef", "VarScope", "VariableContext"]

MASK = "********"
"""What is shown instead of the value of a secret variable."""


class VarScope(StrEnum):
    """Where a variable lives. ``DYNAMIC`` is for ``{{$name}}`` and never overrides anything."""

    GLOBAL = "global"
    COLLECTION = "collection"
    ENVIRONMENT = "environment"
    DATA = "data"
    LOCAL = "local"
    DYNAMIC = "dynamic"


PRIORITY: tuple[VarScope, ...] = (
    VarScope.LOCAL,
    VarScope.DATA,
    VarScope.ENVIRONMENT,
    VarScope.COLLECTION,
    VarScope.GLOBAL,
)
"""Resolution order: the narrowest scope wins."""


@dataclass(slots=True, frozen=True)
class VarEntry:
    """One variable in one scope.

    ``current`` is ``None`` when no current value is set; then the initial value is used.
    A disabled entry counts as absent.
    """

    key: str
    initial: str = ""
    current: str | None = None
    enabled: bool = True
    secret: bool = False
    description: str = ""

    @property
    def value(self) -> str:
        """The effective value: current if set, otherwise initial."""
        return self.initial if self.current is None else self.current

    def __repr__(self) -> str:
        shown = MASK if self.secret else self.value
        return f"VarEntry(key={self.key!r}, value={shown!r}, enabled={self.enabled})"


@dataclass(slots=True, frozen=True)
class VarRef:
    """A found variable: its raw (not yet resolved) value and where it comes from.

    ``overridden_by`` is the narrower scope that wins over this one, ``None`` for the winner.
    For a dynamic variable ``value`` is its example. The repr masks secret values.
    """

    name: str
    value: str
    scope: VarScope
    secret: bool = False
    overridden_by: VarScope | None = None

    def __repr__(self) -> str:
        shown = MASK if self.secret else self.value
        return (
            f"VarRef(name={self.name!r}, value={shown!r}, scope={self.scope.value!r}, "
            f"secret={self.secret}, overridden_by={self.overridden_by})"
        )


@dataclass(slots=True)
class VariableContext:
    """All variable scopes visible to one resolution, plus the source of dynamic values.

    Within a scope the first enabled entry of a key wins (a disabled duplicate never hides an
    enabled one). Names are case-sensitive.
    """

    scopes: dict[VarScope, dict[str, VarEntry]] = field(default_factory=dict)
    dynamic: DynamicSource = field(default_factory=DynamicSource)

    def set_entries(self, scope: VarScope, entries: Iterable[VarEntry]) -> Self:
        """Replace the contents of ``scope`` with ``entries``."""
        if scope is VarScope.DYNAMIC:
            raise ValueError("the dynamic scope cannot hold variables")
        table: dict[str, VarEntry] = {}
        for entry in entries:
            existing = table.get(entry.key)
            if existing is None or not existing.enabled:
                table[entry.key] = entry
        self.scopes[scope] = table
        return self

    def set_variables(
        self,
        scope: VarScope,
        variables: Iterable[Variable],
        current: Mapping[str, str] | None = None,
    ) -> Self:
        """Fill ``scope`` from model variables; ``current`` maps keys to current values."""
        current = current or {}
        return self.set_entries(
            scope,
            (
                VarEntry(
                    key=v.key,
                    initial=v.value,
                    current=current.get(v.key),
                    enabled=v.enabled,
                    secret=v.type == "secret",
                    description=v.description,
                )
                for v in variables
            ),
        )

    def set_values(self, scope: VarScope, values: Mapping[str, str]) -> Self:
        """Fill ``scope`` from plain values (data row, local variables)."""
        return self.set_entries(scope, (VarEntry(key=k, initial=v) for k, v in values.items()))

    def set_local(self, key: str, value: str) -> Self:
        """Set a local (per-execution) variable."""
        table = self.scopes.setdefault(VarScope.LOCAL, {})
        table[key] = VarEntry(key=key, initial=value)
        return self

    def entry(self, scope: VarScope, name: str) -> VarEntry | None:
        """The enabled entry ``name`` in ``scope``, if any."""
        found = self.scopes.get(scope, {}).get(name)
        return found if found is not None and found.enabled else None
