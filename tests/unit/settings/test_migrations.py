"""Settings schema migrations."""

from typing import Any

import pytest

from requester.core.errors import MigrationError
from requester.core.settings import CURRENT_SCHEMA_VERSION, migrate_settings


def test_current_version_passes_through_unchanged() -> None:
    data = {"schema": "requester.settings/1", "general": {"verify_ssl": False}}
    assert migrate_settings(dict(data)) == data


def test_missing_schema_is_treated_as_current() -> None:
    assert migrate_settings({"general": {}}) == {"general": {}}


def test_steps_run_in_order_and_update_the_marker() -> None:
    def to_2(data: dict[str, Any]) -> dict[str, Any]:
        return {**data, "steps": [*data.get("steps", []), "1->2"]}

    def to_3(data: dict[str, Any]) -> dict[str, Any]:
        return {**data, "steps": [*data.get("steps", []), "2->3"]}

    result = migrate_settings(
        {"schema": "requester.settings/1"}, current=3, migrations={1: to_2, 2: to_3}
    )
    assert result == {"schema": "requester.settings/3", "steps": ["1->2", "2->3"]}


def test_only_missing_steps_are_applied() -> None:
    calls: list[int] = []

    def to_3(data: dict[str, Any]) -> dict[str, Any]:
        calls.append(2)
        return dict(data)

    result = migrate_settings({"schema": "requester.settings/2"}, current=3, migrations={2: to_3})
    assert calls == [2]
    assert result["schema"] == "requester.settings/3"


def test_missing_step_is_an_error() -> None:
    with pytest.raises(MigrationError):
        migrate_settings({"schema": "requester.settings/1"}, current=2, migrations={})


def test_newer_file_is_an_error() -> None:
    with pytest.raises(MigrationError, match="newer"):
        migrate_settings({"schema": f"requester.settings/{CURRENT_SCHEMA_VERSION + 1}"})


@pytest.mark.parametrize("marker", ["requester.settings/0", "requester.settings/x", "nope", 1, []])
def test_bad_markers_are_errors(marker: object) -> None:
    with pytest.raises(MigrationError):
        migrate_settings({"schema": marker})
