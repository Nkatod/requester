"""Operations of the history store (T-018)."""

import gc
import sqlite3
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from tests.unit.history.conftest import EntryFactory, StoreFactory

from requester.core.errors import MigrationError, StorageError
from requester.core.history import HistoryStore
from requester.core.history import schema as history_schema
from requester.core.models import HistorySettings


def test_creates_database_with_wal_and_schema_version(db_path: Path, store: HistoryStore) -> None:
    assert db_path.is_file()
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        version = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        assert version == (str(history_schema.latest_version()),)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"history", "meta"} <= tables
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert {"ix_history_created", "ix_history_url"} <= indexes
    finally:
        conn.close()


def test_add_and_get_roundtrip(store: HistoryStore, make_entry: EntryFactory) -> None:
    entry = make_entry(
        status=201,
        duration_ms=12.5,
        response_size=7,
        collection_id="c1",
        request_id="r1",
        environment_id="e1",
        response_headers=[("Content-Type", "text/plain"), ("X-A", "1"), ("X-A", "2")],
        response_body=b"created",
    )
    stored = store.add(entry)
    loaded = store.get(entry.id)
    assert loaded == stored
    assert loaded is not None
    assert loaded.status == 201
    assert loaded.duration_ms == 12.5
    assert loaded.response_headers == [("Content-Type", "text/plain"), ("X-A", "1"), ("X-A", "2")]
    assert loaded.response_body == b"created"
    assert not loaded.response_body_truncated
    assert (loaded.collection_id, loaded.request_id, loaded.environment_id) == ("c1", "r1", "e1")
    assert loaded.request == entry.request
    assert loaded.created_at == entry.created_at


def test_get_unknown_returns_none(store: HistoryStore) -> None:
    assert store.get("nope") is None


def test_error_entry_without_response(store: HistoryStore, make_entry: EntryFactory) -> None:
    entry = make_entry(status=None, error_kind="timeout", error_message="took too long")
    store.add(entry)
    loaded = store.get(entry.id)
    assert loaded is not None
    assert loaded.status is None
    assert (loaded.error_kind, loaded.error_message) == ("timeout", "took too long")
    assert loaded.response_headers is None
    assert loaded.response_body is None


def test_duplicate_id_is_a_storage_error(store: HistoryStore, make_entry: EntryFactory) -> None:
    entry = make_entry()
    store.add(entry)
    with pytest.raises(StorageError):
        store.add(entry)
    assert store.count() == 1  # the failed insert left the store usable


def test_delete(store: HistoryStore, make_entry: EntryFactory) -> None:
    keep, drop = make_entry(), make_entry()
    store.add(keep)
    store.add(drop)
    assert store.delete(drop.id) is True
    assert store.delete(drop.id) is False
    assert store.get(drop.id) is None
    assert store.get(keep.id) is not None


def test_clear(store: HistoryStore, make_entry: EntryFactory) -> None:
    for _ in range(3):
        store.add(make_entry())
    assert store.clear() == 3
    assert store.count() == 0
    assert store.list_grouped_by_day() == []


def test_delete_day_removes_only_that_day(
    store: HistoryStore, make_entry: EntryFactory, now: datetime
) -> None:
    today, yesterday = now, now - timedelta(days=1)
    edge_late = now.replace(hour=23, minute=59, second=59)
    edge_next = now.replace(hour=0, minute=0, second=0) + timedelta(days=1)
    entries = [make_entry(created_at=when) for when in (today, edge_late, yesterday, edge_next)]
    for entry in entries:
        store.add(entry)
    assert store.delete_day(date(2026, 6, 15)) == 2
    assert store.get(entries[0].id) is None
    assert store.get(entries[1].id) is None
    assert store.get(entries[2].id) is not None
    assert store.get(entries[3].id) is not None
    assert store.delete_day(date(2026, 6, 15)) == 0


def test_days_follow_the_store_time_zone(
    db_path: Path, make_entry: EntryFactory, clock: object
) -> None:
    plus3 = timezone(timedelta(hours=3))
    when = datetime(2026, 6, 15, 22, 30, tzinfo=UTC)  # 01:30 on June 16 in UTC+3
    with HistoryStore(db_path, tz=plus3) as store:
        entry = make_entry(created_at=when)
        store.add(entry)
        groups = store.list_grouped_by_day()
        assert [g.day for g in groups] == [date(2026, 6, 16)]
        assert store.delete_day(date(2026, 6, 15)) == 0
        assert store.delete_day(date(2026, 6, 16)) == 1


