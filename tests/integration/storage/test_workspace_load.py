"""Workspace on the real file system: load time and a full user-like session."""

import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from requester.core.models import (
    Body,
    Collection,
    Header,
    Request,
    Url,
    iter_items,
    new_collection,
    new_folder,
    to_json,
)
from requester.core.models.base import new_id
from requester.core.storage import Workspace

COLLECTIONS = 100
REQUESTS_PER_COLLECTION = 50
LOAD_BUDGET_SECONDS = 1.0


def _build_collection(index: int) -> Collection:
    collection = new_collection(f"Collection {index:03d}")
    folder = new_folder("folder")
    for number in range(REQUESTS_PER_COLLECTION):
        request = Request(
            id=new_id(),
            name=f"Request {number}",
            method="POST",
            url=Url(raw=f"{{{{baseUrl}}}}/items/{number}?limit=10"),
            headers=[Header(key="Accept", value="application/json")],
            body=Body(mode="raw", raw='{"a": 1, "b": [1, 2, 3]}'),
        )
        (folder.items if number % 2 else collection.items).append(request)
    collection.items.append(folder)
    return collection


@pytest.fixture
def big_workspace(tmp_path: Path) -> Path:
    root = tmp_path / "big"
    Workspace.create(root, "Big")
    for index in range(COLLECTIONS):
        collection = _build_collection(index)
        path = root / "collections" / f"collection-{index:03d}--{collection.id[:8]}.json"
        path.write_text(to_json(collection), encoding="utf-8")
    return root


def test_open_100_collections_of_50_requests_under_a_second(big_workspace: Path) -> None:
    Workspace.open(big_workspace)  # warm-up: imports, pydantic schema build, file cache

    started = time.perf_counter()
    ws = Workspace.open(big_workspace)
    elapsed = time.perf_counter() - started

    print(f"open() of {COLLECTIONS}x{REQUESTS_PER_COLLECTION} requests: {elapsed:.3f}s")
    assert len(ws.collections) == COLLECTIONS
    assert ws.problems == []
    assert elapsed < LOAD_BUDGET_SECONDS


def test_get_one_big_collection_is_fast(big_workspace: Path) -> None:
    ws = Workspace.open(big_workspace)
    entry = ws.collections.entries()[0]
    started = time.perf_counter()
    collection = ws.collections.get(entry.id)
    elapsed = time.perf_counter() - started
    assert len(list(_requests(collection))) == REQUESTS_PER_COLLECTION
    assert elapsed < 0.05


def test_reload_without_changes_does_not_reparse(big_workspace: Path) -> None:
    ws = Workspace.open(big_workspace)
    started = time.perf_counter()
    changes = ws.reload()
    elapsed = time.perf_counter() - started
    print(f"reload() without changes: {elapsed:.3f}s")
    assert not changes
    assert elapsed < 0.25


def test_session_create_edit_rename_reopen(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "ws", "Session")
    collection = _build_collection(1)
    ws.collections.create(collection)

    edited = ws.collections.get(collection.id)
    edited.name = "Renamed"
    edited.description = "edited"
    ws.collections.save(edited)

    reopened = Workspace.open(tmp_path / "ws")
    assert reopened.collections.get(collection.id) == edited
    [entry] = reopened.collections.entries()
    assert entry.path.name == f"renamed--{collection.id[:8]}.json"
    assert reopened.problems == []


def _requests(collection: Collection) -> Iterator[Request]:
    return (item for item in iter_items(collection) if isinstance(item, Request))
