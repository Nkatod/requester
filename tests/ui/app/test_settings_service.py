"""SettingsService: get/update/changed, debounced persistence, broken files."""

import json
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from requester.app.services.settings_service import SettingsService
from requester.core.errors import StorageError, ValidationError
from requester.core.models import AppSettings
from requester.core.settings import SettingsStore


@pytest.fixture
def settings_path(tmp_path: Path) -> Path:
    return tmp_path / "cfg" / "settings.json"


def make_service(path: Path, delay: int = 0) -> SettingsService:
    return SettingsService(SettingsStore(path), save_delay_ms=delay)


def on_disk(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_first_start_creates_settings_file_with_defaults(settings_path: Path) -> None:
    service = make_service(settings_path)
    assert service.get() == AppSettings()
    assert on_disk(settings_path) == {"schema": "requester.settings/1"}
    assert service.load_warning is None


def test_get_returns_an_independent_copy(settings_path: Path) -> None:
    service = make_service(settings_path)
    copy = service.get()
    copy.appearance.theme = "light"
    assert service.get().appearance.theme == "dark"


def test_update_changes_value_and_emits_changed_per_section(
    settings_path: Path, qtbot: QtBot
) -> None:
    service = make_service(settings_path)
    seen: list[str] = []
    service.changed.connect(seen.append)
    service.update({"appearance": {"theme": "light"}, "general": {"verify_ssl": False}})
    assert service.get().appearance.theme == "light"
    assert service.get().general.verify_ssl is False
    assert seen == ["general", "appearance"]  # AppSettings field order


def test_unchanged_update_emits_nothing_and_does_not_write(settings_path: Path) -> None:
    service = make_service(settings_path)
    seen: list[str] = []
    service.changed.connect(seen.append)
    mtime = settings_path.stat().st_mtime_ns
    service.update({"appearance": {"theme": "dark"}})  # already the default
    assert seen == []
    assert settings_path.stat().st_mtime_ns == mtime


def test_invalid_update_raises_and_changes_nothing(settings_path: Path) -> None:
    service = make_service(settings_path)
    seen: list[str] = []
    service.changed.connect(seen.append)
    with pytest.raises(ValidationError):
        service.update({"appearance": {"theme": "neon"}})
    with pytest.raises(ValidationError):
        service.update({"nonsense": 1})
    assert service.get() == AppSettings()
    assert seen == []


def test_changed_is_emitted_after_the_new_value_is_visible(settings_path: Path) -> None:
    service = make_service(settings_path)
    values: list[str] = []
    service.changed.connect(lambda _section: values.append(service.get().appearance.theme))
    service.update({"appearance": {"theme": "system"}})
    assert values == ["system"]


def test_settings_survive_restart(settings_path: Path) -> None:
    first = make_service(settings_path)
    first.update(
        {
            "appearance": {"theme": "light"},
            "ui": {"splitters": {"main": [200, 800]}, "sidebar_collapsed": True},
            "recent_workspaces": ["C:/ws"],
        }
    )
    second = make_service(settings_path)
    loaded = second.get()
    assert loaded.appearance.theme == "light"
    assert loaded.ui.splitters == {"main": [200, 800]}
    assert loaded.ui.sidebar_collapsed is True
    assert loaded.recent_workspaces == ["C:/ws"]


def test_saves_are_debounced_into_one_write(settings_path: Path, qtbot: QtBot) -> None:
    store = SettingsStore(settings_path)
    writes: list[AppSettings] = []
    original = store.save
    store.save = lambda s: (writes.append(s), original(s))[1]  # type: ignore[method-assign]
    service = SettingsService(store, save_delay_ms=40)
    writes.clear()  # the initial write of the defaults
    for width in (100, 200, 300):
        service.update({"ui": {"splitters": {"main": [width, 1]}}})
    assert writes == []  # nothing yet
    qtbot.waitUntil(lambda: len(writes) == 1, timeout=2000)
    qtbot.wait(120)
    assert len(writes) == 1
    assert on_disk(settings_path)["ui"] == {"splitters": {"main": [300, 1]}}


def test_flush_and_close_write_pending_changes_immediately(settings_path: Path) -> None:
    service = make_service(settings_path, delay=60_000)
    service.update({"appearance": {"theme": "light"}})
    assert on_disk(settings_path) == {"schema": "requester.settings/1"}
    assert service.flush() is True
    assert on_disk(settings_path)["appearance"] == {"theme": "light"}
    service.update({"appearance": {"theme": "system"}})
    service.close()
    assert on_disk(settings_path)["appearance"] == {"theme": "system"}


def test_save_failure_is_reported_not_raised_and_retried(
    settings_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = make_service(settings_path)
    failures: list[str] = []
    service.save_failed.connect(failures.append)
    store = service._store
    real_save = store.save

    def failing(settings: AppSettings) -> None:
        raise StorageError("disk full", user_message="Could not save the settings.")

    monkeypatch.setattr(store, "save", failing)
    service.update({"appearance": {"theme": "light"}})  # must not raise
    assert failures == ["Could not save the settings."]
    assert service.get().appearance.theme == "light"  # still applied in memory
    monkeypatch.setattr(store, "save", real_save)
    assert service.flush() is True
    assert on_disk(settings_path)["appearance"] == {"theme": "light"}


def test_corrupt_file_gives_defaults_warning_and_backup(settings_path: Path) -> None:
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text('{"general": {"verify_ssl": ', encoding="utf-8")
    service = make_service(settings_path)
    assert service.get() == AppSettings()
    assert service.load_warning is not None
    assert settings_path.with_name("settings.json.bak").read_text(encoding="utf-8").startswith("{")
    assert on_disk(settings_path) == {"schema": "requester.settings/1"}  # usable file again
    assert make_service(settings_path).load_warning is None


def test_reset_ui_restores_only_the_ui_section(settings_path: Path) -> None:
    service = make_service(settings_path)
    service.update({"ui": {"geometry": "abc", "sidebar_collapsed": True}})
    service.update({"appearance": {"theme": "light"}})
    seen: list[str] = []
    service.changed.connect(seen.append)
    service.reset_ui()
    assert service.get().ui == AppSettings().ui
    assert service.get().appearance.theme == "light"
    assert seen == ["ui"]
    service.reset_ui()  # nothing to do the second time
    assert seen == ["ui"]


def test_reset_unknown_section_is_an_error(settings_path: Path) -> None:
    with pytest.raises(KeyError):
        make_service(settings_path).reset_section("schema_")


def test_failed_first_write_is_visible_through_load_warning(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the config folder should be", encoding="utf-8")
    service = make_service(blocker / "cfg" / "settings.json")  # the first write fails
    assert service.load_warning is not None
    assert "could not be written" in service.load_warning
    assert service.get() == AppSettings()  # still works in memory


def test_failed_first_write_after_a_broken_file_keeps_both_messages(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{ broken", encoding="utf-8")
    store = SettingsStore(path)

    def failing(settings: AppSettings) -> None:
        raise StorageError("disk full")

    store.save = failing  # type: ignore[method-assign]
    service = SettingsService(store, save_delay_ms=0)
    assert service.load_warning is not None
    assert "settings.json.bak" in service.load_warning
    assert "could not be written" in service.load_warning