def test_list_groups_by_day_newest_first(
    store: HistoryStore, make_entry: EntryFactory, now: datetime
) -> None:
    times = [now, now - timedelta(hours=1), now - timedelta(days=1), now - timedelta(days=3)]
    ids = []
    for when in times:
        entry = make_entry(created_at=when, url=f"https://api.test/{when.isoformat()}")
        ids.append(entry.id)
        store.add(entry)
    groups = store.list_grouped_by_day()
    assert [g.day for g in groups] == [date(2026, 6, 15), date(2026, 6, 14), date(2026, 6, 12)]
    assert [[s.id for s in g.entries] for g in groups] == [ids[0:2], [ids[2]], [ids[3]]]
    summary = groups[0].entries[0]
    assert summary.method == "GET"
    assert summary.status == 200
    assert summary.created_at == times[0]
    assert not summary.has_response_body


def test_summary_reports_stored_body(store: HistoryStore, make_entry: EntryFactory) -> None:
    store.add(make_entry(response_body=b"x"))
    assert store.list_grouped_by_day()[0].entries[0].has_response_body


def test_list_paging_counts_entries(
    store: HistoryStore, make_entry: EntryFactory, now: datetime
) -> None:
    for i in range(5):
        store.add(make_entry(created_at=now - timedelta(hours=i), url=f"https://api.test/{i}"))
    page1 = store.list_grouped_by_day(limit=2, offset=0)
    page2 = store.list_grouped_by_day(limit=2, offset=2)
    page3 = store.list_grouped_by_day(limit=2, offset=4)
    urls = [s.url for page in (page1, page2, page3) for g in page for s in g.entries]
    assert urls == [f"https://api.test/{i}" for i in range(5)]
    assert store.list_grouped_by_day(limit=2, offset=5) == []
    assert store.list_grouped_by_day(limit=0) == []


def test_list_rejects_negative_arguments(store: HistoryStore) -> None:
    with pytest.raises(ValueError):
        store.list_grouped_by_day(limit=-1)
    with pytest.raises(ValueError):
        store.list_grouped_by_day(offset=-1)


def test_same_timestamp_keeps_insertion_order_newest_first(
    store: HistoryStore, make_entry: EntryFactory
) -> None:
    first, second = make_entry(), make_entry()
    store.add(first)
    store.add(second)
    ids = [s.id for g in store.list_grouped_by_day() for s in g.entries]
    assert ids == [second.id, first.id]


def test_search_matches_url_method_and_status(
    store: HistoryStore, make_entry: EntryFactory
) -> None:
    store.add(make_entry(url="https://api.test/users/42", method="GET", status=200))
    store.add(make_entry(url="https://api.test/orders", method="POST", status=404))
    store.add(make_entry(url="https://other.test/users", method="DELETE", status=500))

    def urls(search: str) -> set[str]:
        return {s.url for g in store.list_grouped_by_day(search=search) for s in g.entries}

    assert urls("USERS") == {"https://api.test/users/42", "https://other.test/users"}
    assert urls("post") == {"https://api.test/orders"}
    assert urls("404") == {"https://api.test/orders"}
    assert urls("users api") == {"https://api.test/users/42"}
    assert urls("nothing") == set()
    assert len(urls("")) == 3
    assert len(urls("   ")) == 3
    assert store.count("users") == 2
    assert store.count() == 3


def test_search_treats_wildcards_literally(store: HistoryStore, make_entry: EntryFactory) -> None:
    store.add(make_entry(url="https://api.test/a_b"))
    store.add(make_entry(url="https://api.test/axb"))
    store.add(make_entry(url="https://api.test/100%"))
    found = lambda q: {s.url for g in store.list_grouped_by_day(search=q) for s in g.entries}  # noqa: E731
    assert found("a_b") == {"https://api.test/a_b"}
    assert found("100%") == {"https://api.test/100%"}
    assert found("%") == {"https://api.test/100%"}


def test_search_matches_url_template(store: HistoryStore, make_entry: EntryFactory) -> None:
    entry = make_entry(url="https://api.test/items")
    entry.url_template = "{{base}}/items"
    store.add(entry)
    assert store.count("{{base}}") == 1


# ------------------------------------------------------------------ persistence and migrations


def test_data_survives_reopening(make_store: StoreFactory, make_entry: EntryFactory) -> None:
    entry = make_entry(response_body=b"abc")
    first = make_store()
    first.add(entry)
    first.close()
    second = make_store()
    loaded = second.get(entry.id)
    assert loaded is not None
    assert loaded.response_body == b"abc"


def test_closed_store_raises_and_close_is_idempotent(store: HistoryStore) -> None:
    store.close()
    store.close()
    with pytest.raises(StorageError):
        store.count()


def test_newer_schema_version_is_refused(db_path: Path, make_store: StoreFactory) -> None:
    make_store().close()
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE meta SET value = '999' WHERE key = 'schema_version'")
    conn.commit()
    conn.close()
    with pytest.raises(MigrationError) as info:
        make_store()
    assert info.value.path == db_path


