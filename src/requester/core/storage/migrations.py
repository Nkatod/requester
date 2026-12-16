"""Schema versions and the migration registry (docs/DATA_MODEL.md section 9).

Every persisted file carries ``"schema": "requester.<kind>/<N>"``. A migration step is a function
``migrate_<kind>_<N>_to_<N+1>(data) -> data`` registered for ``(kind, N)``; the registry applies
the steps one after another and updates the ``schema`` value itself.
"""

import re
from collections.abc import Callable, Mapping
from typing import Any

from ..errors import MigrationError

__all__ = [
    "CURRENT_VERSIONS",
    "MIGRATIONS",
    "MigrationRegistry",
    "MigrationStep",
    "format_schema",
    "parse_schema",
]

type MigrationStep = Callable[[dict[str, Any]], dict[str, Any]]

#: Current schema version of every file kind this package knows.
CURRENT_VERSIONS: Mapping[str, int] = {
    "workspace": 1,
    "collection": 1,
    "environment": 1,
    "globals": 1,
}

_SCHEMA_RE = re.compile(r"requester\.([a-z][a-z0-9-]*)/(\d+)")


def parse_schema(value: object) -> tuple[str, int] | None:
    """Split ``"requester.collection/1"`` into ``("collection", 1)``; ``None`` if malformed."""
    if not isinstance(value, str):
        return None
    match = _SCHEMA_RE.fullmatch(value)
    if match is None:
        return None
    return match.group(1), int(match.group(2))


def format_schema(kind: str, version: int) -> str:
    """Inverse of :func:`parse_schema`."""
    return f"requester.{kind}/{version}"


class MigrationRegistry:
    """Current versions per file kind plus the migration steps between them."""

    def __init__(self, current: Mapping[str, int] | None = None) -> None:
        self._current: dict[str, int] = dict(CURRENT_VERSIONS if current is None else current)
        self._steps: dict[tuple[str, int], MigrationStep] = {}

    def declare(self, kind: str, current_version: int) -> None:
        """Declare (or change) the current version of a file kind."""
        self._current[kind] = current_version

    def current_version(self, kind: str) -> int:
        """Current version of ``kind``; unknown kinds raise :class:`MigrationError`."""
        try:
            return self._current[kind]
        except KeyError:
            raise MigrationError(f"Unknown file kind {kind!r}") from None

    def register(self, kind: str, from_version: int) -> Callable[[MigrationStep], MigrationStep]:
        """Decorator: register the step ``from_version -> from_version + 1`` for ``kind``."""

        def decorator(step: MigrationStep) -> MigrationStep:
            key = (kind, from_version)
            if key in self._steps:
                raise ValueError(f"Migration {kind} {from_version} is already registered")
            self._steps[key] = step
            return step

        return decorator

    def migrate(self, kind: str, data: dict[str, Any], from_version: int) -> dict[str, Any]:
        """Bring ``data`` of version ``from_version`` to the current version of ``kind``.

        Raises:
            MigrationError: a step is missing or a step failed.
        """
        target = self.current_version(kind)
        version = from_version
        while version < target:
            step = self._steps.get((kind, version))
            if step is None:
                raise MigrationError(
                    f"No migration for {kind} {version} -> {version + 1}",
                    user_message="This file is too old and cannot be upgraded.",
                )
            try:
                result = step(data)
                if not isinstance(result, dict):
                    raise MigrationError(
                        f"Migration {kind} {version} -> {version + 1} returned "
                        f"{type(result).__name__}, not a dict"
                    )
                data = result
            except MigrationError:
                raise
            except Exception as exc:
                # Not chained to the cause: it may quote file content.
                raise MigrationError(
                    f"Migration {kind} {version} -> {version + 1} failed: {type(exc).__name__}"
                ) from None
            version += 1
            data["schema"] = format_schema(kind, version)
        return data


#: Registry with the built-in steps (none yet: every format is at version 1).
MIGRATIONS = MigrationRegistry()
