"""Workspace.open / create, metadata file, ``.local/`` and reload."""

import json
from pathlib import Path

import pytest

from requester.core.errors import StorageError, ValidationError
from requester.core.models import Globals, to_json
from requester.core.models.variables import Variable
from requester.core.storage import WORKSPACE_FILE, MigrationRegistry, Workspace

from .conftest import make_collection, make_environment, read_json, touch_externally


def test_create_lays_out_the_workspace(tmp_path: Path) -> None:
    root = tmp_path / "new" / "ws"
    ws = Workspace.create(root, "  My Workspace ")

    assert ws.root == root
    assert ws.info.name == "My Workspace"
    assert (root / "collections").is_dir()
    assert (root / "environments").is_dir()
    assert (root / "globals.json").is_file()
    assert (root / ".local" / ".gitignore").read_text(encoding="utf-8") == "*\n"

    meta = read_json(root / WORKSPACE_FILE)
    assert meta["schema"] == "requester.workspace/1"
    assert meta["name"] == "My Workspace"
    assert isinstance(meta["id"], str)
    assert str(meta["created_at"]).endswith("Z")
    assert "collections_order" not in meta  # defaults are not written


def test_create_rejects_existing_workspace_and_empty_name(tmp_path: Path) -> None:
    Workspace.create(tmp_path / "ws", "A")
    with pytest.raises(StorageError):
        Workspace.create(tmp_path / "ws", "B")
    with pytest.raises(ValidationError):
        Workspace.create(tmp_path / "other", "   ")


