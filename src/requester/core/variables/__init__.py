"""Variable engine: scopes, ``{{...}}`` resolution and dynamic variables (docs/DATA_MODEL.md 4)."""

from .context import MASK, PRIORITY, VarEntry, VariableContext, VarRef, VarScope
from .dynamic import (
    DynamicSource,
    DynamicVariable,
    all_dynamic,
    generate,
    get_dynamic,
)
from .resolver import (
    MAX_DEPTH,
    Resolved,
    ResolveWarning,
    VariableInfo,
    list_variables,
    lookup,
    resolve,
)

__all__ = [
    "MASK",
    "MAX_DEPTH",
    "PRIORITY",
    "DynamicSource",
    "DynamicVariable",
    "ResolveWarning",
    "Resolved",
    "VarEntry",
    "VarRef",
    "VarScope",
    "VariableContext",
    "VariableInfo",
    "all_dynamic",
    "generate",
    "get_dynamic",
    "list_variables",
    "lookup",
    "resolve",
]
