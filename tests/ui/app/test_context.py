"""AppContext: start-up order, persistence across restarts, shutdown."""

import json
import logging
import sys
import threading
from pathlib import Path

import pytest

from requester.app.context import AppContext
from requester.app.paths import AppPaths
from requester.core.errors import StorageError
from requester.core.models import AppSettings


def test_start_creates_directories_log_and_settings(app_context: AppContext) -> None:
    paths = app_context.paths
    logging.getLogger("requester.test").info("hello from the test")
    for handler in app_context.logging.handlers:
        handler.flush()
    assert paths.log_file.is_file()
    assert "hello from the test" in paths.log_file.read_text(encoding="utf-8")
    assert json.loads(paths.settings_file.read_text(encoding="utf-8")) == {
        "schema": "requester.settings/1"
    }
    assert app_context.settings.get() == AppSettings()
    assert app_context.workspace_dir == paths.default_workspace
    assert not app_context.workspace_dir.exists()


def test_settings_survive_restart(app_paths: AppPaths) -> None:
    first = AppContext(app_paths, install_hooks=False)
    first.settings.update({"appearance": {"theme": "light"}, "ui": {"sidebar_collapsed": True}})
    first.close()  # also flushes the debounced save
    second = AppContext(app_paths, install_hooks=False)
    try:
        loaded = second.settings.get()
        assert loaded.appearance.theme == "light"
        assert loaded.ui.sidebar_collapsed is True
    finally:
        second.close()


def test_corrupt_settings_file_does_not_break_start(app_paths: AppPaths) -> None:
    app_paths.ensure_dirs()
    app_paths.settings_file.write_text("{ definitely not json", encoding="utf-8")
    context = AppContext(app_paths, install_hooks=False)
    try:
        assert context.settings.get() == AppSettings()
        assert context.settings.load_warning is not None
        backup = app_paths.settings_file.with_name("settings.json.bak")
        assert backup.read_text(encoding="utf-8") == "{ definitely not json"
    finally:
        context.close()


def test_workspace_argument_beats_last_workspace(app_paths: AppPaths, tmp_path: Path) -> None:
    app_paths.ensure_dirs()
    app_paths.settings_file.write_text(
        json.dumps({"last_workspace": str(tmp_path / "last")}), encoding="utf-8"
    )
    chosen = AppContext(app_paths, workspace=tmp_path / "cli", install_hooks=False)
    remembered = AppContext(app_paths, install_hooks=False)
    try:
        assert chosen.workspace_dir == (tmp_path / "cli").resolve()
        assert remembered.workspace_dir == (tmp_path / "last").resolve()
    finally:
        chosen.close()
        remembered.close()


def test_relative_workspace_is_made_absolute(
    app_paths: AppPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    context = AppContext(app_paths, workspace=Path(".dev-workspace"), install_hooks=False)
    try:
        assert context.workspace_dir == (tmp_path / ".dev-workspace").resolve()
        assert context.workspace_dir.is_absolute()
    finally:
        context.close()


def test_reset_ui_forgets_window_state(app_paths: AppPaths) -> None:
    first = AppContext(app_paths, install_hooks=False)
    first.settings.update({"ui": {"geometry": "AAAA", "splitters": {"main": [1, 2]}}})
    first.settings.update({"appearance": {"theme": "light"}})
    first.close()
    second = AppContext(app_paths, reset_ui=True, install_hooks=False)
    try:
        assert second.settings.get().ui == AppSettings().ui
        assert second.settings.get().appearance.theme == "light"
    finally:
        second.close()


def test_pending_settings_are_saved_on_close(app_paths: AppPaths) -> None:
    context = AppContext(app_paths, install_hooks=False)
    context.settings.update({"editor": {"font_size": 15}})  # debounced, not on disk yet
    context.close()
    assert json.loads(app_paths.settings_file.read_text(encoding="utf-8"))["editor"] == {
        "font_size": 15
    }


def test_close_is_idempotent_and_removes_handlers(app_paths: AppPaths) -> None:
    context = AppContext(app_paths, install_hooks=True)
    assert context.error_reporter is not None
    handlers = list(context.logging.handlers)
    assert all(h in logging.getLogger().handlers for h in handlers)
    context.close()
    context.close()
    assert context.closed
    assert not any(h in logging.getLogger().handlers for h in handlers)


def test_exception_hooks_are_installed_and_restored(app_paths: AppPaths) -> None:
    before = (sys.excepthook, threading.excepthook)
    context = AppContext(app_paths, install_hooks=True)
    assert (sys.excepthook, threading.excepthook) != before
    context.close()
    assert (sys.excepthook, threading.excepthook) == before


def test_hooks_are_not_installed_when_not_requested(app_paths: AppPaths) -> None:
    before = (sys.excepthook, threading.excepthook)
    context = AppContext(app_paths, install_hooks=False)
    try:
        assert (sys.excepthook, threading.excepthook) == before
    finally:
        context.close()


def test_unwritable_location_raises_storage_error(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where a folder should be", encoding="utf-8")
    with pytest.raises(StorageError) as info:
        AppContext(AppPaths.under(blocker / "inside"), install_hooks=False)
    assert info.value.user_message


def test_app_context_fixture_is_isolated(app_context: AppContext, tmp_path: Path) -> None:
    assert app_context.paths.config_dir.is_relative_to(tmp_path)
    assert app_context.paths.log_dir.is_relative_to(tmp_path)