def test_create_in_existing_non_empty_folder_keeps_foreign_files(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("hi", encoding="utf-8")
    Workspace.create(tmp_path, "In place")
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == "hi"


def test_open_roundtrip(tmp_path: Path) -> None:
    created = Workspace.create(tmp_path / "ws", "Test")
    opened = Workspace.open(tmp_path / "ws")
    assert opened.info == created.info
    assert opened.collections.entries() == []
    assert opened.environments.entries() == []
    assert opened.globals.get() == Globals()
    assert opened.problems == []
    assert not opened.read_only


def test_open_rejects_a_plain_folder(tmp_path: Path) -> None:
    with pytest.raises(StorageError) as caught:
        Workspace.open(tmp_path)
    assert "not a Requester workspace" in caught.value.user_message


def test_open_rejects_a_broken_metadata_file(tmp_path: Path) -> None:
    (tmp_path / WORKSPACE_FILE).write_text("{not json", encoding="utf-8")
    with pytest.raises(StorageError):
        Workspace.open(tmp_path)


def test_open_does_not_write_anything(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    Workspace.create(root, "T")
    before = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
    Workspace.open(root)
    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*")) == before


def test_ensure_local_dir_recreates_folder_and_gitignore(ws: Workspace) -> None:
    (ws.local_dir / ".gitignore").unlink()
    ws.local_dir.rmdir()
    assert ws.ensure_local_dir() == ws.local_dir
    assert (ws.local_dir / ".gitignore").read_text(encoding="utf-8") == "*\n"
    # idempotent: an edited .gitignore is not overwritten
    (ws.local_dir / ".gitignore").write_text("*\n!keep\n", encoding="utf-8")
    ws.ensure_local_dir()
    assert (ws.local_dir / ".gitignore").read_text(encoding="utf-8") == "*\n!keep\n"


def test_rename_persists(ws: Workspace) -> None:
    ws.rename("Renamed")
    assert Workspace.open(ws.root).info.name == "Renamed"
    with pytest.raises(ValidationError):
        ws.rename("")


def test_orders_are_stored_in_the_metadata_file(ws: Workspace) -> None:
    first = ws.collections.create(make_collection("A"))
    second = ws.collections.create(make_collection("B"))
    env = ws.environments.create(make_environment())
    ws.collections.reorder([second.id, first.id])

    meta = read_json(ws.root / WORKSPACE_FILE)
    assert meta["collections_order"] == [second.id, first.id]
    assert meta["environments_order"] == [env.id]


def test_external_edit_of_the_metadata_file_is_merged_not_a_conflict(ws: Workspace) -> None:
    meta_path = ws.root / WORKSPACE_FILE
    data = read_json(meta_path)
    data["name"] = "Edited by git pull"
    touch_externally(meta_path, json.dumps(data))

    assert ws.has_external_changes()
    ws.collections.create(make_collection("A"))  # needs to write the order
    info = Workspace.open(ws.root).info
    assert info.name == "Edited by git pull"
    assert len(info.collections_order) == 1


def test_workspace_reload_reports_changes(ws: Workspace) -> None:
    assert ws.reload().__bool__() is False
    collection = make_collection("A")
    ws.collections.create(collection)
    assert not ws.has_external_changes()

    other = Workspace.open(ws.root)
    other.collections.create(make_collection("B"))
    other.environments.create(make_environment())
    other.globals.save(Globals(variables=[Variable(key="k", value="v")]))
    other.rename("Elsewhere")

    assert ws.has_external_changes()
    changes = ws.reload()
    assert changes
    assert len(changes.collections.added) == 1
    assert len(changes.environments.added) == 1
    assert changes.globals_changed
    assert changes.info_changed
    assert ws.info.name == "Elsewhere"
    assert not ws.has_external_changes()


def test_reload_fails_when_the_metadata_file_disappears(ws: Workspace) -> None:
    (ws.root / WORKSPACE_FILE).unlink()
    with pytest.raises(StorageError):
        ws.reload()


def test_workspace_of_a_newer_version_is_read_only(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    Workspace.create(root, "T")
    meta = read_json(root / WORKSPACE_FILE)
    meta["schema"] = "requester.workspace/2"
    (root / WORKSPACE_FILE).write_text(json.dumps(meta), encoding="utf-8")

    ws = Workspace.open(root)
    assert ws.read_only
    with pytest.raises(StorageError):
        ws.rename("x")
    with pytest.raises(StorageError):
        ws.collections.create(make_collection())
    with pytest.raises(StorageError):
        ws.globals.save(Globals())


def test_migrations_registry_is_shared_with_the_workspace(tmp_path: Path) -> None:
    registry = MigrationRegistry()
    ws = Workspace.create(tmp_path / "ws", "T", migrations=registry)
    assert ws.migrations is registry


def test_globals_roundtrip_conflict_and_bak(ws: Workspace) -> None:
    value = Globals(variables=[Variable(key="userId", value="7")])
    ws.globals.save(value)
    assert ws.globals.get() == value
    assert (ws.root / "globals.json").read_text(encoding="utf-8") == to_json(value)

    ws.globals.save(Globals())
    assert (ws.root / "globals.json.bak").read_text(encoding="utf-8") == to_json(value)

    touch_externally(ws.root / "globals.json", to_json(value))
    from requester.core.errors import ConflictError

    with pytest.raises(ConflictError):
        ws.globals.save(Globals())
    with pytest.raises(ConflictError):
        ws.globals.get()
    assert ws.globals.reload() is True
    assert ws.globals.get() == value
    ws.globals.save(Globals())  # works again after reload


def test_missing_globals_file_reads_as_empty_and_is_created_on_save(ws: Workspace) -> None:
    (ws.root / "globals.json").unlink()
    reopened = Workspace.open(ws.root)
    assert reopened.globals.get() == Globals()
    reopened.globals.save(Globals(variables=[Variable(key="a")]))
    assert (ws.root / "globals.json").is_file()


def test_broken_globals_file_is_a_problem_but_workspace_opens(ws: Workspace) -> None:
    (ws.root / "globals.json").write_text("{oops", encoding="utf-8")
    reopened = Workspace.open(ws.root)
    assert reopened.globals.problem is not None
    assert reopened.problems == [reopened.globals.problem]
    with pytest.raises(StorageError):
        reopened.globals.get()
    # a plain save must not silently replace a damaged file
    with pytest.raises(StorageError):
        reopened.globals.save(Globals())
    assert (ws.root / "globals.json").read_text(encoding="utf-8") == "{oops"
    # an explicit overwrite is allowed; the damaged copy is kept as .corrupt
    reopened.globals.save(Globals(), overwrite=True)
    assert reopened.globals.problem is None
    assert (ws.root / "globals.json.corrupt").read_text(encoding="utf-8") == "{oops"


def test_globals_save_over_damaged_file_keeps_last_good_backup(ws: Workspace) -> None:
    good = Globals(variables=[Variable(key="a", value="1")])
    ws.globals.save(good)
    ws.globals.save(Globals(variables=[Variable(key="a", value="2")]))  # .bak = good
    (ws.root / "globals.json").write_text("corrupt", encoding="utf-8")
    reopened = Workspace.open(ws.root)

    reopened.globals.save(Globals(), overwrite=True)

    assert (ws.root / "globals.json.bak").read_text(encoding="utf-8") == to_json(good)


def test_create_never_overwrites_existing_workspace_files(tmp_path: Path) -> None:
    """A workspace whose metadata file got lost must keep all its data."""
    source = Workspace.create(tmp_path / "ws", "Original")
    collection = make_collection("Keep me")
    environment = make_environment("keep-env")
    source.collections.create(collection)
    source.environments.create(environment)
    source.globals.save(Globals(variables=[Variable(key="userId", value="7")]))
    globals_text = (tmp_path / "ws" / "globals.json").read_text(encoding="utf-8")
    (tmp_path / "ws" / WORKSPACE_FILE).unlink()  # e.g. a bad git checkout

    again = Workspace.create(tmp_path / "ws", "Recreated")

    assert (tmp_path / "ws" / "globals.json").read_text(encoding="utf-8") == globals_text
    assert again.globals.get().variables[0].value == "7"
    assert again.collections.get(collection.id) == collection
    assert again.environments.get(environment.id) == environment
    assert again.info.name == "Recreated"
