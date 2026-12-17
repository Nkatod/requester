"""Retention policy: max_entries and max_age_days (T-018)."""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from tests.support.fakes import FakeClock
from tests.unit.history.conftest import EntryFactory, StoreFactory

from requester.core.history import RETENTION_INTERVAL, HistoryStore
from requester.core.models import HistorySettings


def _ids(store: HistoryStore) -> list[str]:
    return [s.id for g in store.list_grouped_by_day(limit=10_000) for s in g.entries]


def test_max_entries_keeps_the_newest(
    make_store: StoreFactory, make_entry: EntryFactory, now: datetime
) -> None:
    store = make_store(HistorySettings(max_entries=3, max_age_days=0))
    entries = [make_entry(created_at=now - timedelta(minutes=10 - i)) for i in range(6)]
    for entry in entries:
        store.add(entry)
    assert store.count() == 6  # not enforced on every insert
    assert store.apply_retention() == 3
    assert _ids(store) == [e.id for e in reversed(entries[3:])]


def test_max_age_removes_old_entries(
    make_store: StoreFactory, make_entry: EntryFactory, now: datetime
) -> None:
    store = make_store(HistorySettings(max_entries=0, max_age_days=10))
    old = make_entry(created_at=now - timedelta(days=11))
    border = make_entry(created_at=now - timedelta(days=9, hours=23))
    fresh = make_entry(created_at=now)
    for entry in (old, border, fresh):
        store.add(entry)
    assert store.apply_retention() == 1
    assert set(_ids(store)) == {border.id, fresh.id}


def test_zero_means_unlimited(
    make_store: StoreFactory, make_entry: EntryFactory, now: datetime
) -> None:
    store = make_store(HistorySettings(max_entries=0, max_age_days=0))
    for i in range(5):
        store.add(make_entry(created_at=now - timedelta(days=1000 + i)))
    assert store.apply_retention() == 0
    assert store.count() == 5


def test_retention_runs_when_the_store_is_opened(
    db_path: Path, make_store: StoreFactory, make_entry: EntryFactory, now: datetime
) -> None:
    first = make_store(HistorySettings(max_entries=0, max_age_days=0))
    for i in range(5):
        first.add(make_entry(created_at=now - timedelta(hours=i)))
    first.close()
    second = make_store(HistorySettings(max_entries=2, max_age_days=0))
    assert second.count() == 2

    third = make_store(HistorySettings(max_entries=0, max_age_days=1))
    assert third.count() == 2  # all within a day
    third.close()
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE history SET created_at = '2020-01-01T00:00:00.000000Z'")
    conn.commit()
    conn.close()
    fourth = make_store(HistorySettings(max_entries=0, max_age_days=1))
    assert fourth.count() == 0


def test_retention_runs_every_hundred_inserts(
    make_store: StoreFactory, make_entry: EntryFactory, now: datetime
) -> None:
    store = make_store(HistorySettings(max_entries=10, max_age_days=0))
    for i in range(RETENTION_INTERVAL - 1):
        store.add(make_entry(created_at=now - timedelta(seconds=RETENTION_INTERVAL - i)))
    assert store.count() == RETENTION_INTERVAL - 1
    store.add(make_entry(created_at=now))
    assert store.count() == 10
    for _ in range(RETENTION_INTERVAL - 1):
        store.add(make_entry(created_at=now))
    assert store.count() == 10 + RETENTION_INTERVAL - 1  # the next cleanup is 100 inserts later
    store.add(make_entry(created_at=now))
    assert store.count() == 10


def test_age_uses_the_injected_clock(
    make_store: StoreFactory, make_entry: EntryFactory, now: datetime, clock: FakeClock
) -> None:
    store = make_store(HistorySettings(max_entries=0, max_age_days=2))
    store.add(make_entry(created_at=now))
    assert store.apply_retention() == 0
    clock.advance(3 * 24 * 3600)
    assert store.apply_retention() == 1


def test_update_settings_applies_retention_immediately(
    make_store: StoreFactory, make_entry: EntryFactory, now: datetime
) -> None:
    store = make_store(HistorySettings(max_entries=0, max_age_days=0))
    for i in range(4):
        store.add(make_entry(created_at=now - timedelta(minutes=i)))
    store.update_settings(HistorySettings(max_entries=1, max_age_days=0))
    assert store.count() == 1
    assert store.settings.max_entries == 1
