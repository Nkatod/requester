"""Resolving ``{{name}}`` references (docs/DATA_MODEL.md section 4.2).

Rules: the narrowest scope wins; disabled variables are absent; values may contain further
references (depth <= 10); a cycle or too deep a chain leaves the reference as is and adds a
warning; unresolved references stay in the text literally; ``{{$name}}`` is generated anew
on every occurrence. Expansions of the same plain variable are reused within one call, and a
budget (number of expansions, size of the substituted text) stops exponential blow-up.

Nothing here puts a variable *value* into a log line or an exception: only names.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from .context import MASK, PRIORITY, VariableContext, VarRef, VarScope
from .dynamic import all_dynamic, get_dynamic

__all__ = [
    "MAX_DEPTH",
    "MAX_EXPANSIONS",
    "MAX_OUTPUT_CHARS",
    "ResolveWarning",
    "Resolved",
    "VariableInfo",
    "list_variables",
    "lookup",
    "resolve",
]

logger = logging.getLogger(__name__)

MAX_DEPTH = 10
MAX_EXPANSIONS = 20_000
"""Safety net: how many variable values one ``resolve`` call may expand (cache hits are free)."""
MAX_OUTPUT_CHARS = 32 * 1024 * 1024
"""Safety net: total size of the substituted text of one ``resolve`` call (nested counted)."""
_REFERENCE = re.compile(r"\{\{([^{}]+)\}\}")


@dataclass(slots=True, frozen=True)
class ResolveWarning:
    """A problem that did not stop resolution.

    ``cycle``: the reference leads back to a variable being expanded; ``depth``: the chain is
    deeper than the limit; ``limit``: the expansion budget (number of expansions or total size
    of the substituted text) is exhausted. In all cases the reference stays in the text as is.
    """

    kind: Literal["cycle", "depth", "limit"]
    name: str
    chain: tuple[str, ...]

    @property
    def message(self) -> str:
        """Human-readable text (names only, never values)."""
        path = " -> ".join((*self.chain, self.name))
        match self.kind:
            case "cycle":
                return f"Circular variable reference: {path}"
            case "depth":
                return f"Variable references are nested too deeply: {path}"
            case "limit":
                return f"Variable expansion is too large, left as is: {path}"


@dataclass(slots=True)
class Resolved:
    """Result of :func:`resolve`.

    ``text`` may contain secret values; ``used`` lists each distinct non-dynamic variable that
    was substituted; ``unresolved`` lists unknown names in order of first appearance (without
    duplicates); ``dynamic`` lists the dynamic variables that were generated.
    """

    text: str
    unresolved: list[str] = field(default_factory=list)
    used: list[VarRef] = field(default_factory=list)
    warnings: list[ResolveWarning] = field(default_factory=list)
    dynamic: list[str] = field(default_factory=list)

    def __repr__(self) -> str:
        shown = MASK if any(ref.secret for ref in self.used) else self.text
        return (
            f"Resolved(text={shown!r}, unresolved={self.unresolved!r}, "
            f"used={[ref.name for ref in self.used]!r}, warnings={self.warnings!r})"
        )


@dataclass(slots=True, frozen=True)
class VariableInfo:
    """One row of the autocompletion list. ``value`` is masked for secrets."""

    name: str
    value: str
    scope: VarScope
    secret: bool
    description: str
    overridden_by: VarScope | None = None


def _effective(name: str, ctx: VariableContext) -> VarRef | None:
    for scope in PRIORITY:
        table = ctx.scopes.get(scope)
        if table is None:
            continue
        entry = table.get(name)
        if entry is not None and entry.enabled:
            return VarRef(name, entry.value, scope, entry.secret)
    return None


def lookup(name: str, ctx: VariableContext, *, scope: VarScope | None = None) -> VarRef | None:
    """Find a variable.

    Without ``scope``: the winning (narrowest) enabled variable, or a dynamic variable (whose
    ``value`` is then its example). With ``scope``: the enabled variable of that very scope with
    ``overridden_by`` set to the narrower scope that hides it (``None`` if it is not hidden).
    """
    if scope is None:
        dynamic = get_dynamic(name) if name.startswith("$") else None
        if dynamic is not None:
            return VarRef(name, dynamic.example, VarScope.DYNAMIC)
        return _effective(name, ctx)
    if scope is VarScope.DYNAMIC:
        dynamic = get_dynamic(name)
        return None if dynamic is None else VarRef(name, dynamic.example, VarScope.DYNAMIC)
    entry = ctx.entry(scope, name)
    if entry is None:
        return None
    winner = _effective(name, ctx)
    hidden_by = winner.scope if winner is not None and winner.scope is not scope else None
    return VarRef(name, entry.value, scope, entry.secret, overridden_by=hidden_by)


@dataclass(slots=True)
class _State:
    ctx: VariableContext
    max_depth: int
    expansions_left: int
    chars_left: int
    unresolved: dict[str, None] = field(default_factory=dict)
    used: dict[str, VarRef] = field(default_factory=dict)
    warnings: dict[tuple[str, str], ResolveWarning] = field(default_factory=dict)
    dynamic: dict[str, None] = field(default_factory=dict)
    # Counts every event that makes an expansion depend on its surroundings or on chance
    # (a dynamic value generated, a cycle/depth/limit hit). An expansion during which it did
    # not change is "pure" and may be reused for the same name: name -> (text, height), where
    # height is the number of nested variable levels below the value.
    impure: int = 0
    cache: dict[str, tuple[str, int]] = field(default_factory=dict)


def _expand(text: str, state: _State, depth: int, stack: tuple[str, ...]) -> tuple[str, int]:
    """Expand ``text`` found at ``depth``; return it with its nesting height."""
    if "{{" not in text:
        return text, 0
    height = 0

    def substitute(match: re.Match[str]) -> str:
        nonlocal height
        name = match.group(1)
        if name.startswith("$"):
            dynamic = get_dynamic(name)
            if dynamic is not None:
                state.impure += 1
                state.dynamic[name] = None
                return dynamic.generate(state.ctx.dynamic)
        ref = _effective(name, state.ctx)
        if ref is None:
            state.unresolved[name] = None
            return match.group(0)
        if name in stack:
            _warn(state, "cycle", name, stack)
            return match.group(0)
        if depth + 1 > state.max_depth:
            _warn(state, "depth", name, stack)
            return match.group(0)
        cached = state.cache.get(name)
        if cached is not None and depth + 1 + cached[1] <= state.max_depth:
            value, below = cached
        else:
            if state.expansions_left <= 0:
                _warn(state, "limit", name, stack)
                return match.group(0)
            state.expansions_left -= 1
            before = state.impure
            value, below = _expand(ref.value, state, depth + 1, (*stack, name))
            if state.impure == before:
                state.cache[name] = (value, below)
        if len(value) > state.chars_left:
            _warn(state, "limit", name, stack)
            return match.group(0)
        state.chars_left -= len(value)
        state.used.setdefault(name, ref)
        height = max(height, below + 1)
        return value

    return _REFERENCE.sub(substitute, text), height


def _warn(
    state: _State, kind: Literal["cycle", "depth", "limit"], name: str, stack: tuple[str, ...]
) -> None:
    state.impure += 1
    key = (kind, name)
    if key not in state.warnings:
        warning = ResolveWarning(kind, name, stack)
        state.warnings[key] = warning
        logger.warning("%s", warning.message)


def resolve(
    text: str,
    ctx: VariableContext,
    *,
    max_depth: int = MAX_DEPTH,
    max_expansions: int = MAX_EXPANSIONS,
    max_chars: int = MAX_OUTPUT_CHARS,
) -> Resolved:
    """Replace every ``{{name}}`` in ``text`` by its value from ``ctx``.

    ``max_expansions`` and ``max_chars`` are a safety net against exponential blow-up (values
    that reference each other many times); when exceeded the reference stays literal and a
    ``limit`` warning is added. Expansions of the same non-dynamic variable are reused within
    one call, so ordinary data never gets near the limits.
    """
    state = _State(ctx, max_depth, max_expansions, max_chars)
    result, _ = _expand(text, state, 0, ())
    return Resolved(
        text=result,
        unresolved=list(state.unresolved),
        used=list(state.used.values()),
        warnings=list(state.warnings.values()),
        dynamic=list(state.dynamic),
    )


def list_variables(ctx: VariableContext, *, include_dynamic: bool = True) -> list[VariableInfo]:
    """Variables for autocompletion: one row per name (the winning scope), secrets masked.

    Sorted by name; dynamic variables (their ``value`` is an example) come last.
    """
    names: set[str] = set()
    for table in ctx.scopes.values():
        names.update(table)
    rows: list[VariableInfo] = []
    for name in sorted(names):
        ref = _effective(name, ctx)
        if ref is None:
            continue
        entry = ctx.entry(ref.scope, name)
        rows.append(
            VariableInfo(
                name=name,
                value=MASK if ref.secret else ref.value,
                scope=ref.scope,
                secret=ref.secret,
                description=entry.description if entry is not None else "",
            )
        )
    if include_dynamic:
        rows.extend(
            VariableInfo(v.name, v.example, VarScope.DYNAMIC, False, v.description)
            for v in all_dynamic()
        )
    return rows
