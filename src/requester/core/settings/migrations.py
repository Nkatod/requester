"""Schema migrations of ``settings.json`` (docs/DATA_MODEL.md sections 2.10.2 and 9).

A migration upgrades the raw JSON data (a ``dict``) from version ``N`` to ``N + 1``. There is
only version 1 so far, so the registry is empty; the machinery is here so that the first
format change has a place to go and a test that proves the loop works.
"""

import re
from collections.abc import Callable, Mapping
from typing import Any

from ..errors import MigrationError

__all__ = ["CURRENT_SCHEMA_VERSION", "SCHEMA_PREFIX", "Migration", "migrate_settings"]

SCHEMA_PREFIX = "requester.settings/"
CURRENT_SCHEMA_VERSION = 1

type Migration = Callable[[dict[str, Any]], dict[str, Any]]

MIGRATIONS: dict[int, Migration] = {}  # from-version -> function producing from-version + 1

_SCHEMA_RE = re.compile(re.escape(SCHEMA_PREFIX) + r"(\d+)")


def _version_of(data: Mapping[str, Any]) -> int:
    marker = data.get("schema")
    if marker is None:
        return CURRENT_SCHEMA_VERSION  # a file without ``schema`` is read with the defaults
    match = _SCHEMA_RE.fullmatch(marker) if isinstance(marker, str) else None
    if match is None:
        raise MigrationError(
            "Unknown settings schema marker",
            user_message="The settings file has an unknown format.",
        )
    return int(match.group(1))


def migrate_settings(
    data: dict[str, Any],
    *,
    current: int = CURRENT_SCHEMA_VERSION,
    migrations: Mapping[int, Migration] | None = None,
) -> dict[str, Any]:
    """Return ``data`` upgraded to schema version ``current``.

    Raises:
        MigrationError: the marker is malformed, the file is newer than ``current`` or a
            step is missing.
    """
    registry = MIGRATIONS if migrations is None else migrations
    version = _version_of(data)
    if version > current:
        raise MigrationError(
            f"Settings schema {version} is newer than supported {current}",
            user_message="The settings file was created by a newer version of Requester.",
        )
    if version < 1:
        raise MigrationError(
            "Settings schema version must be >= 1",
            user_message="The settings file has an unknown format.",
        )
    while version < current:
        step = registry.get(version)
        if step is None:
            raise MigrationError(
                f"No migration from settings schema {version}",
                user_message="Could not upgrade the settings file to the current format.",
            )
        data = step(data)
        version += 1
        data["schema"] = f"{SCHEMA_PREFIX}{version}"
    return data
