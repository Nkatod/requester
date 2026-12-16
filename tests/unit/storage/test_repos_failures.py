"""A failing write must not corrupt files nor the repository state (os.replace is patched)."""

import os
import threading
from pathlib import Path

import pytest

from requester.core.errors import StorageError
from requester.core.models import Collection, to_json
from requester.core.storage import Workspace

from .conftest import make_collection


def _failing_replace(*_args: object) -> None:
    raise OSError("simulated crash")


def test_failed_save_keeps_file_and_state(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    collection = make_collection("A", requests=2)
    info = ws.collections.create(collection)
    before = info.path.read_text(encoding="utf-8")

    edited = collection.model_copy(deep=True)
    edited.description = "never saved"
    monkeypatch.setattr(os, "replace", _failing_replace)
    with pytest.raises(StorageError):
        ws.collections.save(edited)
    monkeypatch.undo()

    assert info.path.read_text(encoding="utf-8") == before
    assert sorted(p.name for p in info.path.parent.iterdir()) == [info.path.name]
    assert ws.collections.get(collection.id) == collection  # snapshot still valid, no conflict
    assert not ws.collections.has_external_changes()
    ws.collections.save(edited)  # and the repo keeps working
    assert ws.collections.get(collection.id).description == "never saved"


def test_failed_rename_keeps_old_file(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    collection = make_collection("Old")
    info = ws.collections.create(collection)
    monkeypatch.setattr(os, "replace", _failing_replace)
    with pytest.raises(StorageError):
        ws.collections.rename(collection.id, "New")
    monkeypatch.undo()

    assert info.path.read_text(encoding="utf-8") == to_json(collection)
    assert [p.name for p in info.path.parent.iterdir()] == [info.path.name]
    assert ws.collections.info(collection.id).name == "Old"


def test_failed_create_leaves_no_entry_and_no_order_change(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    collection = make_collection("A")
    monkeypatch.setattr(os, "replace", _failing_replace)
    with pytest.raises(StorageError):
        ws.collections.create(collection)
    monkeypatch.undo()

    assert collection.id not in ws.collections
    assert list((ws.root / "collections").iterdir()) == []
    assert ws.info.collections_order == []
    ws.collections.create(collection)  # retry works


def test_crash_while_writing_the_order_keeps_the_metadata_file(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws.collections.create(make_collection("A"))
    meta = (ws.root / "requester.workspace.json").read_text(encoding="utf-8")
    other = make_collection("B")
    real_replace = os.replace

    def fail_for_metadata(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if Path(dst).name == "requester.workspace.json":
            raise OSError("simulated crash")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", fail_for_metadata)
    with pytest.raises(StorageError):
        ws.collections.create(other)
    monkeypatch.undo()

    assert (ws.root / "requester.workspace.json").read_text(encoding="utf-8") == meta
    # the collection file itself was written; it simply is not in the stored order yet
    reopened = Workspace.open(ws.root)
    assert [e.name for e in reopened.collections.entries()] == ["A", "B"]


def test_concurrent_creates_from_threads_are_all_stored(ws: Workspace) -> None:
    items = [make_collection(f"C{i}") for i in range(12)]
    errors: list[BaseException] = []

    def work(chunk: list[Collection]) -> None:
        try:
            for item in chunk:
                ws.collections.create(item)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(items[i::4],)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    reopened = Workspace.open(ws.root)
    assert len(reopened.collections) == 12
    assert set(reopened.info.collections_order) == {item.id for item in items}
    assert reopened.collections.problems == []
