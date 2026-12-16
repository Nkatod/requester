"""Collection and environment repositories (CRUD, order, conflicts, migrations)."""

import json
import os
from pathlib import Path

import pytest

from requester.core.errors import ConflictError, MigrationError, StorageError
from requester.core.models import Collection, Environment, to_json
from requester.core.storage import EntryInfo, MigrationRegistry, Workspace

from .conftest import make_collection, make_environment, read_json, touch_externally


def names(entries: list[EntryInfo]) -> list[str]:
    return [entry.name for entry in entries]


# ----------------------------------------------------------------------------- CRUD


def test_create_get_roundtrip_and_file_name(ws: Workspace) -> None:
    collection = make_collection("Petstore API", requests=3)
    info = ws.collections.create(collection)

    assert info.path == ws.root / "collections" / f"petstore-api--{collection.id[:8]}.json"
    assert info.path.read_text(encoding="utf-8") == to_json(collection)
    assert ws.collections.get(collection.id) == collection
    assert ws.collections.get(collection.id) is not ws.collections.get(collection.id)
    assert collection.id in ws.collections
    assert len(ws.collections) == 1
    assert not info.path.with_name(info.path.name + ".bak").exists()


def test_environments_use_their_own_folder(ws: Workspace) -> None:
    env = make_environment("Prod Env")
    info = ws.environments.create(env)
    assert info.path == ws.root / "environments" / f"prod-env--{env.id[:8]}.json"
    assert ws.environments.get(env.id) == env
    assert isinstance(ws.environments.get(env.id), Environment)


def test_create_twice_is_rejected(ws: Workspace) -> None:
    collection = make_collection()
    ws.collections.create(collection)
    with pytest.raises(StorageError):
        ws.collections.create(collection)


def test_get_unknown_id(ws: Workspace) -> None:
    with pytest.raises(StorageError):
        ws.collections.get("nope")


def test_save_updates_content_and_keeps_bak_of_previous(ws: Workspace) -> None:
    collection = make_collection("A")
    info = ws.collections.create(collection)
    first_text = info.path.read_text(encoding="utf-8")

    edited = ws.collections.get(collection.id)
    edited.description = "changed"
    saved = ws.collections.save(edited)

    assert saved.path == info.path
    assert ws.collections.get(collection.id).description == "changed"
    assert info.path.with_name(info.path.name + ".bak").read_text(encoding="utf-8") == first_text


def test_save_unknown_entity_is_an_error(ws: Workspace) -> None:
    with pytest.raises(StorageError):
        ws.collections.save(make_collection())


def test_rename_changes_file_name_and_keeps_id(ws: Workspace) -> None:
    collection = make_collection("Old Name")
    old = ws.collections.create(collection)
    old_text = old.path.read_text(encoding="utf-8")

    new = ws.collections.rename(collection.id, "New Name")

    assert new.id == collection.id
    assert new.name == "New Name"
    assert new.path.name == f"new-name--{collection.id[:8]}.json"
    assert not old.path.exists()
    assert not old.path.with_name(old.path.name + ".bak").exists()
    assert new.path.with_name(new.path.name + ".bak").read_text(encoding="utf-8") == old_text
    assert ws.collections.get(collection.id).name == "New Name"
    assert Workspace.open(ws.root).collections.info(collection.id).path == new.path
    assert sorted(p.name for p in (ws.root / "collections").iterdir()) == sorted(
        [new.path.name, new.path.name + ".bak"]
    )


def test_rename_keeps_list_position(ws: Workspace) -> None:
    a, b = make_collection("A"), make_collection("B")
    ws.collections.create(a)
    ws.collections.create(b)
    ws.collections.rename(a.id, "Zzz")
    assert names(ws.collections.entries()) == ["Zzz", "B"]


def test_same_slug_collections_get_distinct_files(ws: Workspace) -> None:
    one, two = make_collection("Same"), make_collection("same!")
    first = ws.collections.create(one)
    second = ws.collections.create(two)
    assert first.path != second.path
    assert first.path.name.startswith("same--")
    assert second.path.name.startswith("same--")


