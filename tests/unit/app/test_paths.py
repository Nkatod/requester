"""AppPaths / resolve_paths: platformdirs layout, portable mode."""

from pathlib import Path

import pytest

from requester.app import paths as paths_module
from requester.app.paths import PORTABLE_FLAG_NAME, AppPaths, resolve_paths


@pytest.fixture
def fake_platformdirs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point platformdirs at a temp folder so nothing touches the real user directories."""
    root = tmp_path / "system"
    monkeypatch.setattr(
        paths_module.platformdirs, "user_config_dir", lambda *a, **k: str(root / "config")
    )
    monkeypatch.setattr(
        paths_module.platformdirs, "user_data_dir", lambda *a, **k: str(root / "data")
    )
    monkeypatch.setattr(
        paths_module.platformdirs, "user_log_dir", lambda *a, **k: str(root / "logs")
    )
    return root


def test_default_layout_uses_platformdirs(fake_platformdirs: Path, tmp_path: Path) -> None:
    paths = resolve_paths(base_dir=tmp_path / "app")
    assert paths.portable is False
    assert paths.settings_file == fake_platformdirs / "config" / "settings.json"
    assert paths.default_workspace == fake_platformdirs / "data" / "workspaces" / "default"
    assert paths.log_file == fake_platformdirs / "logs" / "requester.log"


def test_platformdirs_are_asked_for_requester_without_author(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: dict[str, tuple[tuple[object, ...], dict[str, object]]] = {}

    def spy(name: str) -> object:
        def func(*args: object, **kwargs: object) -> str:
            calls[name] = (args, kwargs)
            return str(tmp_path / name)

        return func

    for name in ("user_config_dir", "user_data_dir", "user_log_dir"):
        monkeypatch.setattr(paths_module.platformdirs, name, spy(name))
    resolve_paths(base_dir=tmp_path)
    for args, kwargs in calls.values():
        assert args == ("Requester",)
        assert kwargs["appauthor"] is False
    assert calls["user_config_dir"][1]["roaming"] is True  # %APPDATA% on Windows


def test_portable_flag_puts_everything_into_data_next_to_base(tmp_path: Path) -> None:
    paths = resolve_paths(portable=True, base_dir=tmp_path)
    assert paths.portable is True
    data = tmp_path / "data"
    assert paths.settings_file == data / "settings.json"
    assert paths.log_file == data / "logs" / "requester.log"
    assert paths.default_workspace == data / "workspaces" / "default"
    for directory in (paths.config_dir, paths.data_dir, paths.log_dir):
        assert directory.is_relative_to(data)


def test_portable_flag_file_enables_portable_mode(tmp_path: Path) -> None:
    (tmp_path / PORTABLE_FLAG_NAME).write_text("", encoding="utf-8")
    paths = resolve_paths(base_dir=tmp_path)
    assert paths.portable is True
    assert paths.config_dir == tmp_path / "data"


def test_flag_file_is_looked_up_only_in_the_base_dir(
    fake_platformdirs: Path, tmp_path: Path
) -> None:
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / PORTABLE_FLAG_NAME).write_text("", encoding="utf-8")
    assert resolve_paths(base_dir=tmp_path).portable is False


def test_base_dir_defaults_to_current_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert resolve_paths(portable=True).config_dir == tmp_path / "data"


def test_resolving_creates_nothing_and_ensure_dirs_does(tmp_path: Path) -> None:
    paths = resolve_paths(portable=True, base_dir=tmp_path)
    assert not (tmp_path / "data").exists()
    paths.ensure_dirs()
    paths.ensure_dirs()  # idempotent
    assert paths.config_dir.is_dir()
    assert paths.log_dir.is_dir()
    assert not paths.default_workspace.exists()  # workspaces are created by the storage layer


def test_under_keeps_everything_inside_root(tmp_path: Path) -> None:
    paths = AppPaths.under(tmp_path / "x")
    paths.ensure_dirs()
    assert paths.settings_file.parent == tmp_path / "x"
    assert paths.log_file == tmp_path / "x" / "logs" / "requester.log"
