"""Migration registry (DATA_MODEL.md section 9) and schema bookkeeping."""

from typing import Any

import pytest

from requester.core.errors import MigrationError
from requester.core.models import Collection, Environment, Globals
from requester.core.storage import MIGRATIONS, MigrationRegistry, WorkspaceInfo
from requester.core.storage.migrations import CURRENT_VERSIONS, format_schema, parse_schema


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("requester.collection/1", ("collection", 1)),
        ("requester.local-state/12", ("local-state", 12)),
        ("requester.collection/0", ("collection", 0)),
        ("requester.collection", None),
        ("postman.collection/1", None),
        ("requester.collection/x", None),
        (1, None),
        (None, None),
    ],
)
def test_parse_schema(value: object, expected: tuple[str, int] | None) -> None:
    assert parse_schema(value) == expected


def test_format_schema_roundtrip() -> None:
    assert parse_schema(format_schema("environment", 3)) == ("environment", 3)


def test_current_versions_match_the_models() -> None:
    models = {
        "collection": Collection(id="c", name="c"),
        "environment": Environment(id="e", name="e"),
        "globals": Globals(),
        "workspace": WorkspaceInfo(id="w", name="w", created_at="2026-01-01T00:00:00Z"),
    }
    assert set(models) == set(CURRENT_VERSIONS)
    for kind, model in models.items():
        assert model.schema_ == format_schema(kind, CURRENT_VERSIONS[kind])


def test_builtin_registry_has_no_steps_yet() -> None:
    assert MIGRATIONS.current_version("collection") == 1
    with pytest.raises(MigrationError):
        MIGRATIONS.migrate("collection", {"schema": "requester.collection/0"}, 0)


def test_dummy_v0_to_v1_step_is_applied_and_schema_is_bumped() -> None:
    registry = MigrationRegistry({"collection": 1})

    @registry.register("collection", 0)
    def migrate_collection_0_to_1(data: dict[str, Any]) -> dict[str, Any]:
        data["name"] = data.pop("title")
        return data

    result = registry.migrate(
        "collection", {"schema": "requester.collection/0", "id": "c1", "title": "Old"}, 0
    )
    assert result == {"schema": "requester.collection/1", "id": "c1", "name": "Old"}


def test_steps_run_in_sequence() -> None:
    registry = MigrationRegistry({"thing": 3})
    seen: list[int] = []

    for version in (0, 1, 2):

        @registry.register("thing", version)
        def step(data: dict[str, Any], version: int = version) -> dict[str, Any]:
            seen.append(version)
            return data

    registry.migrate("thing", {}, 0)
    assert seen == [0, 1, 2]
    seen.clear()
    registry.migrate("thing", {}, 2)
    assert seen == [2]


def test_current_version_needs_no_steps() -> None:
    registry = MigrationRegistry({"collection": 1})
    data = {"schema": "requester.collection/1"}
    assert registry.migrate("collection", data, 1) == data


def test_missing_step_is_a_migration_error() -> None:
    registry = MigrationRegistry({"collection": 2})
    registry.register("collection", 1)(lambda data: data)
    with pytest.raises(MigrationError):
        registry.migrate("collection", {}, 0)


def test_failing_step_is_a_migration_error_without_leaking_content() -> None:
    registry = MigrationRegistry({"collection": 1})

    @registry.register("collection", 0)
    def broken(data: dict[str, Any]) -> dict[str, Any]:
        raise KeyError("secret-token-value")

    with pytest.raises(MigrationError) as caught:
        registry.migrate("collection", {}, 0)
    assert "secret-token-value" not in str(caught.value)
    assert "secret-token-value" not in caught.value.details
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


def test_double_registration_is_rejected() -> None:
    registry = MigrationRegistry({"collection": 2})
    registry.register("collection", 0)(lambda data: data)
    with pytest.raises(ValueError, match="already registered"):
        registry.register("collection", 0)(lambda data: data)


def test_unknown_kind_is_a_migration_error() -> None:
    with pytest.raises(MigrationError):
        MigrationRegistry({}).current_version("collection")


def test_declare_sets_current_version() -> None:
    registry = MigrationRegistry({})
    registry.declare("local-state", 1)
    assert registry.current_version("local-state") == 1


def test_step_returning_a_non_dict_is_a_migration_error() -> None:
    registry = MigrationRegistry({"collection": 1})
    registry.register("collection", 0)(lambda data: [data])  # type: ignore[arg-type, return-value]
    with pytest.raises(MigrationError):
        registry.migrate("collection", {}, 0)