def test_colliding_short_id_extends_the_file_name(ws: Workspace) -> None:
    one = make_collection("Same")
    one.id = "abcdef12-0000-4000-8000-000000000001"
    two = make_collection("Same")
    two.id = "abcdef12-0000-4000-8000-000000000002"
    first = ws.collections.create(one)
    second = ws.collections.create(two)
    assert first.path.name == "same--abcdef12.json"
    assert second.path.name == "same--abcdef120000.json"
    assert ws.collections.get(one.id).id == one.id
    assert ws.collections.get(two.id).id == two.id


def test_foreign_file_with_wanted_name_is_not_overwritten(ws: Workspace) -> None:
    collection = make_collection("Taken")
    squatter = ws.root / "collections" / f"taken--{collection.id[:8]}.json"
    squatter.write_text("not ours", encoding="utf-8")
    info = ws.collections.create(collection)
    assert info.path != squatter
    assert squatter.read_text(encoding="utf-8") == "not ours"


def test_delete_moves_the_file_aside_and_updates_the_order(ws: Workspace) -> None:
    a, b = make_collection("A"), make_collection("B")
    info = ws.collections.create(a)
    ws.collections.create(b)
    ws.collections.save(ws.collections.get(a.id))  # creates the .bak
    content = info.path.read_text(encoding="utf-8")

    ws.collections.delete(a.id)

    assert a.id not in ws.collections
    assert not info.path.exists()
    # the last content stays recoverable, the rolling backup is untouched
    deleted = info.path.with_name(info.path.name + ".deleted.bak")
    assert deleted.read_text(encoding="utf-8") == content
    assert info.path.with_name(info.path.name + ".bak").exists()
    assert ws.info.collections_order == [b.id]
    with pytest.raises(StorageError):
        ws.collections.delete(a.id)
    reopened = Workspace.open(ws.root)
    assert names(reopened.collections.entries()) == ["B"]
    assert reopened.collections.problems == []  # leftovers are not scanned


def test_delete_removes_every_file_with_the_same_id(ws: Workspace) -> None:
    collection = make_collection("Dup")
    info = ws.collections.create(collection)
    twin = ws.root / "collections" / "dup-copy--1.json"
    twin.write_text(to_json(collection), encoding="utf-8")
    reopened = Workspace.open(ws.root)
    assert [p.kind for p in reopened.collections.problems] == ["duplicate"]

    reopened.collections.delete(collection.id)

    assert collection.id not in reopened.collections
    assert not info.path.exists()
    assert not twin.exists()
    again = Workspace.open(ws.root)  # nothing is resurrected
    assert len(again.collections) == 0
    assert again.collections.problems == []


def test_files_are_valid_canonical_json(ws: Workspace) -> None:
    collection = make_collection("A", requests=2)
    info = ws.collections.create(collection)
    text = info.path.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert not text.startswith("﻿")
    assert "\r" not in text
    assert json.loads(text)["schema"] == "requester.collection/1"
    assert Collection.model_validate_json(text) == collection


# ----------------------------------------------------------------------------- order


def test_new_entities_are_appended_and_reorder_works(ws: Workspace) -> None:
    ids = []
    for name in ("C", "A", "B"):
        collection = make_collection(name)
        ws.collections.create(collection)
        ids.append(collection.id)
    assert names(ws.collections.entries()) == ["C", "A", "B"]  # creation order, not by name

    ws.collections.reorder([ids[2], ids[0], "unknown-id", ids[2]])
    assert names(ws.collections.entries()) == ["B", "C", "A"]

    reopened = Workspace.open(ws.root)
    assert names(reopened.collections.entries()) == ["B", "C", "A"]


def test_unlisted_files_come_last_sorted_by_name(ws: Workspace) -> None:
    listed = make_collection("Listed")
    ws.collections.create(listed)
    for name in ("zeta", "Alpha"):
        extra = make_collection(name)
        (ws.root / "collections" / f"{extra.name}--x.json").write_text(
            to_json(extra), encoding="utf-8"
        )
    reopened = Workspace.open(ws.root)
    assert names(reopened.collections.entries()) == ["Listed", "Alpha", "zeta"]


