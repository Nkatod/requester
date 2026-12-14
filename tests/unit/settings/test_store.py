"""SettingsStore: load defaults, round-trip, broken files, atomic writes."""

import json
from pathlib import Path

import pytest

from requester.core.errors import StorageError
from requester.core.models import AppSettings
from requester.core.settings import SETTINGS_FILE_NAME, SettingsStore


@pytest.fixture
def store(tmp_path: Path) -> SettingsStore:
    return SettingsStore(tmp_path / "config" / SETTINGS_FILE_NAME)


def test_missing_file_gives_defaults_without_warning(store: SettingsStore) -> None:
    result = store.load()
    assert result.settings == AppSettings()
    assert result.created is True
    assert result.warning is None
    assert not store.path.exists()  # loading does not write


def test_save_then_load_round_trip(store: SettingsStore) -> None:
    settings = AppSettings()
    settings.appearance.theme = "light"
    settings.general.request_timeout_ms = 5000
    settings.ui.splitters = {"main": [300, 900]}
    settings.recent_workspaces = ["a", "b"]
    store.save(settings)
    result = store.load()
    assert result.settings == settings
    assert result.created is False
    assert result.warning is None


def test_default_settings_are_saved_minimally(store: SettingsStore) -> None:
    store.save(AppSettings())
    assert json.loads(store.path.read_text(encoding="utf-8")) == {"schema": "requester.settings/1"}


def test_save_creates_missing_parent_directories(store: SettingsStore) -> None:
    assert not store.path.parent.exists()
    store.save(AppSettings())
    assert store.path.is_file()


def test_save_leaves_no_temporary_file(store: SettingsStore) -> None:
    store.save(AppSettings())
    store.save(AppSettings())
    assert [p.name for p in store.path.parent.iterdir()] == [SETTINGS_FILE_NAME]


def test_failed_save_keeps_old_file_and_cleans_up(
    store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = AppSettings()
    good.appearance.theme = "light"
    store.save(good)
    before = store.path.read_bytes()

    def boom(self: Path, target: object) -> Path:
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "replace", boom)
    changed = AppSettings()
    changed.appearance.theme = "system"
    with pytest.raises(StorageError) as info:
        store.save(changed)
    monkeypatch.undo()
    assert info.value.user_message == "Could not save the settings."
    assert info.value.path == store.path
    assert store.path.read_bytes() == before
    assert [p.name for p in store.path.parent.iterdir()] == [SETTINGS_FILE_NAME]


def test_file_with_utf8_bom_is_accepted(store: SettingsStore) -> None:
    store.path.parent.mkdir(parents=True)
    store.path.write_bytes(b"\xef\xbb\xbf" + b'{"appearance": {"theme": "light"}}')
    result = store.load()
    assert result.warning is None
    assert result.settings.appearance.theme == "light"


def test_file_without_schema_key_is_read(store: SettingsStore) -> None:
    store.path.parent.mkdir(parents=True)
    store.path.write_text('{"general": {"verify_ssl": false}}', encoding="utf-8")
    result = store.load()
    assert result.warning is None
    assert result.settings.general.verify_ssl is False


BROKEN = {
    "truncated json": b'{"schema": "requester.settings/1", "general": {',
    "not an object": b"[1, 2, 3]",
    "binary garbage": b"\xff\xfe\x00\x01 not utf-8 \x80",
    "unknown key": b'{"schema": "requester.settings/1", "bogus": 1}',
    "wrong type": b'{"general": {"verify_ssl": "maybe"}}',
    "out of range": b'{"general": {"script_timeout_ms": -5}}',
    "invalid theme": b'{"appearance": {"theme": "neon"}}',
    "newer schema": b'{"schema": "requester.settings/99"}',
    "garbage schema": b'{"schema": "something-else/1"}',
    "empty file": b"",
}


@pytest.mark.parametrize("content", list(BROKEN.values()), ids=list(BROKEN))
def test_broken_file_is_backed_up_and_defaults_are_used(
    store: SettingsStore, content: bytes
) -> None:
    store.path.parent.mkdir(parents=True)
    store.path.write_bytes(content)
    result = store.load()
    assert result.settings == AppSettings()
    assert result.warning is not None
    assert "settings.json.bak" in result.warning
    assert result.backup_path == store.backup_path
    assert store.backup_path.read_bytes() == content  # the original is kept for recovery
    assert not store.path.exists()
    # next start is clean and a save after the failure works
    assert store.load().warning is None
    store.save(result.settings)
    assert store.load().warning is None


def test_second_broken_file_replaces_older_backup(store: SettingsStore) -> None:
    store.path.parent.mkdir(parents=True)
    store.path.write_bytes(b"first")
    store.load()
    store.path.write_bytes(b"second")
    store.load()
    assert store.backup_path.read_bytes() == b"second"


def test_warning_does_not_echo_file_values(store: SettingsStore) -> None:
    store.path.parent.mkdir(parents=True)
    store.path.write_text('{"general": {"verify_ssl": "TOP-SECRET-VALUE"}}', encoding="utf-8")
    result = store.load()
    assert result.warning is not None
    assert "TOP-SECRET-VALUE" not in result.warning


def test_unreadable_path_gives_defaults_with_warning(tmp_path: Path) -> None:
    directory = tmp_path / "settings.json"
    directory.mkdir()  # a directory where the file should be: read_bytes raises OSError
    result = SettingsStore(directory).load()
    assert result.settings == AppSettings()
    assert result.warning is not None
    assert result.backup_path is None
