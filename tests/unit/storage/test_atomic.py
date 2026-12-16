"""Atomic writes, backups and file stamps (ARCHITECTURE.md section 7)."""

import os
from pathlib import Path

import pytest

from requester.core.errors import StorageError
from requester.core.storage import atomic_write_bytes, backup_path
from requester.core.storage.atomic import read_bytes, stat_stamp


def _files(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_write_creates_file_and_parent_without_leftovers(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "a.json"
    atomic_write_bytes(target, b"one\n")
    assert target.read_bytes() == b"one\n"
    assert _files(target.parent) == ["a.json"]  # no .tmp, no .bak for a new file


def test_second_write_keeps_previous_version_as_bak(tmp_path: Path) -> None:
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b'"v1"')
    atomic_write_bytes(target, b'"v2"')
    atomic_write_bytes(target, b'"v3"')
    assert target.read_bytes() == b'"v3"'
    assert backup_path(target).read_bytes() == b'"v2"'
    assert _files(tmp_path) == ["a.json", "a.json.bak"]


def test_backup_can_be_disabled(tmp_path: Path) -> None:
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b'"v1"')
    atomic_write_bytes(target, b'"v2"', backup=False)
    assert not backup_path(target).exists()


def test_failing_replace_leaves_target_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b'"good"')

    def broken_replace(src: object, dst: object) -> None:
        raise OSError("disk exploded")

    monkeypatch.setattr(os, "replace", broken_replace)
    with pytest.raises(StorageError) as caught:
        atomic_write_bytes(target, b'"new content"')
    assert caught.value.path == target
    monkeypatch.undo()

    assert target.read_bytes() == b'"good"'
    assert _files(tmp_path) == ["a.json"]  # temporary files are cleaned up


def test_exception_in_the_middle_of_replace_leaves_target_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b'"good"')
    real_replace = os.replace
    calls: list[str] = []

    def crash_on_final_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        calls.append(Path(dst).name)
        if Path(dst) == target:
            raise KeyboardInterrupt  # not an OSError: must propagate untouched
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", crash_on_final_replace)
    with pytest.raises(KeyboardInterrupt):
        atomic_write_bytes(target, b'"half written"')
    monkeypatch.undo()

    assert calls == ["a.json.bak", "a.json"]  # backup made first, then the crash
    assert target.read_bytes() == b'"good"'
    assert backup_path(target).read_bytes() == b'"good"'
    assert _files(tmp_path) == ["a.json", "a.json.bak"]


def test_failing_fsync_does_not_touch_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b'"good"')

    def broken_fsync(fd: int) -> None:
        raise OSError("fsync failed")

    monkeypatch.setattr(os, "fsync", broken_fsync)
    with pytest.raises(StorageError):
        atomic_write_bytes(target, b'"new"')
    monkeypatch.undo()
    assert target.read_bytes() == b'"good"'
    assert _files(tmp_path) == ["a.json"]


def test_backup_failure_does_not_block_saving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b'"v1"')
    real_replace = os.replace

    def fail_for_bak(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if str(dst).endswith(".bak"):
            raise OSError("no backups today")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", fail_for_bak)
    atomic_write_bytes(target, b'"v2"')
    monkeypatch.undo()
    assert target.read_bytes() == b'"v2"'
    assert _files(tmp_path) == ["a.json"]


def test_read_bytes_strips_utf8_bom(tmp_path: Path) -> None:
    path = tmp_path / "a.json"
    path.write_bytes(b"\xef\xbb\xbf{}")
    assert read_bytes(path) == b"{}"


def test_read_bytes_missing_file_is_storage_error(tmp_path: Path) -> None:
    with pytest.raises(StorageError):
        read_bytes(tmp_path / "missing.json")


def test_stat_stamp_changes_with_content_and_is_none_for_missing(tmp_path: Path) -> None:
    path = tmp_path / "a.json"
    assert stat_stamp(path) is None
    atomic_write_bytes(path, b'"1"')
    first = stat_stamp(path)
    atomic_write_bytes(path, b'"22"')
    second = stat_stamp(path)
    assert first is not None
    assert second is not None
    assert first != second


def test_invalid_json_is_not_allowed_to_replace_the_last_good_backup(tmp_path: Path) -> None:
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b'{"v": 1}')
    atomic_write_bytes(target, b'{"v": 2}')  # .bak = v1
    target.write_bytes(b"{garbage")  # damaged outside of the application

    atomic_write_bytes(target, b'{"v": 3}')

    assert target.read_bytes() == b'{"v": 3}'
    assert backup_path(target).read_bytes() == b'{"v": 1}'  # last good one survives
    assert (tmp_path / "a.json.corrupt").read_bytes() == b"{garbage"
    assert _files(tmp_path) == ["a.json", "a.json.bak", "a.json.corrupt"]


def test_non_json_files_are_backed_up_as_is(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    atomic_write_bytes(target, b"plain text")
    atomic_write_bytes(target, b"more text")
    assert backup_path(target).read_bytes() == b"plain text"


def test_deeply_nested_json_does_not_crash_the_backup_check(tmp_path: Path) -> None:
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b'{"v": 1}')
    atomic_write_bytes(target, b'{"v": 2}')
    target.write_bytes(b"[" * 100_000)
    atomic_write_bytes(target, b'{"v": 3}')
    assert backup_path(target).read_bytes() == b'{"v": 1}'
    assert (tmp_path / "a.json.corrupt").is_file()