def test_stale_ids_in_the_order_are_ignored(ws: Workspace) -> None:
    a = make_collection("A")
    ws.collections.create(a)
    data = read_json(ws.root / "requester.workspace.json")
    data["collections_order"] = ["ghost", a.id, "ghost2"]
    (ws.root / "requester.workspace.json").write_text(json.dumps(data), encoding="utf-8")
    assert names(Workspace.open(ws.root).collections.entries()) == ["A"]


def test_collections_and_environments_have_independent_orders(ws: Workspace) -> None:
    env_a, env_b = make_environment("a"), make_environment("b")
    ws.environments.create(env_a)
    ws.environments.create(env_b)
    ws.collections.create(make_collection("X"))
    ws.environments.reorder([env_b.id, env_a.id])
    assert names(ws.environments.entries()) == ["b", "a"]
    assert names(ws.collections.entries()) == ["X"]


# ----------------------------------------------------------------------------- external changes


def test_external_edit_is_detected_on_save_and_get(ws: Workspace) -> None:
    collection = make_collection("A")
    info = ws.collections.create(collection)
    assert not ws.collections.has_external_changes()

    touch_externally(info.path)  # same content, later mtime

    assert ws.collections.has_external_changes()
    with pytest.raises(ConflictError) as caught:
        ws.collections.save(collection)
    assert caught.value.path == info.path
    with pytest.raises(ConflictError):
        ws.collections.get(collection.id)
    with pytest.raises(ConflictError):
        ws.collections.check_conflict(collection.id)
    # the conflicting save wrote nothing
    assert info.path.read_text(encoding="utf-8") == to_json(collection)


