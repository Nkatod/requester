"""Variable resolution for one preparation: collects unresolved names, warnings and secrets.

:class:`TextResolver` wraps :func:`requester.core.variables.resolve` so that every place of a
request (URL, headers, body, auth fields...) is resolved against the same context and the
results are accumulated: the names that stayed unresolved, the resolver warnings and the
*values* of secret variables (needed later to mask them in the displayed request).

Nothing here puts a value into a log line, an exception or a ``repr``.
"""

import re

from ..variables import ResolveWarning, VariableContext, VarRef, resolve

__all__ = ["TextResolver", "is_secret_auth_key"]

# Auth config keys that hold secrets besides everything containing "password" / "secret".
# (Same rule as ``core.history.Masker``; kept here so that ``prepare`` does not reach into a
# private helper of another package.)
_SECRET_AUTH_KEYS = frozenset(
    {"token", "access_token", "refresh_token", "value", "code_verifier", "passphrase", "opaque"}
)
_DYNAMIC_REFERENCE = re.compile(r"\{\{\$[^{}]*\}\}")


def is_secret_auth_key(key: str) -> bool:
    """Whether the auth config field ``key`` holds a secret (password, token, API key value...)."""
    lowered = key.lower()
    return lowered in _SECRET_AUTH_KEYS or "password" in lowered or "secret" in lowered


class TextResolver:
    """Callable ``str -> str`` that resolves ``{{vars}}`` and remembers what happened.

    Use one instance for the whole preparation of a request. ``unresolved`` lists unknown names
    in order of first appearance (no duplicates); ``warnings`` the resolver warnings (cycle,
    depth, limit; names only); :meth:`secret_values` the values of secret variables that were
    substituted, resolved to their final text, plus everything passed to :meth:`add_secret`.
    """

    def __init__(self, ctx: VariableContext) -> None:
        self._ctx = ctx
        self._unresolved: dict[str, None] = {}
        self._warnings: dict[tuple[str, str], ResolveWarning] = {}
        self._secret_refs: dict[str, VarRef] = {}
        self._extra_secrets: dict[str, None] = {}

    def __call__(self, text: str) -> str:
        """Return ``text`` with every resolvable ``{{name}}`` replaced."""
        if "{{" not in text:
            return text
        result = resolve(text, self._ctx)
        for name in result.unresolved:
            self._unresolved.setdefault(name, None)
        for warning in result.warnings:
            self._warnings.setdefault((warning.kind, warning.name), warning)
        for ref in result.used:
            if ref.secret:
                self._secret_refs.setdefault(ref.name, ref)
        return result.text

    def __repr__(self) -> str:
        return (
            f"TextResolver(unresolved={list(self._unresolved)!r}, "
            f"warnings={len(self._warnings)}, secrets={len(self._secret_refs)})"
        )

    @property
    def unresolved(self) -> list[str]:
        """Names of variables that could not be resolved, in order of first appearance."""
        return list(self._unresolved)

    @property
    def warnings(self) -> list[ResolveWarning]:
        """Distinct resolver warnings collected so far."""
        return list(self._warnings.values())

    def add_secret(self, value: str) -> None:
        """Register a value that must never be shown (a derived token, a literal password...)."""
        if value:
            self._extra_secrets.setdefault(value, None)

    def secret_values(self) -> list[str]:
        """Values to mask: used secret variables (fully resolved) and registered secrets.

        A secret whose value contains a dynamic variable (``{{$randomInt}}``) is generated anew
        on every resolution, so its resolved text cannot be recovered; the text around the
        generated part is still masked as far as it is stable.
        """
        values: dict[str, None] = {}
        for ref in self._secret_refs.values():
            if ref.value:
                values.setdefault(ref.value, None)
            if "{{" in ref.value and not _DYNAMIC_REFERENCE.search(ref.value):
                final = resolve(ref.value, self._ctx).text
                if final:
                    values.setdefault(final, None)
        values.update(self._extra_secrets)
        return list(values)
