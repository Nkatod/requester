"""Loading a persisted document: read, migrate, validate (docs/DATA_MODEL.md section 9)."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import MigrationError, StorageError, ValidationError
from ..models.base import RequesterModel
from ..models.serialization import from_json
from .atomic import read_bytes
from .migrations import MigrationRegistry, format_schema, parse_schema

__all__ = ["LoadedDocument", "load_document"]


@dataclass(slots=True, frozen=True)
class LoadedDocument[T: RequesterModel]:
    """Result of :func:`load_document`.

    ``version`` is the schema version found on disk. ``migrated`` means it was older and the
    model was upgraded in memory (the file changes on the next save, the old one goes to
    ``.bak``). ``read_only`` means the file is from a newer application version.
    """

    model: T
    version: int
    migrated: bool = False
    read_only: bool = False


def load_document[T: RequesterModel](
    path: Path, kind: str, model_type: type[T], registry: MigrationRegistry
) -> LoadedDocument[T]:
    """Read ``path`` and return its model, migrating older formats in memory.

    A file of a newer version than the application knows is returned with ``read_only=True``
    when it still fits the current model; otherwise it is an error.

    Raises:
        StorageError: unreadable file, invalid JSON/data or a file of another kind.
        MigrationError: the file is older and cannot be upgraded.
    """
    try:
        return _load(path, kind, model_type, registry)
    except RecursionError, MemoryError:
        # Absurdly nested or huge content: one bad file must not break opening the workspace.
        raise StorageError(
            f"{path.name} is too deeply nested or too large",
            path=path,
            user_message="The file is too complex to be read.",
        ) from None


def _load[T: RequesterModel](
    path: Path, kind: str, model_type: type[T], registry: MigrationRegistry
) -> LoadedDocument[T]:
    raw = read_bytes(path)
    current = registry.current_version(kind)
    try:
        # Fast path: the file is of the current version (the model validates ``schema``).
        return LoadedDocument(from_json(raw, model_type), current)
    except ValidationError as first:
        failure = first
    data = _parse_object(raw, path)
    found = parse_schema(data.get("schema"))
    if found is None or found[0] != kind:
        raise StorageError(
            f"{path.name} is not a {kind} file",
            path=path,
            user_message="The file has an unknown format.",
        )
    version = found[1]
    if version == current:
        raise _invalid(path, failure)
    if version > current:
        data["schema"] = format_schema(kind, current)
        try:
            model = from_json(json.dumps(data), model_type)
        except ValidationError:
            raise StorageError(
                f"{path.name} was created by a newer version",
                path=path,
                user_message="The file was created by a newer version of Requester "
                "and cannot be opened.",
            ) from None
        return LoadedDocument(model, version, read_only=True)
    try:
        migrated = registry.migrate(kind, data, version)
        model = from_json(json.dumps(migrated), model_type)
    except MigrationError as exc:
        exc.path = path
        raise
    except ValidationError as exc:
        raise MigrationError(
            f"Migrated {path.name} is invalid: {exc.message}",
            path=path,
            details=exc.details,
        ) from None
    return LoadedDocument(model, version, migrated=True)


def _parse_object(raw: bytes, path: Path) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except ValueError:
        raise StorageError(
            f"{path.name} is not valid JSON",
            path=path,
            user_message="The file is not valid JSON.",
        ) from None
    if not isinstance(data, dict):
        raise StorageError(
            f"{path.name} is not a JSON object",
            path=path,
            user_message="The file has an unknown format.",
        )
    return data


def _invalid(path: Path, error: ValidationError) -> StorageError:
    return StorageError(
        f"{path.name} is invalid: {error.message}",
        path=path,
        user_message=error.user_message,
        details=error.details,
    )