def test_edit_with_changed_size_but_equal_mtime_is_detected(ws: Workspace) -> None:
    collection = make_collection("A")
    info = ws.collections.create(collection)
    stat = info.path.stat()
    info.path.write_text(info.path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    os.utime(info.path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    with pytest.raises(ConflictError):
        ws.collections.save(collection)


def test_reload_clears_the_conflict_and_shows_external_content(ws: Workspace) -> None:
    collection = make_collection("A")
    info = ws.collections.create(collection)
    external = collection.model_copy(deep=True)
    external.description = "from git"
    touch_externally(info.path, to_json(external))

    changes = ws.collections.reload()
    assert changes.changed == (collection.id,)
    assert not changes.added
    assert not changes.removed
    assert ws.collections.get(collection.id).description == "from git"
    ws.collections.save(external)  # no conflict any more


def test_overwrite_ignores_the_conflict_and_keeps_external_version_in_bak(ws: Workspace) -> None:
    collection = make_collection("A")
    info = ws.collections.create(collection)
    touch_externally(info.path, '{"external": true}')

    ws.collections.save(collection, overwrite=True)

    assert info.path.read_text(encoding="utf-8") == to_json(collection)
    assert info.path.with_name(info.path.name + ".bak").read_text(encoding="utf-8") == (
        '{"external": true}'
    )
    ws.collections.get(collection.id)  # consistent again


def test_external_delete_is_a_conflict(ws: Workspace) -> None:
    collection = make_collection("A")
    info = ws.collections.create(collection)
    info.path.unlink()
    with pytest.raises(ConflictError):
        ws.collections.save(collection)
    changes = ws.collections.reload()
    assert changes.removed == (collection.id,)
    assert collection.id not in ws.collections


def test_overwrite_after_external_delete_recreates_the_file(ws: Workspace) -> None:
    collection = make_collection("A")
    info = ws.collections.create(collection)
    info.path.unlink()
    ws.collections.save(collection, overwrite=True)
    assert info.path.is_file()


def test_reload_reports_added_changed_removed(ws: Workspace) -> None:
    keep, drop, edit = make_collection("keep"), make_collection("drop"), make_collection("edit")
    for item in (keep, drop, edit):
        ws.collections.create(item)
    drop_path = ws.collections.info(drop.id).path
    edit_path = ws.collections.info(edit.id).path
    added = make_collection("added")
    (ws.root / "collections" / "added--manual.json").write_text(to_json(added), encoding="utf-8")
    drop_path.unlink()
    touch_externally(edit_path)

    assert ws.collections.has_external_changes()
    changes = ws.collections.reload()

    assert changes.added == (added.id,)
    assert changes.changed == (edit.id,)
    assert changes.removed == (drop.id,)
    assert not ws.collections.has_external_changes()
    assert not ws.collections.reload()
    assert sorted(names(ws.collections.entries())) == ["added", "edit", "keep"]


def test_own_writes_do_not_look_like_external_changes(ws: Workspace) -> None:
    collection = make_collection("A")
    ws.collections.create(collection)
    ws.collections.save(collection)
    ws.collections.rename(collection.id, "B")
    assert not ws.collections.has_external_changes()
    assert not ws.has_external_changes()


# ----------------------------------------------------------------------------- bad files


def test_invalid_files_are_problems_not_failures(ws: Workspace) -> None:
    good = make_collection("Good")
    ws.collections.create(good)
    folder = ws.root / "collections"
    (folder / "broken--1.json").write_text("{nope", encoding="utf-8")
    (folder / "wrong--2.json").write_text(
        json.dumps({"schema": "requester.collection/1", "id": 5}), encoding="utf-8"
    )
    (folder / "env--3.json").write_text(to_json(make_environment()), encoding="utf-8")
    (folder / "notes.txt").write_text("ignored", encoding="utf-8")
    (folder / "good--abc.json.bak").write_text("ignored", encoding="utf-8")

    reopened = Workspace.open(ws.root)

    assert names(reopened.collections.entries()) == ["Good"]
    problems = {p.path.name: p for p in reopened.collections.problems}
    assert set(problems) == {"broken--1.json", "wrong--2.json", "env--3.json"}
    assert all(p.kind == "invalid" for p in problems.values())
    assert reopened.problems == reopened.collections.problems


def test_problem_messages_do_not_echo_file_content(ws: Workspace) -> None:
    secret = "sk-very-secret-token"
    bad = {"schema": "requester.collection/1", "id": "x", "name": ["bad", secret]}
    (ws.root / "collections" / "bad--1.json").write_text(json.dumps(bad), encoding="utf-8")
    problem = Workspace.open(ws.root).collections.problems[0]
    assert secret not in problem.message
    assert secret not in problem.details


def test_bom_in_a_hand_edited_file_is_accepted(ws: Workspace) -> None:
    collection = make_collection("Bom")
    path = ws.root / "collections" / "bom--1.json"
    path.write_bytes(b"\xef\xbb\xbf" + to_json(collection).encode("utf-8"))
    assert Workspace.open(ws.root).collections.get(collection.id) == collection


def test_duplicate_ids_newest_file_wins_and_the_other_is_reported(ws: Workspace) -> None:
    collection = make_collection("Dup")
    info = ws.collections.create(collection)
    older = ws.root / "collections" / "dup-copy--1.json"
    older.write_text(to_json(collection), encoding="utf-8")
    stat = info.path.stat()
    os.utime(older, ns=(stat.st_atime_ns, stat.st_mtime_ns - 10_000_000_000))

    reopened = Workspace.open(ws.root)

    assert len(reopened.collections) == 1
    assert reopened.collections.info(collection.id).path == info.path
    [problem] = reopened.collections.problems
    assert problem.kind == "duplicate"
    assert problem.path == older


def test_hand_named_file_is_renamed_to_canonical_name_on_save(ws: Workspace) -> None:
    collection = make_collection("Manual")
    path = ws.root / "collections" / "whatever.json"
    path.write_text(to_json(collection), encoding="utf-8")
    reopened = Workspace.open(ws.root)
    reopened.collections.save(collection)
    assert not path.exists()
    assert reopened.collections.info(collection.id).path.name == f"manual--{collection.id[:8]}.json"


# ----------------------------------------------------------------------------- versions


def _write_v0(root: Path, collection: Collection) -> Path:
    data = json.loads(to_json(collection))
    data["schema"] = "requester.collection/0"
    data["title"] = data.pop("name")
    path = root / "collections" / "legacy--1.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def _v0_registry() -> MigrationRegistry:
    registry = MigrationRegistry()

    @registry.register("collection", 0)
    def migrate_collection_0_to_1(data: dict[str, object]) -> dict[str, object]:
        data["name"] = data.pop("title")
        return data

    return registry


def test_v0_file_is_migrated_in_memory_and_rewritten_with_bak_on_save(ws: Workspace) -> None:
    collection = make_collection("Legacy", requests=2)
    path = _write_v0(ws.root, collection)
    old_text = path.read_text(encoding="utf-8")

    reopened = Workspace.open(ws.root, migrations=_v0_registry())

    assert reopened.collections.problems == []
    assert reopened.collections.get(collection.id) == collection
    assert path.read_text(encoding="utf-8") == old_text  # reading never rewrites

    reopened.collections.save(collection)

    new_path = reopened.collections.info(collection.id).path
    assert read_json(new_path)["schema"] == "requester.collection/1"
    backup = new_path.with_name(new_path.name + ".bak")
    assert backup.read_text(encoding="utf-8") == old_text  # old v0 file kept as .bak
    assert Workspace.open(ws.root).collections.get(collection.id) == collection


def test_v0_file_without_a_migration_is_a_problem(ws: Workspace) -> None:
    _write_v0(ws.root, make_collection("Legacy"))
    reopened = Workspace.open(ws.root)  # default registry has no v0 step
    assert len(reopened.collections) == 0
    [problem] = reopened.collections.problems
    assert problem.kind == "invalid"


def test_failing_migration_surfaces_as_migration_error_on_load_document(tmp_path: Path) -> None:
    from requester.core.storage.documents import load_document

    registry = MigrationRegistry()
    registry.register("collection", 0)(lambda data: data)  # does not fix the shape
    path = tmp_path / "c.json"
    path.write_text('{"schema": "requester.collection/0", "id": "x", "title": "t"}', "utf-8")
    with pytest.raises(MigrationError) as caught:
        load_document(path, "collection", Collection, registry)
    assert caught.value.path == path


def test_file_of_a_newer_version_is_read_only_with_a_warning(ws: Workspace) -> None:
    collection = make_collection("Future")
    path = ws.root / "collections" / "future--1.json"
    data = json.loads(to_json(collection))
    data["schema"] = "requester.collection/2"
    text = json.dumps(data)
    path.write_text(text, encoding="utf-8")

    reopened = Workspace.open(ws.root)

    info = reopened.collections.info(collection.id)
    assert info.read_only
    assert [p.kind for p in reopened.collections.problems] == ["newer_version"]
    assert reopened.collections.get(collection.id) == collection
    with pytest.raises(StorageError):
        reopened.collections.save(collection)
    with pytest.raises(StorageError):
        reopened.collections.delete(collection.id)
    assert path.read_text(encoding="utf-8") == text


def test_newer_file_with_unknown_fields_is_a_problem(ws: Workspace) -> None:
    data = json.loads(to_json(make_collection("Future")))
    data["schema"] = "requester.collection/2"
    data["brand_new_field"] = 1
    (ws.root / "collections" / "future--1.json").write_text(json.dumps(data), encoding="utf-8")
    reopened = Workspace.open(ws.root)
    assert len(reopened.collections) == 0
    assert [p.kind for p in reopened.collections.problems] == ["invalid"]


def test_file_of_another_kind_is_rejected(ws: Workspace) -> None:
    (ws.root / "collections" / "x--1.json").write_text('{"schema": "postman/2.1"}', "utf-8")
    assert [p.kind for p in Workspace.open(ws.root).collections.problems] == ["invalid"]


# ----------------------------------------------------------------------------- data safety


def test_overwrite_never_destroys_the_last_good_backup(ws: Workspace) -> None:
    collection = make_collection("A")
    info = ws.collections.create(collection)
    edited = collection.model_copy(deep=True)
    edited.description = "v2"
    ws.collections.save(edited)  # .bak = v1
    good_backup = info.path.with_name(info.path.name + ".bak").read_text(encoding="utf-8")
    touch_externally(info.path, "{garbage")

    ws.collections.save(edited, overwrite=True)

    assert info.path.with_name(info.path.name + ".bak").read_text(encoding="utf-8") == good_backup
    assert info.path.with_name(info.path.name + ".corrupt").read_text(encoding="utf-8") == (
        "{garbage"
    )
    assert ws.collections.get(collection.id) == edited


def test_rename_of_a_damaged_file_keeps_the_last_good_backup(ws: Workspace) -> None:
    collection = make_collection("Old")
    info = ws.collections.create(collection)
    ws.collections.save(collection)  # creates .bak
    good_backup = info.path.with_name(info.path.name + ".bak").read_text(encoding="utf-8")
    touch_externally(info.path, "{garbage")

    ws.collections.save(collection.model_copy(update={"name": "New"}), overwrite=True)

    new_path = ws.collections.info(collection.id).path
    assert new_path.with_name(new_path.name + ".bak").read_text(encoding="utf-8") == good_backup
    assert new_path.with_name(new_path.name + ".corrupt").read_text(encoding="utf-8") == (
        "{garbage"
    )


def test_deeply_nested_file_is_a_problem_in_open_and_reload(ws: Workspace) -> None:
    good = make_collection("Good")
    ws.collections.create(good)
    nested = ws.root / "collections" / "nested--1.json"
    nested.write_text("[" * 100_000, encoding="utf-8")

    reopened = Workspace.open(ws.root)
    assert names(reopened.collections.entries()) == ["Good"]
    assert [p.path.name for p in reopened.collections.problems] == ["nested--1.json"]

    nested.unlink()
    assert not reopened.collections.reload().added
    nested.write_text("[" * 100_000, encoding="utf-8")
    assert not reopened.collections.reload().added  # must not raise
    assert [p.path.name for p in reopened.collections.problems] == ["nested--1.json"]
    assert reopened.collections.problems[0].message
    assert "[[[" not in reopened.collections.problems[0].details


def test_deeply_nested_valid_structure_is_a_problem_not_a_crash(ws: Workspace) -> None:
    depth = 5_000
    text = (
        '{"schema": "requester.collection/1", "id": "x", "name": "n", "items": '
        + '[{"kind": "folder", "id": "f", "name": "f", "items": ' * depth
        + "[]"
        + "}]" * depth
        + "}"
    )
    (ws.root / "collections" / "deep--1.json").write_text(text, encoding="utf-8")
    reopened = Workspace.open(ws.root)
    assert [p.path.name for p in reopened.collections.problems] == ["deep--1.json"]
    assert len(reopened.collections) == 0


def test_second_save_after_migration_keeps_the_original_old_version(ws: Workspace) -> None:
    collection = make_collection("Legacy")
    path = _write_v0(ws.root, collection)
    original = path.read_text(encoding="utf-8")
    reopened = Workspace.open(ws.root, migrations=_v0_registry())

    reopened.collections.save(collection)
    edited = collection.model_copy(update={"description": "later"})
    reopened.collections.save(edited)
    reopened.collections.save(edited)

    new_path = reopened.collections.info(collection.id).path
    keeper = new_path.with_name(new_path.name + ".v0.bak")
    assert keeper.read_text(encoding="utf-8") == original
    assert new_path.with_name(new_path.name + ".bak").read_text(encoding="utf-8") != original


def test_migration_step_returning_a_non_dict_is_a_problem(ws: Workspace) -> None:
    _write_v0(ws.root, make_collection("Legacy"))
    registry = MigrationRegistry()
    registry.register("collection", 0)(lambda data: None)  # type: ignore[arg-type, return-value]

    reopened = Workspace.open(ws.root, migrations=registry)

    assert len(reopened.collections) == 0
    assert [p.kind for p in reopened.collections.problems] == ["invalid"]