def test_old_schema_is_migrated_step_by_step(
    db_path: Path,
    make_store: StoreFactory,
    make_entry: EntryFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = make_entry()
    first = make_store()
    first.add(entry)
    first.close()

    def v2(conn: sqlite3.Connection) -> None:
        conn.execute("ALTER TABLE history ADD COLUMN note TEXT")

    monkeypatch.setattr(history_schema, "_MIGRATIONS", (*history_schema._MIGRATIONS, v2))
    second = make_store()
    assert second.get(entry.id) is not None
    second.close()
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone() == (
            "2",
        )
        assert "note" in {r[1] for r in conn.execute("PRAGMA table_info(history)")}
    finally:
        conn.close()


def test_failed_migration_rolls_back(
    db_path: Path, make_store: StoreFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_store().close()

    def broken(conn: sqlite3.Connection) -> None:
        conn.execute("ALTER TABLE history ADD COLUMN half_done TEXT")
        conn.execute("THIS IS NOT SQL")

    monkeypatch.setattr(history_schema, "_MIGRATIONS", (*history_schema._MIGRATIONS, broken))
    with pytest.raises(StorageError):
        make_store()
    conn = sqlite3.connect(db_path)
    try:
        assert "half_done" not in {r[1] for r in conn.execute("PRAGMA table_info(history)")}
        assert conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone() == (
            "1",
        )
    finally:
        conn.close()


def test_garbage_file_is_a_storage_error_and_is_kept(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True)
    db_path.write_bytes(b"this is not a sqlite database at all" * 100)
    with pytest.raises(StorageError) as info:
        HistoryStore(db_path)
    assert info.value.path == db_path
    assert db_path.read_bytes().startswith(b"this is not")


def test_damaged_request_snapshot_is_a_storage_error(
    db_path: Path, store: HistoryStore, make_entry: EntryFactory
) -> None:
    entry = make_entry()
    store.add(entry)
    conn = sqlite3.connect(db_path)
    conn.execute('UPDATE history SET request_json = \'{"nonsense": "top-secret"}\'')
    conn.commit()
    conn.close()
    with pytest.raises(StorageError) as info:
        store.get(entry.id)
    assert "top-secret" not in str(info.value) + info.value.details + repr(info.value.__cause__)
    assert info.value.__suppress_context__


# ------------------------------------------------------------------ threads and speed


def test_store_is_usable_from_several_threads(
    store: HistoryStore, make_entry: EntryFactory
) -> None:
    errors: list[BaseException] = []

    def work() -> None:
        try:
            for _ in range(20):
                entry = make_entry()
                store.add(entry)
                assert store.get(entry.id) is not None
                store.list_grouped_by_day(limit=5)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert store.count() == 120


def test_page_of_10000_entries_is_fast(store: HistoryStore, now: datetime, db_path: Path) -> None:
    rows = []
    for i in range(10_000):
        when = (now - timedelta(seconds=i)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        rows.append(
            (
                f"id-{i}",
                when,
                "GET",
                f"https://api.test/items/{i}",
                f"https://api.test/items/{i}",
                200,
                "{}",
                b"x" * 2000,
            )
        )
    conn = sqlite3.connect(db_path)
    conn.executemany(
        "INSERT INTO history (id, created_at, method, url, url_template, status, request_json, "
        "response_body) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()
    assert store.count() == 10_000

    def best_ms(fn: Callable[[], object], runs: int = 5) -> float:
        # Budget is 50 ms (typically ~5 ms); asserted with 3x headroom since the suite also runs on a loaded
        # machine. Fastest of several runs with the GC quiesced: a GC pause on the large heap of the
        # full suite must not turn a performance budget into a flaky test.
        fn()
        gc.collect()
        gc.disable()
        try:
            best = float("inf")
            for _ in range(runs):
                started = time.perf_counter()
                fn()
                best = min(best, (time.perf_counter() - started) * 1000)
            return best
        finally:
            gc.enable()

    for offset in (0, 5_000, 9_900):
        groups = store.list_grouped_by_day(limit=100, offset=offset)
        assert sum(len(g.entries) for g in groups) == 100
        elapsed_ms = best_ms(
            lambda offset=offset: store.list_grouped_by_day(limit=100, offset=offset)
        )
        assert elapsed_ms < 150, f"page at offset {offset} took {elapsed_ms:.1f} ms"

    assert store.list_grouped_by_day(limit=100, search="items/99")
    search_ms = best_ms(lambda: store.list_grouped_by_day(limit=100, search="items/99"), runs=3)
    assert search_ms < 250  # a full scan; no budget in T-018


def test_settings_property_returns_a_copy(store: HistoryStore) -> None:
    store.settings.max_entries = 1
    assert store.settings.max_entries == HistorySettings().max_entries
