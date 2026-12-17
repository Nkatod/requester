"""apply_patch / changed_sections."""

import pytest

from requester.core.errors import ValidationError
from requester.core.models import AppSettings
from requester.core.settings import apply_patch, changed_sections, section_names


def test_patch_changes_only_the_given_fields() -> None:
    base = AppSettings()
    new = apply_patch(base, {"appearance": {"theme": "light"}})
    assert new.appearance.theme == "light"
    assert new.appearance.ui_font_size == base.appearance.ui_font_size
    assert new.general == base.general
    assert base.appearance.theme == "dark"  # the original is untouched


def test_top_level_scalars_and_lists_are_replaced() -> None:
    base = apply_patch(AppSettings(), {"recent_workspaces": ["a", "b"], "last_workspace": "a"})
    new = apply_patch(base, {"recent_workspaces": ["c"], "last_workspace": None})
    assert new.recent_workspaces == ["c"]
    assert new.last_workspace is None


def test_dict_fields_are_merged_by_key() -> None:
    base = apply_patch(AppSettings(), {"ui": {"splitters": {"main": [1, 2], "side": [3]}}})
    new = apply_patch(base, {"ui": {"splitters": {"main": [5, 6]}}})
    assert new.ui.splitters == {"main": [5, 6], "side": [3]}


def test_none_can_clear_an_optional_field() -> None:
    base = apply_patch(AppSettings(), {"general": {"working_directory": "C:/work"}})
    assert (
        apply_patch(base, {"general": {"working_directory": None}}).general.working_directory
        is None
    )


@pytest.mark.parametrize(
    "patch",
    [
        {"bogus": 1},
        {"general": {"bogus": 1}},
        {"general": {"verify_ssl": "maybe"}},
        {"appearance": {"theme": "neon"}},
        {"general": {"script_timeout_ms": -1}},
        {"general": 5},
    ],
)
def test_invalid_patch_raises_and_changes_nothing(patch: dict[str, object]) -> None:
    base = AppSettings()
    with pytest.raises(ValidationError):
        apply_patch(base, patch)
    assert base == AppSettings()


def test_changed_sections_lists_differing_sections_in_field_order() -> None:
    old = AppSettings()
    new = apply_patch(old, {"ui": {"sidebar_collapsed": True}, "general": {"verify_ssl": False}})
    assert changed_sections(old, new) == ["general", "ui"]
    assert changed_sections(old, old.model_copy(deep=True)) == []


def test_section_names_exclude_schema() -> None:
    names = section_names()
    assert "schema_" not in names
    assert {"general", "editor", "appearance", "proxy", "ui", "last_workspace"} <= set(names)
